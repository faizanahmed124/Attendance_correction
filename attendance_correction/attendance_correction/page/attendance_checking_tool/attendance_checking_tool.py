import json

import frappe
from frappe import _
from frappe.utils import getdate

EVENT = "attendance_checked"


def _check_access():
	if not frappe.has_permission("Attendance", "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def get_records(from_date=None, to_date=None, department=None, branch=None, employee=None):
	"""One row per attendance record in range, with who (if anyone) has checked it."""
	_check_access()
	if not from_date or not to_date:
		frappe.throw(_("From Date and To Date are required"))
	if getdate(from_date) > getdate(to_date):
		frappe.throw(_("From Date cannot be after To Date"))

	rows = _query(from_date, to_date, department, branch, employee)

	for r in rows:
		r["attendance_date"] = str(r.attendance_date)
		r["in_time"] = str(r.in_time)[11:16] if r.in_time else ""
		r["out_time"] = str(r.out_time)[11:16] if r.out_time else ""
	return {"rows": rows, "user": frappe.utils.get_fullname(frappe.session.user)}


def _query(from_date, to_date, department=None, branch=None, employee=None):
	cond, vals = "", {"from_date": from_date, "to_date": to_date}
	if department:
		# Department is a tree: include child departments; the root ("All Departments") means no filter
		d = frappe.db.get_value("Department", department, ["lft", "rgt", "parent_department"], as_dict=True)
		if not d:
			cond += " and a.department = %(department)s"
			vals["department"] = department
		elif d.parent_department:
			cond += " and a.department in (select name from `tabDepartment` where lft >= %(d_lft)s and rgt <= %(d_rgt)s)"
			vals.update(d_lft=d.lft, d_rgt=d.rgt)
	if employee:
		cond += " and a.employee = %(employee)s"
		vals["employee"] = employee.strip()
	if branch:
		cond += " and e.branch = %(branch)s"
		vals["branch"] = branch

	# single query: joins employee (branch filter) and check records (no big IN lists)
	rows = frappe.db.sql(
		f"""
		select a.employee, a.employee_name, a.attendance_date, a.status, a.department, a.shift,
			a.in_time, a.out_time, a.custom_duty_hours as duty_h, a.custom_overtime as ot_h, a.custom_less_duty_hour as ldh,
			if(c.name is null, 0, 1) as checked,
			coalesce(nullif(c.checked_by_name, ''), c.checked_by, '') as checked_by
		from `tabAttendance` a
		join `tabEmployee` e on e.name = a.employee
		left join `tabAttendance Check` c
			on c.employee = a.employee and c.attendance_date = a.attendance_date
		where a.docstatus = 1 and a.attendance_date between %(from_date)s and %(to_date)s {cond}
		order by a.attendance_date asc, a.employee_name asc
		""",
		vals,
		as_dict=True,
	)
	return rows


@frappe.whitelist(methods=["POST"])
def save_checks(checked=None):
	"""checked: JSON list of {employee, attendance_date}. Checks cannot be removed."""
	_check_access()
	checked = json.loads(checked or "[]")

	added = 0
	for r in checked:
		if frappe.db.exists("Attendance Check", {"employee": r["employee"], "attendance_date": r["attendance_date"]}):
			continue
		frappe.get_doc(
			{"doctype": "Attendance Check", "employee": r["employee"], "attendance_date": r["attendance_date"]}
		).insert(ignore_permissions=True)
		added += 1
	if added:
		# tell every open checking tool, whoever the user is
		frappe.publish_realtime(EVENT, after_commit=True)
	return {"added": added, "user": frappe.utils.get_fullname(frappe.session.user)}


@frappe.whitelist(methods=["POST"])
def get_checks(from_date, to_date):
	"""Everything checked (by anyone) in the range, to refresh a screen that is already open."""
	_check_access()
	checks = frappe.db.sql(
		"""
		select employee, attendance_date, coalesce(nullif(checked_by_name, ''), checked_by) as checked_by
		from `tabAttendance Check`
		where attendance_date between %s and %s
		""",
		(from_date, to_date),
		as_dict=True,
	)
	for c in checks:
		c.attendance_date = str(c.attendance_date)
	return {"checks": checks}
