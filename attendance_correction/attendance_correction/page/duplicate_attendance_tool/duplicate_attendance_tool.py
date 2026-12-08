"""Duplicate Attendance Tool: employees holding more than one live attendance on the same date,
and removal of the records the user ticks.

Deleting goes through the normal cancel + delete of Attendance, so every app's hooks run and a
copy stays in "Deleted Document". A save is all or nothing.
"""

import json

import frappe
from frappe import _
from frappe.utils import cstr, flt, format_date, get_fullname, getdate

from attendance_correction.attendance_correction.overrides.attendance_duplication import STATUS_RANK

PAYROLL_ROLE = "Payroll User"
ROLES = ("System Manager", "HR Manager", PAYROLL_ROLE)

# shown when this site's Attendance has them (custom fields of the installed apps)
OPTIONAL_FIELDS = {
	"duty_h": "custom_duty_hours",
	"ot_h": "custom_overtime",
	"less_h": "custom_less_duty_hour",
	"checkout_note": "custom_checkout_status",
	"checked_by": "custom_checked_by",
}


def ensure_role():
	"""after_migrate: the role that gives payroll staff access to this tool."""
	if not frappe.db.exists("Role", PAYROLL_ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": PAYROLL_ROLE, "desk_access": 1}).insert(
			ignore_permissions=True
		)


def _check_access():
	frappe.only_for(ROLES)


# ---------------------------------------------------------------- reading


@frappe.whitelist(methods=["POST"])
def get_duplicates(from_date, to_date):
	"""One group for every employee and date, within the range, that has more than one
	draft / submitted attendance."""
	_check_access()
	if not from_date or not to_date:
		frappe.throw(_("From Date and To Date are required"))
	from_date, to_date = getdate(from_date), getdate(to_date)
	if from_date > to_date:
		frappe.throw(_("From Date cannot be after To Date"))

	rows = _fetch(from_date, to_date)
	names = [r.name for r in rows]
	employees = list({r.employee for r in rows})
	punches = _punches(names)
	locks = _locks(rows)
	rest_days = _rest_days(names)
	extended = _extended_hours(employees, from_date, to_date)

	groups = {}
	for r in rows:
		key = (r.employee, r.attendance_date)
		group = groups.get(key)
		if not group:
			group = groups[key] = {
				"date": cstr(r.attendance_date),
				"employee": r.employee,
				"employee_name": r.employee_name or "",
				"department": r.department or "",
				"extended_hours": _is_extended(extended.get(r.employee, []), r.attendance_date),
				"records": [],
			}
		group["records"].append(
			{
				"name": r.name,
				"modified": cstr(r.modified),
				"docstatus": r.docstatus,
				"status": r.status,
				"shift": r.shift or "",
				"department": r.department or "",
				"company": r.company or "",
				"in_time": cstr(r.in_time) if r.in_time else "",
				"out_time": cstr(r.out_time) if r.out_time else "",
				"working_hours": flt(r.working_hours, 2),
				"duty_h": flt(r.get("duty_h"), 2),
				"ot_h": flt(r.get("ot_h"), 2),
				"less_h": flt(r.get("less_h"), 2),
				"late_entry": r.late_entry,
				"early_exit": r.early_exit,
				"leave_type": r.leave_type or "",
				"leave_application": r.leave_application or "",
				"checkout_note": r.get("checkout_note") or "",
				"checked_by": r.get("checked_by") or "",
				"created_by": get_fullname(r.owner),
				"creation": cstr(r.creation),
				"punches": punches.get(r.name, []),
				"rest_day": rest_days.get(r.name, ""),
				"locked": locks.get(r.name, ""),
			}
		)

	return {"groups": list(groups.values()), "departments": _departments(groups.values())}


def _departments(groups):
	"""Choices of the Department filter: every active department, plus any the listed records use."""
	names = set(
		frappe.get_all("Department", filters={"is_group": 0, "disabled": 0}, pluck="name", limit_page_length=0)
	)
	names.update(g["department"] for g in groups if g["department"])
	return sorted(names)


def _fetch(from_date, to_date):
	meta = frappe.get_meta("Attendance")
	optional = "".join(
		f", a.`{field}` as `{alias}`" for alias, field in OPTIONAL_FIELDS.items() if meta.has_field(field)
	)
	rows = frappe.db.sql(
		f"""
		select a.name, a.employee, a.attendance_date, coalesce(nullif(a.employee_name, ''), e.employee_name) as employee_name,
			coalesce(nullif(e.department, ''), a.department) as employee_department,
			a.department, a.company, a.shift, a.status, a.docstatus, a.in_time, a.out_time,
			a.working_hours, a.late_entry, a.early_exit, a.leave_type, a.leave_application,
			a.owner, a.creation, a.modified {optional}
		from `tabAttendance` a
		join (
			select employee, attendance_date from `tabAttendance`
			where attendance_date between %(from_date)s and %(to_date)s and docstatus < 2
			group by employee, attendance_date having count(*) > 1
		) d on d.employee = a.employee and d.attendance_date = a.attendance_date
		left join `tabEmployee` e on e.name = a.employee
		where a.docstatus < 2
		order by a.attendance_date, employee_name, a.employee, a.creation, a.name
		""",
		{"from_date": from_date, "to_date": to_date},
		as_dict=True,
	)
	for r in rows:
		r.department = r.department or r.employee_department

	# someone who can open the Attendance list sees here what their User Permissions allow there
	if rows and frappe.has_permission("Attendance", "read"):
		allowed = set(
			frappe.get_list(
				"Attendance",
				filters={"attendance_date": ("between", [from_date, to_date]), "docstatus": ("<", 2)},
				pluck="name",
				limit_page_length=0,
			)
		)
		# an employee's date is shown only with all of its records, never a partial set
		hidden = {(r.employee, r.attendance_date) for r in rows if r.name not in allowed}
		rows = [r for r in rows if (r.employee, r.attendance_date) not in hidden]
	return rows


def _punches(names):
	if not names:
		return {}
	result = {}
	for log in frappe.get_all(
		"Employee Checkin",
		filters={"attendance": ("in", names)},
		fields=["attendance", "log_type", "time"],
		order_by="time asc",
		limit_page_length=0,
	):
		result.setdefault(log.attendance, []).append({"type": log.log_type or "", "time": cstr(log.time)})
	return result


def _locks(rows):
	"""{attendance name: why it may not be deleted}"""
	if not rows:
		return {}
	locks = {}

	if frappe.db.table_exists("Salary Slip"):
		slips = {}
		for slip in frappe.db.sql(
			"""
			select employee, name, start_date, end_date from `tabSalary Slip`
			where docstatus = 1 and start_date <= %(last)s and end_date >= %(first)s
				and employee in %(employees)s
			""",
			{
				"first": min(r.attendance_date for r in rows),
				"last": max(r.attendance_date for r in rows),
				"employees": tuple({r.employee for r in rows}),
			},
			as_dict=True,
		):
			slips.setdefault(slip.employee, []).append(slip)
		for r in rows:
			for slip in slips.get(r.employee, []):
				if slip.start_date <= r.attendance_date <= slip.end_date:
					locks[r.name] = _("Salary Slip {0} is submitted").format(slip.name)

	# another app's correction request: deleting under it would leave it pointing at nothing
	if frappe.db.table_exists("Attendance Draft"):
		for name, draft in frappe.db.sql(
			"""
			select attendance, name from `tabAttendance Draft`
			where docstatus < 2 and attendance in %(names)s
			""",
			{"names": tuple(r.name for r in rows)},
		):
			locks.setdefault(name, _("Attendance Draft {0} exists for this record").format(draft))

	return locks


def _rest_days(names):
	if not names or not frappe.db.table_exists("Rest Day"):
		return {}
	return dict(
		frappe.db.sql(
			"select attendance, name from `tabRest Day` where docstatus = 1 and attendance in %(names)s",
			{"names": tuple(names)},
		)
	)


def _extended_hours(employees, from_date, to_date):
	"""{employee: Extended Hours periods that touch the range}"""
	if not employees or not frappe.db.table_exists("Extended Hours Employee"):
		return {}
	rows = frappe.get_all(
		"Extended Hours Employee",
		filters={"enabled": 1, "employee": ("in", employees)},
		fields=["employee", "from_date", "to_date"],
		limit_page_length=0,
	)
	periods = {}
	for r in rows:
		if (not r.from_date or getdate(r.from_date) <= to_date) and (not r.to_date or from_date <= getdate(r.to_date)):
			periods.setdefault(r.employee, []).append(r)
	return periods


def _is_extended(periods, date):
	"""Whether the Extended Hours job rebuilds the attendance of `date` from check-ins."""
	return any(
		(not p.from_date or getdate(p.from_date) <= date) and (not p.to_date or date <= getdate(p.to_date))
		for p in periods
	)


# ---------------------------------------------------------------- deleting


@frappe.whitelist(methods=["POST"])
def delete_records(selections):
	"""selections: JSON list of {employee, date, seen: {attendance: modified}, delete: [attendance]}.

	`seen` is what the user was looking at. If the records of that employee / date differ now,
	nothing is deleted: the decision was made on outdated information.
	"""
	_check_access()
	selections = json.loads(selections) if isinstance(selections, str) else selections
	if not selections:
		frappe.throw(_("Nothing selected"))
	if not all(s.get("date") for s in selections):
		frappe.throw(_("Invalid request: a date is missing"))
	if len({(s["employee"], getdate(s["date"])) for s in selections}) != len(selections):
		frappe.throw(_("Invalid request: an employee is listed twice for one date"))

	# check everything before touching anything
	plan = []
	for sel in sorted(selections, key=lambda s: (s["employee"], getdate(s["date"]))):
		plan.append(_validate_selection(getdate(sel["date"]), sel))

	deleted = []
	for employee, date, doomed, remaining in plan:
		punches = []
		for row in doomed:
			punches += [(p, row) for p in _delete(row, remaining)]
			deleted.append(row.name)
		_reassign_punches(punches, remaining)
		_refresh_draft_slips(employee, date)

	return {"deleted": len(deleted), "employees": len({p[0] for p in plan})}


def _validate_selection(date, sel):
	employee = sel["employee"]
	wanted = set(sel.get("delete") or [])
	if not wanted:
		frappe.throw(_("Nothing selected for employee {0}").format(employee))

	# same lock the Extended Hours sync takes, so it cannot rewrite this employee meanwhile
	frappe.db.get_value("Employee", employee, "name", for_update=True)
	live = frappe.db.sql(
		"""
		select name, employee, attendance_date, status, docstatus, shift, modified
		from `tabAttendance`
		where employee = %s and attendance_date = %s and docstatus < 2
		for update
		""",
		(employee, date),
		as_dict=True,
	)

	if {r.name: cstr(r.modified) for r in live} != (sel.get("seen") or {}) or not wanted <= {r.name for r in live}:
		frappe.throw(
			_("Attendance of {0} on {1} has changed since this screen was loaded. Nothing was deleted. Please review the refreshed list and try again.").format(
				employee, format_date(date)
			),
			title=_("Records changed"),
		)

	doomed = [r for r in live if r.name in wanted]
	locks = _locks(doomed)
	if locks:
		frappe.throw(
			"<br>".join(f"{frappe.utils.escape_html(n)}: {frappe.utils.escape_html(why)}" for n, why in locks.items()),
			title=_("These records cannot be deleted"),
		)

	if frappe.has_permission("Attendance", "delete"):
		# honour User Permissions of users who also have normal rights on Attendance
		for row in doomed:
			if not frappe.has_permission("Attendance", "delete", doc=row.name):
				frappe.throw(_("You are not permitted to delete {0}").format(row.name), frappe.PermissionError)

	return employee, date, doomed, [r for r in live if r.name not in wanted]


def _best(rows, shift):
	"""The remaining record that takes over what pointed at a deleted one."""
	return max(
		rows,
		key=lambda r: (r.shift == shift, r.docstatus, STATUS_RANK.get(r.status, 2), r.modified),
	)


def _delete(row, remaining):
	"""Cancel (if submitted) and delete one attendance. Returns the check-ins that were linked to it."""
	punches = frappe.get_all("Employee Checkin", filters={"attendance": row.name}, pluck="name", limit_page_length=0)

	# before cancelling: a submitted Rest Day linking the record would block it
	if frappe.db.table_exists("Rest Day"):
		keeper = _best(remaining, row.shift).name if remaining else None
		frappe.db.set_value("Rest Day", {"attendance": row.name}, "attendance", keeper, update_modified=False)

	if row.docstatus == 1:
		doc = frappe.get_doc("Attendance", row.name)
		# access to the tool was checked above; Payroll User has no rights on Attendance itself
		doc.flags.ignore_permissions = True
		muted = frappe.flags.mute_messages
		frappe.flags.mute_messages = True  # one "unlinked check-ins" popup per record is noise
		try:
			doc.cancel()
		finally:
			frappe.flags.mute_messages = muted

	frappe.db.set_value("Employee Checkin", {"attendance": row.name}, "attendance", None, update_modified=False)
	frappe.delete_doc("Attendance", row.name, force=True, ignore_permissions=True)
	return punches


def _reassign_punches(punches, remaining):
	"""Check-ins of deleted records move to a remaining one. With nothing remaining they are
	excluded from auto attendance, which would otherwise create the deleted record again."""
	for name, row in punches:
		if remaining:
			values = {"attendance": _best(remaining, row.shift).name}
		else:
			values = {"skip_auto_attendance": 1}
		frappe.db.set_value("Employee Checkin", name, values, update_modified=False)


def _refresh_draft_slips(employee, date):
	"""Recalculate draft Salary Slips once the deletion is committed. (The cancel hook of
	overtime_in_salary can run before the commit, and draft records have no cancel at all.)"""
	if "overtime_in_salary" not in frappe.get_installed_apps():
		return
	frappe.enqueue(
		"overtime_in_salary.overtime_in_salary.utils.salary_triggers.auto_recalculate_draft_slips",
		queue="short",
		enqueue_after_commit=True,
		employee=employee,
		from_date=date,
		to_date=date,
	)
