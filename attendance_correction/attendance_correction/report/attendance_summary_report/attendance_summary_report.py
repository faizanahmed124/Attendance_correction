# Attendance Summary Report: department wise Permanent / Daily Wages / Total staff and Absent (no check-in)

import frappe
from frappe.utils import add_to_date, cint, getdate, nowdate

# Employment Type mein in mein se koi lafz ho to "Daily Wages", warna "Permanent"
DAILY_WORDS = ["daily", "wage", "dihari"]


def is_daily(employment_type):
    t = (employment_type or "").lower()
    return any(w in t for w in DAILY_WORDS)


def short_dept(name):
    return str(name).rsplit(" - ", 1)[0] if name else "No Department"


def execute(filters=None):
    filters = frappe._dict(filters or {})
    day = getdate(filters.date or add_to_date(nowdate(), days=-1))
    next_day = add_to_date(day, days=1)

    emp_filters = {"status": "Active"}
    for f in ("company", "branch", "department"):
        if filters.get(f):
            emp_filters[f] = filters.get(f)
    employees = frappe.get_all(
        "Employee",
        filters=emp_filters,
        fields=["name", "department", "employment_type", "company", "holiday_list",
                "date_of_joining", "relieving_date", "default_shift"],
        limit_page_length=0,
    )
    employees = [
        e for e in employees
        if not (e.date_of_joining and getdate(e.date_of_joining) > day)
        and not (e.relieving_date and getdate(e.relieving_date) < day)
    ]
    
    # shift filter: Shift Assignment > employee ki default shift
    if filters.get("shift"):
        assigned = {}
        for a in frappe.get_all(
            "Shift Assignment",
            filters={"docstatus": 1, "status": "Active", "start_date": ["<=", day]},
            fields=["employee", "shift_type", "end_date"],
            limit_page_length=0,
        ):
            if not a.end_date or getdate(a.end_date) >= day:
                assigned[a.employee] = a.shift_type
        employees = [
            e for e in employees
            if (assigned.get(e.name) or e.default_shift) == filters.shift
        ]

    punched = set(
        frappe.db.sql_list(
            """select distinct employee from `tabEmployee Checkin` where time >= %s and time < %s""",
            (f"{day} 00:00:00", f"{next_day} 00:00:00"),
        )
    )
    on_leave = set(
        frappe.get_all(
            "Leave Application",
            filters={"docstatus": 1, "status": "Approved", "from_date": ["<=", day], "to_date": [">=", day]},
            pluck="employee",
            limit_page_length=0,
        )
    )
    company_lists = {
        c.name: c.default_holiday_list
        for c in frappe.get_all("Company", fields=["name", "default_holiday_list"], limit_page_length=0)
    }
    holiday_lists = set(
        frappe.db.sql_list("""select parent from `tabHoliday` where holiday_date = %s""", (day,))
    )

    depts = {}
    for e in employees:
        d = depts.setdefault(short_dept(e.department), {"permanent": 0, "daily": 0, "total": 0, "absent": 0})
        if is_daily(e.employment_type):
            d["daily"] += 1
        else:
            d["permanent"] += 1
        d["total"] += 1
        hl = e.holiday_list or company_lists.get(e.company)
        if e.name not in punched and e.name not in on_leave and not (hl and hl in holiday_lists):
            d["absent"] += 1

    data = []
    for name in sorted(depts, key=lambda x: (x == "No Department", not x[:1].isalpha(), x.lower())):
        v = depts[name]
        data.append({"department": name, "permanent": v["permanent"], "daily": v["daily"],
                     "total": v["total"], "absent": v["absent"]})

    tot = {k: sum(r[k] for r in data) for k in ("permanent", "daily", "total", "absent")}
    if data:
        data.append({"department": "TOTAL", **tot, "is_total": 1})

    summary = [
        {"label": "Permanent", "value": tot["permanent"], "datatype": "Int", "indicator": "blue"},
        {"label": "Daily Wages", "value": tot["daily"], "datatype": "Int", "indicator": "orange"},
        {"label": "Total Staff", "value": tot["total"], "datatype": "Int", "indicator": "green"},
        {"label": "Absent", "value": tot["absent"], "datatype": "Int", "indicator": "red"},
    ]
    return get_columns(), data, None, None, summary


def get_columns():
    return [
        {"label": "Department", "fieldname": "department", "fieldtype": "Data", "width": 240},
        {"label": "Permanent Staff", "fieldname": "permanent", "fieldtype": "Int", "width": 140},
        {"label": "Daily Wages Staff", "fieldname": "daily", "fieldtype": "Int", "width": 140},
        {"label": "Total Staff", "fieldname": "total", "fieldtype": "Int", "width": 120},
        {"label": "Absent", "fieldname": "absent", "fieldtype": "Int", "width": 110},
    ]