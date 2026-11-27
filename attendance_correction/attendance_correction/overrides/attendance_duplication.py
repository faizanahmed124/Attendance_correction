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
from frappe.utils import add_to_date, flt, get_datetime, getdate, now_datetime

NOTE_FIELD = "custom_checkout_status"
WAITING = "Waiting for check out"
STANDARD_HOURS = 8
MULTI_DAY = "Checked in since {0}"
# How far back punches are scanned. Closed sessions older than RECHECK_DAYS are skipped once
# their punches are linked to an attendance, so this stays cheap on the 15 minute job.
LOOKBACK_DAYS = 365
RECHECK_DAYS = 2
# Higher wins when pre-existing duplicates are collapsed.
STATUS_RANK = {"Present": 5, "Work From Home": 4, "On Leave": 4, "Half Day": 3, "Absent": 1}


def after_migrate():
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


# ---------------------------------------------------------------- configuration


def get_config(employee, date=None):
	"""Config for an enabled employee. With `date`, only if it falls inside From Date..To Date
	(an empty bound is open-ended)."""
	cfg = frappe.db.get_value(
		"Extended Hours Employee",
		{"employee": employee, "enabled": 1},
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
			frappe.db.commit()  # nosemgrep
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Extended hours attendance sync failed: {employee}")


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


def sync_employee(employee, now=None):
	cfg = get_config(employee)
	if not cfg:
		return
	now = get_datetime(now) if now else now_datetime()

	# serialise concurrent punches / scheduler runs for one employee
	frappe.db.get_value("Employee", employee, "name", for_update=True)

	logs = frappe.get_all(
		"Employee Checkin",
		filters={"employee": employee, "time": (">=", add_to_date(now, days=-LOOKBACK_DAYS))},
		fields=["name", "log_type", "time", "skip_auto_attendance", "attendance"],
		order_by="time asc",
	)
	# HRMS's hourly auto attendance would otherwise grab these punches and write its own
	# Absent (an IN with no OUT yet) / wrong Present, fighting this module
	for log in logs:
		if not log.skip_auto_attendance:
			frappe.db.set_value("Employee Checkin", log.name, "skip_auto_attendance", 1, update_modified=False)
	sessions = _sessions(logs)
	start_dates = {s["start"].date() for s in sessions}
	for session in sessions:
		if not get_config(employee, session["start"]):
			continue  # session date outside From Date..To Date
		if _settled(session, now):
			continue
		_reconcile(employee, session, cfg, now, start_dates)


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


def _round_in_time(in_time):
	"""In time (shift start): same rule as _round_time (09:20 -> 09:00; 09:30 and later kept)."""
	return _round_time(in_time)


def _reconcile(employee, session, cfg, now, start_dates=()):
	raw_start = session["start"]  # real first IN punch: used for session date / elapsed checks
	date = raw_start.date()
	start = _round_in_time(raw_start)  # stored in_time and used for working hours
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
				if row.status == "Absent":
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
			if day not in start_dates and not any(r.status == "On Leave" for r in _existing(employee, day)):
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

	if len(existing) == 1 and _matches(existing[0], values):
		_apply_overtime(existing[0].name, values)
		_link_logs(existing[0].name, log_names)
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
	_apply_overtime(doc.name, values)
	_link_logs(doc.name, log_names)


def _overtime_hours(values):
	"""Hours beyond the 8 hour standard, rounded down to 15 minutes. Extended hours employees
	always get this, regardless of the employee's "Allow Overtime" flag."""
	if values["status"] != "Present":
		return 0.0
	extra_minutes = int((flt(values["working_hours"]) - STANDARD_HOURS) * 60)
	return max(extra_minutes // 15 * 15, 0) / 60


def _apply_overtime(name, values):
	frappe.db.set_value(
		"Attendance", name, "custom_overtime", _overtime_hours(values), update_modified=False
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
		and (row.get(NOTE_FIELD) or "") == values[NOTE_FIELD]
	)


def _link_logs(attendance, log_names):
	for name in log_names:
		frappe.db.set_value("Employee Checkin", name, "attendance", attendance, update_modified=False)


def _fields():
	fields = ["name", "employee", "attendance_date", "status", "docstatus", "working_hours", "modified"]
	meta = frappe.get_meta("Attendance")
	return fields + ([NOTE_FIELD] if meta.has_field(NOTE_FIELD) else [])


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
