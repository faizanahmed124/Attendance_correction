# Monthly Late Entry Report: employees jinhon ne mahine mein 3 ya zyada dafa late check-in kiya
# Late = shift start + grace (Shift Type ka late entry grace) + extra grace se baad pehli check-in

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

    # shift types
    shifts = {}
    for s in frappe.get_all("Shift Type", fields=["name", "start_time", "late_entry_grace_period"], limit_page_length=0):
        t = to_time(s.start_time)
        if t:
            shifts[s.name] = (t, cint(s.late_entry_grace_period))

    # shift assignments overlapping the month
    assigns = {}
    for a in frappe.get_all(
        "Shift Assignment",
        filters={"docstatus": 1, "status": "Active", "start_date": ["<=", end]},
        fields=["employee", "shift_type", "start_date", "end_date"],
        limit_page_length=0,
    ):
        if a.employee in employees and (not a.end_date or getdate(a.end_date) >= start):
            assigns.setdefault(a.employee, []).append(a)

    # check-ins (one query)
    checkins = {}
    for c in frappe.db.sql(
        """select employee, time, shift from `tabEmployee Checkin`
           where time >= %s and time < %s order by time""",
        (f"{start} 00:00:00", f"{end + timedelta(days=2)} 00:00:00"),
        as_dict=True,
    ):
        if c.employee in employees:
            checkins.setdefault(c.employee, []).append(c)

    def shift_for(emp, day, day_checkins):
        for a in assigns.get(emp, []):
            if getdate(a.start_date) <= day and (not a.end_date or getdate(a.end_date) >= day):
                return a.shift_type
        for c in day_checkins:
            if c.shift:
                return c.shift
        return employees[emp].default_shift

    data = []
    for emp, rows in checkins.items():
        late_days = []
        day = start
        while day <= end:
            day_checkins = [c for c in rows if c.time.date() == day]
            sh = shift_for(emp, day, day_checkins)
            if sh in shifts:
                st, grace = shifts[sh]
                shift_start = datetime.combine(day, st)
                w_from, w_to = shift_start - timedelta(hours=3), shift_start + timedelta(hours=12)
                first = next((c.time for c in rows if w_from <= c.time < w_to), None)
                if first:
                    late_min = int((first - shift_start).total_seconds() // 60)
                    if late_min > grace + extra:
                        late_days.append((day, first, late_min))
            day += timedelta(days=1)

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
                    "late_dates": ", ".join(d.strftime("%d") for d, _, _ in late_days),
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
        {"label": "Late Dates", "fieldname": "late_dates", "fieldtype": "Data", "width": 260},
        {"label": "Total Late (h:mm)", "fieldname": "total_late", "fieldtype": "Data", "width": 130},
    ]