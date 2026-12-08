"""Single-attendance handling for employees listed in "Extended Hours Employee".

These employees have no limit on how long they can stay checked in: a session runs from an
IN punch until the OUT punch, however many hours or days later. Per check-in session:

* checked out                      -> Present with the real working hours; Overtime is then worked
                                      out by attendance_custom_logic's on_submit hook (hours beyond 8,
                                      only for employees with "Allow Overtime")
* no check out after N hours       -> Absent, flagged "Waiting for check out" (for as long as it takes)
* check out arrives later          -> the Absent record is removed and replaced by Present; when the
                                      session spans several dates, the dates in between are Present too

An employee never ends up with two attendances for one date: every write goes through
upsert_attendance(), which removes whatever else exists for that date first. A nightly job
and a before_validate hook enforce the same rule for records created elsewhere.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils import add_to_date, add_days, flt, get_datetime, getdate, now_datetime

NOTE_FIELD = "custom_checkout_status"
WAITING = "Waiting for check out"
STANDARD_HOURS = 8
MULTI_DAY = "Checked in since {0}"
# How far back punches are scanned. Closed sessions older than RECHECK_DAYS are skipped once
# their punches are linked to an attendance, so this stays cheap on the 15 minute job.
LOOKBACK_DAYS = 365
RECHECK_DAYS = 2
EXPIRY_GRACE_DAYS = 7
# Higher wins when pre-existing duplicates are collapsed.
SIGNATURE_FIELD = "custom_auto_signature"
STATUS_RANK = {"Present": 5, "Work From Home": 4, "On Leave": 4, "Half Day": 3, "Absent": 1}


def add_rest_status():
	"""Add "Rest" to the Attendance status list (used by the Rest Day doctype)."""
	options = (frappe.get_meta("Attendance").get_field("status").options or "").split("\n")
	if "Rest" in options:
		return
	options.append("Rest")
	frappe.make_property_setter(
		{
			"doctype": "Attendance",
			"fieldname": "status",
			"property": "options",
			"value": "\n".join(options),
			"property_type": "Text",
		}
	)


def after_migrate():
	add_rest_status()
	create_custom_fields(
		{
			"Attendance": [
				{
					"fieldname": NOTE_FIELD,
					"fieldtype": "Data",
					"label": "Check Out Status",
					"insert_after": "out_time",
					"read_only": 1,
					"allow_on_submit": 1,
					"bold": 1,
				}
			]
		},
		ignore_validate=True,
	)
	create_custom_fields(
		{
			"Attendance": [
				{
					"fieldname": SIGNATURE_FIELD,
					"fieldtype": "Data",
					"label": "Auto Signature",
					"insert_after": NOTE_FIELD,
					"read_only": 1,
					"hidden": 1,
					"no_copy": 0,
					"allow_on_submit": 1,
				}
			]
		},
		ignore_validate=True,
	)
	create_custom_fields(
		{
			"Attendance": [
				{
					"fieldname": "custom_checked_by",
					"fieldtype": "Data",
					"label": "Checked By",
					"insert_after": SIGNATURE_FIELD,
					"read_only": 1,
					"allow_on_submit": 1,
					"in_list_view": 1,
					"in_standard_filter": 1,
					"no_copy": 1,
				}
			]
		},
		ignore_validate=True,
	)
	from attendance_correction.attendance_correction.doctype.attendance_check.attendance_check import (
		backfill_checked_by,
	)

	backfill_checked_by()


# ---------------------------------------------------------------- configuration


def get_config(employee, date=None):
	"""Config for an enabled employee. With `date`, only if it falls inside From Date..To Date
	(an empty bound is open-ended)."""
	filters = {"employee": employee}
	if not frappe.flags.get("extended_ignore_enabled"):
		filters["enabled"] = 1
	cfg = frappe.db.get_value(
		"Extended Hours Employee",
		filters,
		["absent_after_hours", "from_date", "to_date"],
		as_dict=True,
	)
	if cfg and date:
		date = getdate(date)
		if (cfg.from_date and date < getdate(cfg.from_date)) or (cfg.to_date and date > getdate(cfg.to_date)):
			return None
	return cfg


# ---------------------------------------------------------------- hooks


def on_checkin(doc, method=None):
	"""Employee Checkin after_insert / on_update."""
	# no date check on the punch: a check out after midnight may fall past To Date while its
	# session started inside it; sync_employee filters by session start date
	if not get_config(doc.employee):
		return
	try:
		sync_employee(doc.employee)
	except Exception:
		# never block a punch because attendance processing failed
		frappe.log_error(title="Extended hours attendance sync failed")


def remove_absent_before_other_status(doc, method=None):
	"""Attendance before_validate: a new non-Absent record replaces an existing Absent one."""
	if not doc.is_new() or doc.status == "Absent" or not get_config(doc.employee, doc.attendance_date):
		return
	for row in _existing(doc.employee, doc.attendance_date):
		if row.status == "Absent":
			_remove(row)


def process_open_sessions():
	"""Scheduler (every 15 min): flips unfinished sessions to Absent / waiting once the time passes."""
	for employee in frappe.get_all("Extended Hours Employee", {"enabled": 1}, pluck="employee"):
		try:
			sync_employee(employee)
			_disable_if_expired(employee)
			frappe.db.commit()  # nosemgrep
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Extended hours attendance sync failed: {employee}")


def _disable_if_expired(employee):
	"""Switch the config off once To Date has passed. The last sync above has already run, so
	the final sessions are written. An employee still checked in (open session) stays enabled
	for up to EXPIRY_GRACE_DAYS so the late check out is still processed."""
	cfg = frappe.db.get_value(
		"Extended Hours Employee",
		{"employee": employee, "enabled": 1},
		["name", "to_date"],
		as_dict=True,
	)
	if not cfg or not cfg.to_date or getdate(cfg.to_date) >= getdate():
		return
	last = frappe.db.get_value(
		"Employee Checkin", {"employee": employee}, "log_type", order_by="time desc"
	)
	still_open = last == "IN" and getdate(cfg.to_date) >= add_days(getdate(), -EXPIRY_GRACE_DAYS)
	if not still_open:
		frappe.db.set_value("Extended Hours Employee", cfg.name, "enabled", 0)


def remove_duplicate_attendance():
	"""Scheduler (daily): collapse any employee/date with more than one live attendance."""
	for employee in frappe.get_all("Extended Hours Employee", {"enabled": 1}, pluck="employee"):
		rows = _live_rows(employee)
		by_date = {}
		for row in rows:
			by_date.setdefault(row.attendance_date, []).append(row)
		for date, dupes in by_date.items():
			if len(dupes) < 2 or not get_config(employee, date):
				continue
			dupes.sort(key=lambda r: (STATUS_RANK.get(r.status, 2), r.docstatus, r.modified), reverse=True)
			for row in dupes[1:]:
				_remove(row)
		frappe.db.commit()  # nosemgrep


# ---------------------------------------------------------------- core


def sync_employee(employee, now=None, force=False, date_range=None):
	"""`force` re-processes settled sessions and overwrites manual edits (month correction);
	`date_range` = (from, to) limits it to sessions that started in that range."""
	cfg = get_config(employee)
	if not cfg:
		return
	now = get_datetime(now) if now else now_datetime()

	since = (
		add_days(getdate(date_range[0]), -1) if date_range else add_to_date(now, days=-LOOKBACK_DAYS)
	)

	# serialise concurrent punches / scheduler runs for one employee
	frappe.db.get_value("Employee", employee, "name", for_update=True)

	logs = frappe.get_all(
		"Employee Checkin",
		filters={"employee": employee, "time": (">=", since)},
		fields=["name", "log_type", "time", "skip_auto_attendance", "attendance", "shift"],
		order_by="time asc",
	)
	# HRMS's hourly auto attendance would otherwise grab these punches and write its own
	# Absent (an IN with no OUT yet) / wrong Present, fighting this module
	for log in logs:
		if not log.skip_auto_attendance and not _dry_run() and _in_window(cfg, log.time):
			frappe.db.set_value("Employee Checkin", log.name, "skip_auto_attendance", 1, update_modified=False)
	sessions = _sessions(logs)
	start_dates = {s["start"].date() for s in sessions}
	for session in sessions:
		if not get_config(employee, session["start"]):
			continue  # session date outside From Date..To Date
		if date_range and not (getdate(date_range[0]) <= session["start"].date() <= getdate(date_range[1])):
			continue
		if not force and _settled(session, now):
			continue
		_reconcile(employee, session, cfg, now, start_dates)


def _in_window(cfg, when):
	"""Only punches inside From Date..To Date (+1 day for a night shift's check out) are flagged
	skip_auto_attendance; outside it HRMS must mark attendance as usual."""
	day = getdate(when)
	if cfg.from_date and day < getdate(cfg.from_date):
		return False
	return not (cfg.to_date and day > add_days(getdate(cfg.to_date), 1))


def is_active_for(employee, date):
	"""True when the extended hours module is handling this employee on this date."""
	return bool(get_config(employee, date))


def _settled(session, now):
	"""A checked out session whose punches are all linked and which ended a while ago."""
	outs = [l for l in session["logs"] if l.log_type == "OUT"]
	return (
		bool(outs)
		and all(l.attendance for l in session["logs"])
		and outs[-1].time < add_to_date(now, days=-RECHECK_DAYS)
	)


def _sessions(logs):
	"""Group punches into sessions. A session always starts on an IN punch.

	* an OUT with no open session is ignored (it belongs to a session that started before the
	  look-back slice), so it can never open an Absent session of its own
	* a session has no maximum length; it stays open until an OUT arrives
	* an IN after the session has been checked out, on a later date than the session start,
	  starts the next session (early arrival on the next shift)
	* any other IN (a break on the same date, or a repeated IN while still checked in) stays in
	  the session
	"""
	sessions, current = [], None
	for log in logs:
		if current is None:
			if log.log_type != "IN":
				continue
			current = {"start": log.time, "logs": [log]}
			sessions.append(current)
			continue
		has_out = any(l.log_type == "OUT" for l in current["logs"])
		if log.log_type == "IN" and has_out and log.time.date() != current["start"].date():
			current = {"start": log.time, "logs": [log]}
			sessions.append(current)
		else:
			current["logs"].append(log)
	return sessions


def _round_time(value):
	"""Minutes below :30 are rounded down to :00 (10:20 -> 10:00); :30 and later are kept as is
	(10:30 -> 10:30, 10:45 -> 10:45). Seconds are dropped only when rounding down."""
	value = get_datetime(value)
	if value.minute < 30:
		return value.replace(minute=0, second=0, microsecond=0)
	return value


def _round_out_time(out_time):
	"""Out time: same rule as _round_time."""
	return _round_time(out_time)


def _round_in_time(raw, shift=None, employee=None):
	"""In time = shift start while the punch is at or before shift start + grace period (early
	or on time); a punch after the grace period is late and keeps its real time. No shift ->
	the generic :30 rule."""
	raw = get_datetime(raw)
	shift = shift or (employee and frappe.db.get_value("Employee", employee, "default_shift"))
	info = shift and frappe.db.get_value(
		"Shift Type", shift, ["start_time", "late_entry_grace_period"], as_dict=True
	)
	if not info or info.start_time is None:
		return _round_time(raw)
	shift_start = get_datetime(f"{raw.date()} {info.start_time}")
	grace = add_to_date(shift_start, minutes=int(info.late_entry_grace_period or 0))
	if add_to_date(shift_start, hours=-12) <= raw <= grace:
		return shift_start
	return raw.replace(microsecond=0)


def _is_holiday(employee, date):
	holiday_list = frappe.db.get_value("Employee", employee, "holiday_list")
	return bool(
		holiday_list
		and frappe.db.exists("Holiday", {"parent": holiday_list, "holiday_date": getdate(date)})
	)


def _dry_run():
	return bool(frappe.flags.get("extended_dry_run"))


def _reconcile(employee, session, cfg, now, start_dates=()):
	raw_start = session["start"]  # real first IN punch: used for session date / elapsed checks
	date = raw_start.date()
	start = _round_in_time(raw_start, session["logs"][0].shift, employee)  # stored in_time, used for working hours
	outs = [l for l in session["logs"] if l.log_type == "OUT" and l.time > raw_start]
	log_names = [l.name for l in session["logs"]]

	if outs:
		end = _round_out_time(outs[-1].time)
		hours = round((end - start).total_seconds() / 3600, 2)
		values = {"status": "Present", "working_hours": hours, "out_time": end, NOTE_FIELD: ""}
	else:
		elapsed = (now - raw_start).total_seconds() / 3600
		if elapsed < flt(cfg.absent_after_hours):
			# still within the normal shift: nothing to mark, and an Absent made by another
			# job (HRMS auto attendance, "absent if no check in") for this date is wrong
			for row in _existing(employee, date):
				if row.status == "Absent" and not _dry_run():
					_remove(row)
			return
		values = {
			"status": "Absent",
			"working_hours": 0,
			"out_time": None,
			NOTE_FIELD: WAITING,
		}
	values["in_time"] = start
	upsert_attendance(employee, date, values, log_names)

	if outs:
		# a session spanning several dates: the dates in between were worked too
		day = add_to_date(date, days=1)
		while day < outs[-1].time.date():
			if day not in start_dates and not any(
				r.status in ("On Leave", "Holiday") for r in _existing(employee, day)
			):
				upsert_attendance(
					employee,
					day,
					{
						"status": "Present",
						"working_hours": 0,
						"in_time": None,
						"out_time": None,
						NOTE_FIELD: MULTI_DAY.format(start.strftime("%d-%m-%Y")),
					},
				)
			day = add_to_date(day, days=1)


def upsert_attendance(employee, date, values, log_names=()):
	"""Leave exactly one attendance for employee/date matching `values`."""
	existing = _existing(employee, date)

	if any(r.status == "On Leave" for r in existing) and values["status"] == "Absent":
		return  # an approved leave outranks an automatic Absent

	if any(r.status == "Rest" for r in existing):
		return  # set through a Rest Day document: never overwritten automatically

	if len(existing) == 1 and _is_manual_edit(existing[0]) and not frappe.flags.get("extended_force"):
		# someone changed this record by hand: keep it, only make sure the punches are linked
		if not _dry_run():
			_link_logs(existing[0].name, log_names)
		return

	if len(existing) == 1 and _matches(existing[0], values):
		if _dry_run():
			_report(employee, date, existing[0], values, "ok")
			return
		_apply_overtime(existing[0].name, values, employee, date)
		_link_logs(existing[0].name, log_names)
		_stamp(existing[0].name)
		return

	if _dry_run():
		_report(employee, date, existing[0] if existing else None, values, "change")
		return

	for row in existing:
		_remove(row)

	doc = frappe.new_doc("Attendance")
	doc.employee = employee
	doc.attendance_date = date
	doc.status = values["status"]
	doc.working_hours = values["working_hours"]
	doc.in_time = values["in_time"]
	doc.out_time = values["out_time"]
	if doc.meta.has_field(NOTE_FIELD):
		doc.set(NOTE_FIELD, values[NOTE_FIELD])
	doc.flags.ignore_permissions = True
	doc.insert()
	doc.submit()
	_apply_overtime(doc.name, values, employee, date)
	_link_logs(doc.name, log_names)
	_stamp(doc.name)


def _signature(name):
	row = frappe.db.get_value(
		"Attendance",
		name,
		["status", "working_hours", "in_time", "out_time", "custom_overtime"],
		as_dict=True,
	)
	if not row:
		return ""
	return "|".join(
		[
			row.status or "",
			f"{flt(row.working_hours):.2f}",
			str(row.in_time or ""),
			str(row.out_time or ""),
			f"{flt(row.custom_overtime):.2f}",
		]
	)


def _stamp(name):
	"""Remember what this module wrote, so a later hand edit can be told apart from it."""
	if frappe.get_meta("Attendance").has_field(SIGNATURE_FIELD):
		frappe.db.set_value("Attendance", name, SIGNATURE_FIELD, _signature(name), update_modified=False)


def _is_manual_edit(row):
	"""True when the stored values no longer match the signature stamped at write time.
	Records without a signature (written before this existed) count as automatic."""
	sig = row.get(SIGNATURE_FIELD)
	return bool(sig) and sig != _signature(row.name)


def _report(employee, date, row, values, action):
	frappe.flags.setdefault("extended_report", []).append(
		{
			"employee": employee,
			"date": str(date),
			"action": action,
			"old": row and f"{row.status} wh={flt(row.working_hours, 2)} in={row.get('in_time')} ot={row.get('custom_overtime')}",
			"new": f"{values['status']} wh={flt(values['working_hours'], 2)} in={values.get('in_time')} out={values.get('out_time')} ot={_overtime_hours(values, employee, date)}",
		}
	)


def _overtime_hours(values, employee=None, date=None):
	"""Extended hours employees always get overtime, regardless of the "Allow Overtime" flag.
	* permanent employee working on a holiday: every worked hour is overtime (15 min rounding)
	* otherwise: hours beyond the 8 hour standard, rounded down to 15 minutes."""
	if values["status"] != "Present":
		return 0.0
	hours = flt(values["working_hours"])
	if employee and date and _is_holiday(employee, date):
		emp_type = frappe.db.get_value("Employee", employee, "employment_type")
		if (emp_type or "").lower() == "permanent":
			return 15 * round(int(hours * 60) / 15) / 60
	extra_minutes = int((hours - STANDARD_HOURS) * 60)
	return max(extra_minutes // 15 * 15, 0) / 60


def _apply_overtime(name, values, employee=None, date=None):
	frappe.db.set_value(
		"Attendance",
		name,
		"custom_overtime",
		_overtime_hours(values, employee, date),
		update_modified=False,
	)


def _expected_status(employee, values):
	"""Status the record ends up with after attendance_custom_logic's on_submit hook, which
	flips Present / Half Day to Absent below its minimum working hours."""
	if values["status"] != "Present" or not flt(values["working_hours"]):
		return values["status"]
	allow_ot = frappe.db.get_value("Employee", employee, "custom_allow_overtime")
	return "Absent" if flt(values["working_hours"]) < (2 if allow_ot else 4) else values["status"]


def _matches(row, values):
	# comparing against the raw status would cancel + recreate a short day on every run
	return (
		row.docstatus == 1
		and row.status == _expected_status(row.employee, values)
		and flt(row.working_hours, 2) == flt(values["working_hours"], 2)
		and _same_time(row.get("in_time"), values.get("in_time"))
		and (row.get(NOTE_FIELD) or "") == values[NOTE_FIELD]
	)


def _same_time(a, b):
	return (get_datetime(a) if a else None) == (get_datetime(b) if b else None)


def _link_logs(attendance, log_names):
	for name in log_names:
		frappe.db.set_value("Employee Checkin", name, "attendance", attendance, update_modified=False)


def _fields():
	fields = [
		"name", "employee", "attendance_date", "status", "docstatus", "working_hours", "modified",
		"in_time", "out_time", "custom_overtime",
	]
	meta = frappe.get_meta("Attendance")
	return fields + [f for f in (NOTE_FIELD, SIGNATURE_FIELD) if meta.has_field(f)]


def _existing(employee, date):
	return frappe.get_all(
		"Attendance",
		filters={"employee": employee, "attendance_date": date, "docstatus": ("<", 2)},
		fields=_fields(),
	)


def _live_rows(employee):
	return frappe.get_all(
		"Attendance", filters={"employee": employee, "docstatus": ("<", 2)}, fields=_fields()
	)


def _remove(row):
	"""Cancel (if submitted) and delete, so no stray Absent/cancelled copy is left behind."""
	if row.docstatus == 1:
		frappe.get_doc("Attendance", row.name).cancel()
	frappe.db.set_value("Employee Checkin", {"attendance": row.name}, "attendance", None, update_modified=False)
	frappe.delete_doc("Attendance", row.name, force=True, ignore_permissions=True)


# ---------------------------------------------------------------- month correction


def correct_range(from_date, to_date, employee=None, dry_run=1, force=0):
	"""Re-run the attendance rules (in time rounding, holiday overtime, checkin links) for
	sessions that started between from_date and to_date.

	bench --site <site> execute attendance_correction.attendance_correction.overrides.\
	    attendance_duplication.correct_range --kwargs "{'from_date': '2026-11-01', 'to_date': '2026-11-30'}"

	dry_run=1 (default) only prints what would change; pass dry_run=0 to write.
	force=1 also overwrites records that were edited by hand.
	"""
	dry_run, force = int(dry_run), int(force)
	frappe.flags.extended_ignore_enabled = True
	frappe.flags.extended_dry_run = bool(dry_run)
	frappe.flags.extended_force = bool(force)
	frappe.flags.extended_report = []
	filters = {"employee": employee} if employee else {}
	employees = frappe.get_all("Extended Hours Employee", filters, pluck="employee")
	# sessions are scanned up to the end of the month plus a day, so a late check out is seen
	now = add_days(getdate(to_date), 2)
	for i, emp in enumerate(employees, 1):
		print(f"[{i}/{len(employees)}] {emp}", flush=True)
		try:
			sync_employee(emp, now=get_datetime(now), force=True, date_range=(from_date, to_date))
			if not dry_run:
				frappe.db.commit()  # nosemgrep
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Extended hours correction failed: {emp}")
			print(f"FAILED {emp} (see Error Log)")
	report = frappe.flags.extended_report
	changes = [r for r in report if r["action"] == "change"]
	for r in changes:
		print(f"{r['employee']} {r['date']}\n   old: {r['old']}\n   new: {r['new']}")
	print(
		f"\n{'DRY RUN - nothing written' if dry_run else 'WRITTEN'}: "
		f"{len(changes)} to change, {len(report) - len(changes)} already correct"
	)
	if not dry_run:
		print(f"Unlinked check-ins left in range: {_unlinked_count(from_date, to_date, employees)}")


def _unlinked_count(from_date, to_date, employees):
	if not employees:
		return 0
	return frappe.db.count(
		"Employee Checkin",
		{
			"employee": ("in", employees),
			"time": ("between", [from_date, f"{to_date} 23:59:59"]),
			"attendance": ("is", "not set"),
		},
	)


def unlinked_report(from_date, to_date, employee=None, fix=0):
	"""List Employee Checkins in the range that have no attendance, with the reason.

	bench --site <site> execute attendance_correction.attendance_correction.overrides.\\
	    attendance_duplication.unlinked_report --kwargs "{'from_date': '2026-11-01', 'to_date': '2026-11-30'}"

	fix=1 links the ones whose employee has exactly one live attendance on the punch's date
	(or, for an OUT after midnight, on the previous date).
	"""
	filters = {"employee": employee} if employee else {}
	employees = frappe.get_all("Extended Hours Employee", filters, pluck="employee")
	logs = frappe.get_all(
		"Employee Checkin",
		filters={
			"employee": ("in", employees or [""]),
			"time": ("between", [from_date, f"{to_date} 23:59:59"]),
			"attendance": ("is", "not set"),
		},
		fields=["name", "employee", "log_type", "time"],
		order_by="employee, time",
	)
	counts = {}
	for log in logs:
		day = log.time.date()
		same = _existing(log.employee, day)
		prev = _existing(log.employee, add_days(day, -1)) if log.log_type == "OUT" else []
		later = frappe.db.exists(
			"Employee Checkin",
			{"employee": log.employee, "time": (">", log.time), "log_type": "OUT"},
		)
		if log.log_type == "IN" and not later:
			reason = "open session (no OUT yet)"
		elif log.log_type == "OUT" and not prev and not same:
			reason = "OUT with no attendance on that or previous date"
		elif len(same) == 1 or (log.log_type == "OUT" and len(prev) == 1):
			reason = "attendance exists but punch not linked"
			if int(fix):
				row = same[0] if len(same) == 1 else prev[0]
				_link_logs(row.name, [log.name])
		else:
			reason = "other"
		counts[reason] = counts.get(reason, 0) + 1
		print(f"{log.employee} {log.time} {log.log_type}: {reason}")
	if int(fix):
		frappe.db.commit()  # nosemgrep
	print("\n" + "\n".join(f"{n:5d}  {r}" for r, n in sorted(counts.items())) + f"\n{len(logs)} unlinked in total")
