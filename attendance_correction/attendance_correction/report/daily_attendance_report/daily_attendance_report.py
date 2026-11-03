import frappe
from frappe import _
from frappe.utils import getdate, today

# Attendance statuses that count as "present"
PRESENT_STATUSES = ["Present", "Work From Home", "Half Day"]

# A Shift Type whose name contains one of these (case-insensitive) is counted as
# Shift B / Night. Everything else (including attendance with no shift) is Shift A / Day.
# Adjust to match their attendance patterns and inyour Shift Type names
NIGHT_SHIFT_KEYWORDS = ("night", "shift b")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.get("date"):
		filters.date = today()
	getdate(filters.date)  # validate

	return get_columns(), get_data(filters)


def get_columns():
	return [
		{"label": _("SR#"), "fieldname": "sr", "fieldtype": "Data", "width": 60},
		{"label": _("Department"), "fieldname": "department", "fieldtype": "Data", "width": 200},
		{"label": _("Total Workers of Department"), "fieldname": "total_workers", "fieldtype": "Int", "width": 170},
		{"label": _("Shift A Day"), "fieldname": "shift_a", "fieldtype": "Int", "width": 110},
		{"label": _("Shift B Night"), "fieldname": "shift_b", "fieldtype": "Int", "width": 120},
		{"label": _("Absent"), "fieldname": "absent", "fieldtype": "Int", "width": 100},
		{"label": _("Total"), "fieldname": "total", "fieldtype": "Int", "width": 100},
	]


def is_night_shift(shift):
	shift = (shift or "").lower()
	return any(k in shift for k in NIGHT_SHIFT_KEYWORDS)


def get_data(filters):
	emp_filters = {"status": "Active", "date_of_joining": ["<=", filters.date]}
	if filters.get("company"):
		emp_filters["company"] = filters.company
	if filters.get("department"):
		emp_filters["department"] = filters.department

	employees = frappe.get_all("Employee", filters=emp_filters, fields=["name", "department"])
	emp_dept = {e.name: (e.department or "Not Set") for e in employees}

	dept_names = {
		d.name: d.department_name
		for d in frappe.get_all("Department", fields=["name", "department_name"])
	}

	att_filters = {
		"attendance_date": filters.date,
		"docstatus": 1,
		"status": ["in", PRESENT_STATUSES],
		"employee": ["in", list(emp_dept)] if emp_dept else ["in", [""]],
	}
	attendance = frappe.get_all("Attendance", filters=att_filters, fields=["employee", "shift"])

	# one count per employee even if there are duplicate attendance records
	seen = set()
	stats = {}
	for dept in set(emp_dept.values()):
		stats[dept] = {"total_workers": 0, "shift_a": 0, "shift_b": 0}

	for dept in emp_dept.values():
		stats[dept]["total_workers"] += 1

	for a in attendance:
		if a.employee in seen:
			continue
		seen.add(a.employee)
		dept = emp_dept[a.employee]
		key = "shift_b" if is_night_shift(a.shift) else "shift_a"
		stats[dept][key] += 1

	data = []
	for i, dept in enumerate(sorted(stats, key=lambda d: dept_names.get(d, d)), start=1):
		s = stats[dept]
		present = s["shift_a"] + s["shift_b"]
		data.append(
			{
				"sr": i,
				"department": dept_names.get(dept, dept).upper(),
				"total_workers": s["total_workers"],
				"shift_a": s["shift_a"],
				"shift_b": s["shift_b"],
				"absent": s["total_workers"] - present,
				"total": present,
			}
		)
	return data