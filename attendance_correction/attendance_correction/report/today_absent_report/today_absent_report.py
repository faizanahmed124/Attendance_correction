# Absent Report
#   Purani date : status Attendance list se (Absent / On Leave / Half Day)
#   Aaj ki date : attendance abhi bani nahi hoti, is liye CHECK-IN se:
#                 jis ka aaj koi check-in nahi (aur shift shuru ho chuki, chhutti / leave nahi) = Absent
# Default date: yesterday. Sirf allowed branches ka staff.

from datetime import datetime, timedelta

import frappe
from frappe.utils import add_to_date, cint, get_datetime, getdate, now_datetime, nowdate

ALLOWED_BRANCHES = [
    "Managerial Staff",
    "Marketing",
    "Permanent Staff With Overtime",
    "Permanent Staff Without Overtime",
]


def _bkey(b):
    return "".join(ch for ch in (b or "").lower() if ch.isalnum())


_ALLOWED_KEYS = {_bkey(b) for b in ALLOWED_BRANCHES}


def short_dept(name):
    return str(name).rsplit(" - ", 1)[0] if name else ""


def emp_key(d):
    emp = str(d["employee"] or "")
    num = "".join(ch for ch in emp if ch.isdigit())
    return (0, int(num), emp) if num else (1, 0, emp)


def _to_time(v):
    if isinstance(v, timedelta):
        return (datetime.min + v).time()
    return v


def execute(filters=None):
    filters = frappe._dict(filters or {})
    day = getdate(filters.date or add_to_date(nowdate(), days=-1))
    show_all = cint(filters.show_leave_holiday)
    today_mode = day >= getdate(nowdate())   # aaj (ya aage) ki date: check-in se

    emp_filters = {"status": "Active"}
    for f in ("department", "branch", "employee", "company"):
        if filters.get(f):
            emp_filters[f] = filters.get(f)
    employees = frappe.get_all(
        "Employee",
        filters=emp_filters,
        fields=["name", "employee_name", "department", "designation", "branch", "company",
                "default_shift", "date_of_joining", "relieving_date", "cell_number", "holiday_list"],
        limit_page_length=0,
    )
    employees = [
        e for e in employees
        if _bkey(e.branch) in _ALLOWED_KEYS
        and not (e.date_of_joining and getdate(e.date_of_joining) > day)
        and not (e.relieving_date and getdate(e.relieving_date) < day)
    ]

    # Attendance list: us din ki submitted attendance
    att = {}
    for a in frappe.get_all(
        "Attendance",
        filters={"attendance_date": day, "docstatus": 1},
        fields=["name", "employee", "status", "leave_type", "shift"],
        limit_page_length=0,
    ):
        att[a.employee] = a

    # shift of the day: Shift Assignment > employee's default shift
    assigned = {}
    for a in frappe.get_all(
        "Shift Assignment",
        filters={"docstatus": 1, "status": "Active", "start_date": ["<=", day]},
        fields=["employee", "shift_type", "end_date"],
        limit_page_length=0,
    ):
        if not a.end_date or getdate(a.end_date) >= day:
            assigned[a.employee] = a.shift_type

    if today_mode:
        return execute_today(filters, day, show_all, employees, att, assigned)

    counts = {"Present": 0, "Absent": 0, "On Leave": 0, "Half Day": 0, "Work From Home": 0, "Not marked": 0}
    data = []
    for e in employees:
        a = att.get(e.name)
        status = a.status if a else "Not marked"
        counts[status] = counts.get(status, 0) + 1

        if status == "Absent":
            label = "Absent"
        elif show_all and status in ("On Leave", "Half Day"):
            label = status + (": " + a.leave_type if a and a.leave_type else "")
        else:
            continue

        data.append(
            {
                "employee": e.name,
                "employee_name": e.employee_name,
                "department": short_dept(e.department),
                "designation": e.designation,
                "branch": e.branch,
                "shift": (a.shift if a and a.shift else None) or assigned.get(e.name) or e.default_shift,
                "mobile": e.cell_number,
                "status": label,
                "attendance": a.name if a else None,
            }
        )

    data.sort(key=emp_key)

    summary = [
        {"label": "Total employees", "value": len(employees), "datatype": "Int", "indicator": "blue"},
        {"label": "Present", "value": counts["Present"] + counts["Work From Home"], "datatype": "Int",
         "indicator": "green"},
        {"label": "Absent", "value": counts["Absent"], "datatype": "Int", "indicator": "red"},
        {"label": "On Leave", "value": counts["On Leave"], "datatype": "Int", "indicator": "orange"},
        {"label": "Half Day", "value": counts["Half Day"], "datatype": "Int", "indicator": "yellow"},
        {"label": "Not marked", "value": counts["Not marked"], "datatype": "Int", "indicator": "gray"},
    ]
    return get_columns(), data, None, None, summary


def execute_today(filters, day, show_all, employees, att, assigned):
    """Aaj ki date: check-in ke hisaab se."""
    now = now_datetime()
    names = [e.name for e in employees]

    # aaj ke check-ins (din shuru se ab tak)
    punched = set()
    if names:
        for r in frappe.db.sql(
            """SELECT DISTINCT employee FROM `tabEmployee Checkin`
               WHERE time >= %s AND time < %s AND employee IN %s""",
            (f"{day} 00:00:00", f"{day + timedelta(days=1)} 00:00:00", tuple(names)),
        ):
            punched.add(r[0])

    # aaj ki approved leave (Leave Application)
    leaves = {}
    if names:
        for l in frappe.get_all(
            "Leave Application",
            filters={"docstatus": 1, "status": "Approved", "from_date": ["<=", day],
                     "to_date": [">=", day], "employee": ["in", names]},
            fields=["employee", "leave_type", "half_day", "half_day_date"],
            limit_page_length=0,
        ):
            leaves[l.employee] = l

    # aaj ki chhutti (employee ki Holiday List, warna company ki default)
    company_hl = {}
    holidays = {}
    for h in frappe.get_all("Holiday", filters={"holiday_date": day, "parenttype": "Holiday List"},
                            fields=["parent", "description"], limit_page_length=0):
        holidays[h.parent] = frappe.utils.strip_html(h.description or "") or "Holiday"

    def holiday_of(e):
        hl = e.holiday_list
        if not hl and e.company:
            if e.company not in company_hl:
                company_hl[e.company] = frappe.db.get_value("Company", e.company, "default_holiday_list")
            hl = company_hl[e.company]
        return holidays.get(hl) if hl else None

    # shift timings
    shift_start = {}
    for s in frappe.get_all("Shift Type", fields=["name", "start_time", "begin_check_in_before_shift_start_time"],
                            limit_page_length=0):
        st = _to_time(s.start_time)
        if st:
            shift_start[s.name] = st

    counts = {"Present": 0, "Absent": 0, "On Leave": 0, "Half Day": 0, "Holiday": 0, "Shift not started": 0}
    data = []
    for e in employees:
        a = att.get(e.name)
        shift = (a.shift if a and a.shift else None) or assigned.get(e.name) or e.default_shift
        lv = leaves.get(e.name)
        hol = holiday_of(e)

        if e.name in punched or (a and a.status in ("Present", "Work From Home")):
            status, label = "Present", None
        elif lv and not (lv.half_day and lv.half_day_date and getdate(lv.half_day_date) == day):
            status, label = "On Leave", "On Leave: " + (lv.leave_type or "")
        elif a and a.status == "On Leave":
            status, label = "On Leave", "On Leave" + (": " + a.leave_type if a.leave_type else "")
        elif lv or (a and a.status == "Half Day"):
            status, label = "Half Day", "Half Day" + (": " + lv.leave_type if lv and lv.leave_type else "")
        elif hol:
            status, label = "Holiday", "Holiday: " + hol
        elif shift in shift_start and now < datetime.combine(day, shift_start[shift]):
            # shift abhi shuru hi nahi hui (jaise raat ki shift) - abhi absent nahi
            status, label = "Shift not started", None
        else:
            status, label = "Absent", "Absent (no check-in)"

        counts[status] += 1
        if status == "Absent" or (show_all and status in ("On Leave", "Half Day", "Holiday")):
            data.append(
                {
                    "employee": e.name,
                    "employee_name": e.employee_name,
                    "department": short_dept(e.department),
                    "designation": e.designation,
                    "branch": e.branch,
                    "shift": shift,
                    "mobile": e.cell_number,
                    "status": label,
                    "attendance": a.name if a else None,
                }
            )

    data.sort(key=emp_key)

    summary = [
        {"label": "Total employees", "value": len(employees), "datatype": "Int", "indicator": "blue"},
        {"label": "Checked in", "value": counts["Present"], "datatype": "Int", "indicator": "green"},
        {"label": "Absent (no check-in)", "value": counts["Absent"], "datatype": "Int", "indicator": "red"},
        {"label": "On Leave", "value": counts["On Leave"], "datatype": "Int", "indicator": "orange"},
        {"label": "Half Day", "value": counts["Half Day"], "datatype": "Int", "indicator": "yellow"},
        {"label": "Holiday", "value": counts["Holiday"], "datatype": "Int", "indicator": "gray"},
        {"label": "Shift not started", "value": counts["Shift not started"], "datatype": "Int", "indicator": "gray"},
    ]
    return get_columns(), data, None, None, summary


def get_columns():
    return [
        {"label": "Employee", "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 120},
        {"label": "Employee Name", "fieldname": "employee_name", "fieldtype": "Data", "width": 190},
        {"label": "Department", "fieldname": "department", "fieldtype": "Data", "width": 160},
        {"label": "Designation", "fieldname": "designation", "fieldtype": "Data", "width": 140},
        {"label": "Branch", "fieldname": "branch", "fieldtype": "Link", "options": "Branch", "width": 150},
        {"label": "Shift", "fieldname": "shift", "fieldtype": "Link", "options": "Shift Type", "width": 120},
        {"label": "Mobile", "fieldname": "mobile", "fieldtype": "Data", "width": 120},
        {"label": "Status", "fieldname": "status", "fieldtype": "Data", "width": 170},
        {"label": "Attendance", "fieldname": "attendance", "fieldtype": "Link", "options": "Attendance", "width": 140},
    ]