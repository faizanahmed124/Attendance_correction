# Monthly Late Entry Report: employees jinhon ne mahine mein 3 ya zyada dafa late check-in kiya
# Late = Attendance (late_entry = 1); late minutes = Attendance.custom_late_minutes (extra grace se zyada)
# Late Dates mein har din ke saath aane ka waqt (Attendance.in_time): "02 (09:00)"

from datetime import datetime, time, timedelta

import frappe
from frappe.utils import cint, get_first_day, get_last_day, getdate, nowdate

ALLOWED_BRANCHES = [
    "Managerial Staff",
    "Marketing",
    "Permanent Staff With Overtime",
    "Permanent Staff Without Overtime",
]
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]


def _bkey(b):
    return "".join(ch for ch in (b or "").lower() if ch.isalnum())


_ALLOWED_KEYS = {_bkey(b) for b in ALLOWED_BRANCHES}


def short_dept(name):
    return str(name).rsplit(" - ", 1)[0] if name else ""


def emp_num(emp):
    num = "".join(ch for ch in str(emp or "") if ch.isdigit())
    return int(num) if num else 10 ** 9


def to_time(v):
    if isinstance(v, timedelta):
        return (datetime.min + v).time()
    if isinstance(v, time):
        return v
    return None


def execute(filters=None):
    filters = frappe._dict(filters or {})
    today = getdate(nowdate())
    month = MONTHS.index(filters.month) + 1 if filters.month in MONTHS else today.month
    year = cint(filters.year) or today.year
    start = get_first_day(f"{year}-{month:02d}-01")
    end = min(get_last_day(start), today)
    min_count = cint(filters.min_count) or 3
    extra = cint(filters.grace)

    if end < start:
        return get_columns(), [], None, None, []

    # employees
    emp_filters = {"status": "Active"}
    for f in ("department", "branch", "employee", "company"):
        if filters.get(f):
            emp_filters[f] = filters.get(f)
    employees = {
        e.name: e
        for e in frappe.get_all(
            "Employee",
            filters=emp_filters,
            fields=["name", "employee_name", "department", "designation", "branch", "default_shift"],
            limit_page_length=0,
        )
        if _bkey(e.branch) in _ALLOWED_KEYS
    }
    if not employees:
        return get_columns(), [], None, None, []

    # late days come straight from Attendance: late_entry flag + its custom_late_minutes
    late_by_emp = {}
    for a in frappe.db.sql(
        """select employee, attendance_date, custom_late_minutes, in_time
           from `tabAttendance`
           where docstatus = 1 and late_entry = 1
             and status in ('Present', 'Half Day', 'Work From Home')
             and attendance_date between %s and %s
           order by attendance_date""",
        (start, end),
        as_dict=True,
    ):
        late_min = cint(a.custom_late_minutes)
        if a.employee in employees and (not extra or late_min > extra):
            late_by_emp.setdefault(a.employee, []).append((getdate(a.attendance_date), a.in_time, late_min))

    data = []
    for emp, late_days in late_by_emp.items():
        if len(late_days) >= min_count:
            e = employees[emp]
            total = sum(x[2] for x in late_days)
            data.append(
                {
                    "employee": emp,
                    "employee_name": e.employee_name,
                    "department": short_dept(e.department),
                    "designation": e.designation,
                    "late_count": len(late_days),
                    "late_dates": ", ".join(
                        f"{d.strftime('%d')} ({t.strftime('%H:%M') if t else '-'})" for d, t, _ in late_days
                    ),
                    "total_late": f"{total // 60}:{total % 60:02d}",
                }
            )

    data.sort(key=lambda r: (-r["late_count"], emp_num(r["employee"])))

    summary = [
        {"label": "Month", "value": f"{MONTHS[month - 1]} {year}", "datatype": "Data", "indicator": "blue"},
        {"label": f"Employees late {min_count}+ times", "value": len(data), "datatype": "Int", "indicator": "red"},
        {"label": "Total late entries", "value": sum(r["late_count"] for r in data), "datatype": "Int",
         "indicator": "orange"},
    ]
    return get_columns(), data, None, None, summary


def get_columns():
    return [
        {"label": "Employee", "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 110},
        {"label": "Employee Name", "fieldname": "employee_name", "fieldtype": "Data", "width": 190},
        {"label": "Department", "fieldname": "department", "fieldtype": "Data", "width": 160},
        {"label": "Designation", "fieldname": "designation", "fieldtype": "Data", "width": 150},
        {"label": "Late Days", "fieldname": "late_count", "fieldtype": "Int", "width": 90},
        {"label": "Late Dates (arrival time)", "fieldname": "late_dates", "fieldtype": "Data", "width": 360},
        {"label": "Total Late (h:mm)", "fieldname": "total_late", "fieldtype": "Data", "width": 130},
    ]