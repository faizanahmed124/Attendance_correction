# Missing Punch Report (shift + machine ke IN / OUT ke hisaab se)
# Har din employee ki shift dekhi jaati hai, phir us shift ke waqt (start se 3 ghante pehle se le kar
# agle din ki shift shuru hone tak) ke punches:
#   Missing Check-in  = koi IN punch nahi   (IN machines: log_type = IN)
#   Missing Check-out = koi OUT punch nahi  (OUT machines: log_type = OUT)
#   Jis punch par IN / OUT na likha ho: shift ke pehle hisse mein = IN, baad wale mein = OUT
# Jis din koi punch hi nahi (absent / chhutti) woh is report mein nahi aata.

from bisect import bisect_left
from datetime import datetime, time, timedelta

import frappe
from frappe.utils import get_first_day, get_last_day, getdate, nowdate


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
    # From / To Date; na hon to is mahine ki pehli tareekh se kal tak
    start = getdate(filters.from_date) if filters.from_date else get_first_day(today)
    end = getdate(filters.to_date) if filters.to_date else get_last_day(today)
    end = min(end, today - timedelta(days=1))  # aaj ka din abhi poora nahi hua
    if end < start:
        return get_columns(), [], None, None, []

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
    }
    if not employees:
        return get_columns(), [], None, None, []

    shifts = {}
    for s in frappe.get_all("Shift Type", fields=["name", "start_time", "end_time"], limit_page_length=0):
        st, et = to_time(s.start_time), to_time(s.end_time)
        if st and et:
            shifts[s.name] = (st, et)

    assigns = {}
    for a in frappe.get_all(
        "Shift Assignment",
        filters={"docstatus": 1, "status": "Active", "start_date": ["<=", end]},
        fields=["employee", "shift_type", "start_date", "end_date"],
        limit_page_length=0,
    ):
        if a.employee in employees and (not a.end_date or getdate(a.end_date) >= start):
            assigns.setdefault(a.employee, []).append(a)

    punches = {}
    kinds = {}          # employee -> har punch ka IN / OUT / "" (punches ki tarteeb mein)
    shift_on_punch = {}  # (employee, din) -> IN punch par likhi shift
    shift_any = {}       # (employee, din) -> kisi bhi punch par likhi shift
    for c in frappe.db.sql(
        """select employee, time, shift, log_type from `tabEmployee Checkin`
           where time >= %s and time < %s order by time""",
        (f"{start - timedelta(days=1)} 00:00:00", f"{end + timedelta(days=2)} 00:00:00"),
        as_dict=True,
    ):
        if c.employee in employees:
            punches.setdefault(c.employee, []).append(c.time)
            kinds.setdefault(c.employee, []).append((c.log_type or "").upper())
            if c.shift:
                k = (c.employee, c.time.date())
                shift_any.setdefault(k, c.shift)
                # raat ki shift ka OUT agle din aata hai, is liye din ki shift IN punch se
                if (c.log_type or "").upper() != "OUT":
                    shift_on_punch.setdefault(k, c.shift)

    def first_punch(emp, day):
        for t in punches.get(emp, []):
            if t.date() == day:
                return t
        return None

    memo = {}

    def shift_for(emp, day, depth=0):
        k = (emp, day)
        if k not in memo:
            memo[k] = _shift_for(emp, day, depth)
        return memo[k]

    def _shift_for(emp, day, depth):
        # 1) us din ki check-in par likhi shift
        # 2) Shift Assignment; ek se zyada hon (jaise Shift-A aur Shift-B dono) to woh jiska start time
        #    us din ke pehle punch ke sab se qareeb ho
        # 3) Default Shift
        if shift_on_punch.get((emp, day)):
            return shift_on_punch[(emp, day)]
        # sirf OUT punch ho aur woh subah savere (pichhli raat ki shift ka) na ho
        fp = first_punch(emp, day)
        if shift_any.get((emp, day)) and fp and fp.hour >= 8:
            return shift_any[(emp, day)]
        active = [a.shift_type for a in assigns.get(emp, [])
                  if getdate(a.start_date) <= day and (not a.end_date or getdate(a.end_date) >= day)
                  and a.shift_type in shifts]
        if len(active) == 1:
            return active[0]
        if active:
            # har shift ke start ke sab se qareeb IN (ya bina type) punch; OUT punch ko nahi dekhte
            # kyunke pichhli raat ki shift ka OUT subah aata hai
            emp_times = punches.get(emp, [])
            emp_types = kinds.get(emp, [])

            def gap(sh):
                s0 = datetime.combine(day, shifts[sh][0])
                lo = bisect_left(emp_times, s0 - timedelta(hours=5))
                best = 10 ** 9
                j = lo
                while j < len(emp_times) and emp_times[j] < s0 + timedelta(hours=5):
                    if (emp_types[j] if j < len(emp_types) else "") != "OUT":
                        best = min(best, abs((emp_times[j] - s0).total_seconds()))
                    j += 1
                return best
            gaps = {sh: gap(sh) for sh in active}
            best = min(active, key=lambda sh: gaps[sh])
            if gaps[best] >= 10 ** 9 and depth < 7:
                # us din koi IN punch nahi (absent ya IN bhool gaya): pichhle din wali shift hi maan lo
                prev = shift_for(emp, day - timedelta(days=1), depth + 1)
                if prev in active:
                    return prev
            return best
        return employees[emp].default_shift

    # ek se zyada mahine hon to tareekh ke saath mahina bhi (05-11), warna sirf din (05)
    dfmt = "%d" if (start.year, start.month) == (end.year, end.month) else "%d-%m"

    def has_punch(times, t_from, t_to):
        # times sorted hain: t_from se t_to ke beech koi punch hai?
        i = bisect_left(times, t_from)
        return i < len(times) and times[i] < t_to

    def window(emp, day):
        sh = shift_for(emp, day)
        if sh not in shifts:
            return None
        st, et = shifts[sh]
        s_start = datetime.combine(day, st)
        s_end = datetime.combine(day, et)
        if s_end <= s_start:          # raat ki shift, agle din khatam
            s_end += timedelta(days=1)
        return sh, s_start, s_end

    data = []
    for emp, times in punches.items():
        types = kinds.get(emp, [])
        miss_in, miss_out, shift_names = [], [], set()
        day = start
        while day <= end:
            w = window(emp, day)
            if w:
                sh, s_start, s_end = w
                mid = s_start + (s_end - s_start) / 2
                in_from = s_start - timedelta(hours=3)
                # check-out ka waqt: shift khatam hone ke 12 ghante baad tak (overtime), lekin agle din ki
                # shift ke check-in waqt se pehle tak (taake agle din ka punch is din mein na gine)
                out_to = s_end + timedelta(hours=12)
                nw = window(emp, day + timedelta(days=1))
                nxt = (nw[1] if nw else s_start + timedelta(days=1)) - timedelta(hours=3)
                out_to = max(min(out_to, nxt), s_end)
                has_in = has_out = False
                i = bisect_left(times, in_from)
                while i < len(times) and times[i] < out_to:
                    lt = types[i] if i < len(types) else ""
                    if lt == "IN" or (not lt and times[i] < mid):
                        has_in = True
                    elif lt == "OUT" or (not lt and times[i] >= mid):
                        has_out = True
                    i += 1
                if has_in or has_out:         # koi punch nahi = absent, woh yahan nahi
                    if not has_in:
                        miss_in.append(day)
                    if not has_out:
                        miss_out.append(day)
                    if not has_in or not has_out:
                        shift_names.add(sh)
            day += timedelta(days=1)

        if miss_in or miss_out:
            e = employees[emp]
            data.append(
                {
                    "employee": emp,
                    "employee_name": e.employee_name,
                    "department": short_dept(e.department),
                    "designation": e.designation,
                    "shift": ", ".join(sorted(shift_names)),
                    "missing_in": len(miss_in),
                    "missing_out": len(miss_out),
                    "total": len(miss_in) + len(miss_out),
                    "in_dates": ", ".join(d.strftime(dfmt) for d in miss_in),
                    "out_dates": ", ".join(d.strftime(dfmt) for d in miss_out),
                }
            )

    data.sort(key=lambda r: (-r["total"], emp_num(r["employee"])))

    summary = [
        {"label": "Period", "value": f"{start.strftime('%d-%m-%Y')} to {end.strftime('%d-%m-%Y')}",
         "datatype": "Data", "indicator": "blue"},
        {"label": "Employees", "value": len(data), "datatype": "Int", "indicator": "blue"},
        {"label": "Missing Check-in", "value": sum(r["missing_in"] for r in data), "datatype": "Int",
         "indicator": "red"},
        {"label": "Missing Check-out", "value": sum(r["missing_out"] for r in data), "datatype": "Int",
         "indicator": "orange"},
    ]
    return get_columns(), data, None, None, summary


def get_columns():
    return [
        {"label": "Employee", "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 110},
        {"label": "Employee Name", "fieldname": "employee_name", "fieldtype": "Data", "width": 180},
        {"label": "Department", "fieldname": "department", "fieldtype": "Data", "width": 150},
        {"label": "Designation", "fieldname": "designation", "fieldtype": "Data", "width": 140},
        {"label": "Shift", "fieldname": "shift", "fieldtype": "Data", "width": 110},
        {"label": "Missing Check-in", "fieldname": "missing_in", "fieldtype": "Int", "width": 120},
        {"label": "Missing Check-out", "fieldname": "missing_out", "fieldtype": "Int", "width": 125},
        {"label": "Total", "fieldname": "total", "fieldtype": "Int", "width": 70},
        {"label": "Check-in Missing Dates", "fieldname": "in_dates", "fieldtype": "Data", "width": 200},
        {"label": "Check-out Missing Dates", "fieldname": "out_dates", "fieldtype": "Data", "width": 200},
    ]