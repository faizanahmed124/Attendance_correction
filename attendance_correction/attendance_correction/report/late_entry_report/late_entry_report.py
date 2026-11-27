# Late Entry Report: first check-in of the day vs. the employee's shift start (+ grace)

import frappe
from frappe.utils import add_to_date, cint, get_datetime, getdate, nowdate, time_diff_in_seconds


def execute(filters=None):
    filters = frappe._dict(filters or {})
    day = getdate(filters.date or nowdate())
    extra_grace = cint(filters.grace)

    emp_filters = {"status": "Active"}
    for f in ("department", "branch", "employee"):
        if filters.get(f):
            emp_filters[f] = filters.get(f)
    employees = {
        e.name: e
        for e in frappe.get_all(
            "Employee",
            filters=emp_filters,
            fields=["name", "employee_name", "department", "designation", "default_shift"],
            limit_page_length=0,
        )
    }

    # shift of the day: Shift Assignment > shift on the check-in > employee's default shift
    assigned = {}
    for a in frappe.get_all(
        "Shift Assignment",
        filters={"docstatus": 1, "status": "Active", "start_date": ["<=", day]},
        fields=["employee", "shift_type", "end_date"],
        limit_page_length=0,
    ):
        if not a.end_date or getdate(a.end_date) >= day:
            assigned[a.employee] = a.shift_type

    shifts = {
        s.name: s
        for s in frappe.get_all(
            "Shift Type", fields=["name", "start_time", "late_entry_grace_period"], limit_page_length=0
        )
    }

    checkins = {}
    next_day = add_to_date(day, days=1)
    for c in frappe.db.sql(
        """select employee, time, log_type, shift from `tabEmployee Checkin`
           where time >= %s and time < %s order by time""",
        (f"{day} 00:00:00", f"{next_day} 00:00:00"),
        as_dict=True,
    ):
        if c.employee in employees:
            checkins.setdefault(c.employee, []).append(c)

    data = []
    for emp, rows in checkins.items():
        e = employees[emp]
        shift_name = assigned.get(emp) or rows[0].shift or e.default_shift
        st = shifts.get(shift_name)
        if not st or st.start_time is None:
            continue
        start_dt = get_datetime(f"{day} {st.start_time}")
        window = add_to_date(start_dt, hours=-3)  # ignore punches long before the shift (night-shift OUT)
        first_in = next(
            (get_datetime(c.time) for c in rows if c.log_type != "OUT" and get_datetime(c.time) >= window),
            None,
        )
        if not first_in:
            continue
        grace = cint(st.late_entry_grace_period) + extra_grace
        late_min = int(time_diff_in_seconds(first_in, start_dt) // 60)
        if late_min > grace:
            data.append(
                {
                    "employee": emp,
                    "employee_name": e.employee_name,
                    "department": e.department,
                    "designation": e.designation,
                    "shift": shift_name,
                    "shift_start": str(st.start_time).zfill(8)[:5],
                    "first_in": first_in.strftime("%H:%M"),
                    "grace": grace,
                    "late_minutes": late_min,
                    "late_by": f"{late_min // 60}:{late_min % 60:02d}",
                }
            )

    data.sort(key=lambda r: -r["late_minutes"])
    return get_columns(), data


def get_columns():
    return [
        {"label": "Employee", "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 120},
        {"label": "Employee Name", "fieldname": "employee_name", "fieldtype": "Data", "width": 190},
        {"label": "Department", "fieldname": "department", "fieldtype": "Link", "options": "Department", "width": 160},
        {"label": "Designation", "fieldname": "designation", "fieldtype": "Data", "width": 150},
        {"label": "Shift", "fieldname": "shift", "fieldtype": "Link", "options": "Shift Type", "width": 120},
        {"label": "Shift Start", "fieldname": "shift_start", "fieldtype": "Data", "width": 100},
        {"label": "Check-in", "fieldname": "first_in", "fieldtype": "Data", "width": 120},
    ]


# ---- sirf allowed branches + department se " - ATS" hatao + check-in time se sort ----
ALLOWED_BRANCHES = [
    "Managerial Staff",
    "Marketing",
    "Permanent Staff With Overtime",
    "Permanent Staff Without Overtime",
]


def _bkey(b):
    return "".join(ch for ch in (b or "").lower() if ch.isalnum())


_ALLOWED_KEYS = {_bkey(b) for b in ALLOWED_BRANCHES}
_late_entry_execute = execute


def execute(filters=None):
    result = list(_late_entry_execute(filters))
    rows = result[1] or []

    emps = list({r.get("employee") for r in rows if r.get("employee")})
    branch_of = dict(
        frappe.get_all("Employee", filters={"name": ["in", emps]}, fields=["name", "branch"], as_list=True)
    ) if emps else {}
    rows = [r for r in rows if _bkey(branch_of.get(r.get("employee"))) in _ALLOWED_KEYS]

    for r in rows:
        if r.get("department"):
            r["department"] = str(r["department"]).rsplit(" - ", 1)[0]

    for c in result[0]:
        if isinstance(c, dict) and c.get("fieldname") == "department":
            c["fieldtype"] = "Data"
            c.pop("options", None)

    def emp_key(r):
        emp = str(r.get("employee") or "")
        num = "".join(ch for ch in emp if ch.isdigit())
        return (0, int(num), emp) if num else (1, 0, emp)

    result[1] = sorted(rows, key=emp_key)
    return tuple(result)