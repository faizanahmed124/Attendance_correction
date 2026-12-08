import frappe
import json
from frappe.model.document import Document
from frappe.utils import flt, formatdate, format_datetime, get_fullname, add_days, getdate, strip_html
from datetime import datetime, timedelta

# -----------------------------
# Helper Function
# -----------------------------
def convert_to_mysql_datetime(dt_str):
    """
    Convert 'DD-MM-YYYY HH:mm:ss', 'DD-MM-YYYY HH:mm' or 'DD-MM-YYYY' to MySQL DATETIME 'YYYY-MM-DD HH:MM:SS'
    (seconds are kept, so saving a row never changes the punch time)
    If input is None or empty, return None
    """
    if not dt_str:
        return None
    dt_str = dt_str.strip()
    for fmt in ("%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d-%m-%Y"):
        try:
            return datetime.strptime(dt_str, fmt).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    frappe.log_error(f"Date conversion failed for '{dt_str}'", "Attendance Date Conversion")
    return None

# -----------------------------
# Get Attendance Records
# -----------------------------
@frappe.whitelist()
def get_attendance_records(employee=None, department=None, shift=None, from_date=None, to_date=None):
    filters = {}

    if employee:
        filters["employee"] = employee
    if department:
        filters["department"] = department
    if shift:
        filters["shift"] = shift
    if from_date and to_date:
        filters["attendance_date"] = ["between", [from_date, to_date]]

    attendance_records = frappe.get_all(
        "Attendance",
        filters=filters,
        fields=[
            "name", "employee", "employee_name", "attendance_date", "status",
            "custom_duty_hours", "custom_overtime", "custom_less_duty_hour",
            "in_time", "out_time", "docstatus",
            "working_hours", "shift", "owner", "modified_by", "leave_type",
            "late_entry", "early_exit", "custom_late_minutes",
        ] + [f for f in ("attendance_request", "leave_application")
             if frappe.get_meta("Attendance").has_field(f)],
    )

    # ✅ Sort: date ascending, phir employee ID numeric ascending (1001, 1002, ...)
    def sort_key(row):
        emp = str(row.get("employee") or "")
        emp_num = int(emp) if emp.isdigit() else float("inf")
        return (row.get("attendance_date"), emp_num, emp)

    attendance_records.sort(key=sort_key)

    # Reason column: explains every row (needs the raw datetimes, so before formatting).
    # It must never stop the tool from loading: on any error the column stays empty.
    try:
        add_reasons(attendance_records)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Attendance Correction: reason column failed")
        for row in attendance_records:
            row.setdefault("absent_reason", "")
            row.setdefault("reason_level", "")

    # Format dates AFTER sorting
    for row in attendance_records:
        if row.get("attendance_date"):
            row["attendance_date"] = formatdate(row["attendance_date"], "dd-MM-yyyy")
        if row.get("in_time"):
            row["in_time"] = format_datetime(row["in_time"], "dd-MM-yyyy HH:mm:ss")
        if row.get("out_time"):
            row["out_time"] = format_datetime(row["out_time"], "dd-MM-yyyy HH:mm:ss")

    return attendance_records
# -----------------------------
# Reason column (read-only): explains every row with the policies of
# attendance_custom_logic (in_time_logic, overtime_calculation, sandwich,
# absent_if_no_checkin, holiday_logic, duplicate_inactive_attendance, leave)
# -----------------------------
SYSTEM_USERS = ("Administrator", "Guest", "")
STANDARD_HOURS = 8.0


def _hm(dt):
    if not dt:
        return "-"
    return dt.strftime("%H:%M:%S") if getattr(dt, "second", 0) else dt.strftime("%H:%M")


def _dhm(dt):
    if not dt:
        return "-"
    return dt.strftime("%d-%m %H:%M:%S") if getattr(dt, "second", 0) else dt.strftime("%d-%m %H:%M")


def _dmy(d):
    return d.strftime("%a %d-%m") if d else "-"


def _mins(m):
    """minutes (may have a fraction) -> '2 h 5 min 23 sec'"""
    secs = int(round(flt(m) * 60))
    h, rest = divmod(secs, 3600)
    mi, se = divmod(rest, 60)
    out = []
    if h:
        out.append(f"{h} h")
    if mi:
        out.append(f"{mi} min")
    if se:
        out.append(f"{se} sec")
    return " ".join(out) or "0 min"


def _to_time(td):
    """Shift Type start/end come as timedelta; turn them into a time of day."""
    if td is None:
        return None
    if hasattr(td, "hour"):
        return td
    secs = int(td.total_seconds()) % 86400
    return (datetime.min + timedelta(seconds=secs)).time()


def _ot_policy(worked_min, late_min):
    """overtime_calculation.py: minutes over 8 h; on time -> down to 30 min,
    late -> 15-min slabs (<15:0, <30:15, <45:30, <70:45, else down to 15)."""
    ot = worked_min - 480
    if ot <= 0:
        return 0
    if not late_min:
        return (ot // 30) * 30
    if ot < 15:
        return 0
    if ot < 30:
        return 15
    if ot < 45:
        return 30
    if ot < 70:
        return 45
    return (ot // 15) * 15


def add_reasons(rows):
    """row["absent_reason"] = why the row looks the way it does (all statuses);
    row["reason_level"] = bad / warn / info / ok (only used for the colour)."""
    for r in rows:
        r["absent_reason"] = ""
        r["reason_level"] = ""
        r["reason_policy"] = ""
    if not rows:
        return

    employees = list({r["employee"] for r in rows})
    dates = [getdate(r["attendance_date"]) for r in rows]
    d_from, d_to = min(dates), max(dates)

    emp = {e.name: e for e in frappe.get_all(
        "Employee", filters={"name": ["in", employees]},
        fields=["name", "default_shift", "holiday_list", "company", "custom_allow_overtime",
                "employment_type", "status", "relieving_date"])}

    shift_names = {r.get("shift") for r in rows if r.get("shift")} | {
        e.default_shift for e in emp.values() if e.default_shift}
    shifts = {}
    if shift_names:
        for st in frappe.get_all(
                "Shift Type", filters={"name": ["in", list(shift_names)]},
                fields=["name", "start_time", "end_time", "late_entry_grace_period",
                        "early_exit_grace_period"]):
            st.start = _to_time(st.start_time)
            st.end = _to_time(st.end_time)
            shifts[st.name] = st

    # holidays (the policies use the EMPLOYEE's holiday list); a wider window for sandwich blocks
    lists = list({e.holiday_list for e in emp.values() if e.holiday_list})
    holidays = {}
    if lists:
        for h in frappe.get_all(
                "Holiday",
                filters={"parent": ["in", lists], "holiday_date": ["between", [add_days(d_from, -10), add_days(d_to, 10)]]},
                fields=["parent", "holiday_date", "description", "weekly_off"]):
            holidays[(h.parent, getdate(h.holiday_date))] = h

    # sandwich: statuses around holiday blocks, only for employees Absent on a holiday
    sandwich_emps = list({
        r["employee"] for r in rows
        if r.get("status") == "Absent" and (emp.get(r["employee"]) or {}).get("holiday_list")
        and (emp[r["employee"]].holiday_list, getdate(r["attendance_date"])) in holidays})
    around = {}
    if sandwich_emps:
        for a in frappe.get_all(
                "Attendance",
                filters={"employee": ["in", sandwich_emps], "docstatus": 1,
                         "attendance_date": ["between", [add_days(d_from, -10), add_days(d_to, 10)]]},
                fields=["employee", "attendance_date", "status"]):
            around[(a.employee, getdate(a.attendance_date))] = a.status

    # device punches: only for Absent rows without IN / OUT
    need = [r for r in rows if (r.get("status") == "Absent" and not r.get("in_time") and not r.get("out_time"))
            or (r.get("in_time") and r.get("out_time") and r["out_time"] <= r["in_time"])]
    punch_emps = list({r["employee"] for r in need})
    checkins = {}
    if punch_emps:
        has_shift_start = frappe.db.has_column("Employee Checkin", "shift_start")
        has_skip = frappe.db.has_column("Employee Checkin", "skip_auto_attendance")
        day_expr = "DATE(COALESCE(shift_start, time))" if has_shift_start else "DATE(time)"
        skip_expr = "SUM(COALESCE(skip_auto_attendance, 0))" if has_skip else "0"
        p_from = min(getdate(r["attendance_date"]) for r in need)
        p_to = max(getdate(r["attendance_date"]) for r in need)
        for c in frappe.db.sql(f"""
            SELECT employee, {day_expr} AS day, COUNT(*) AS n, MIN(time) AS first_punch,
                MAX(time) AS last_punch, {skip_expr} AS skipped
            FROM `tabEmployee Checkin`
            WHERE employee IN %(employees)s
            AND time >= %(d_from)s AND time < %(d_to_next)s
            GROUP BY employee, {day_expr}
        """, {"employees": punch_emps, "d_from": p_from, "d_to_next": add_days(p_to, 2)}, as_dict=True):
            checkins[(c.employee, getdate(c.day))] = c

    ctx = frappe._dict(holidays=holidays, around=around)
    for r in rows:
        e = emp.get(r["employee"]) or frappe._dict()
        day = getdate(r["attendance_date"])
        st = shifts.get(r.get("shift") or e.default_shift)
        hol = holidays.get((e.holiday_list, day)) if e.holiday_list else None
        try:
            text, level, policy = _reason(r, day, st, e, hol, checkins.get((r["employee"], day)), ctx)
        except Exception:
            frappe.log_error(frappe.get_traceback(), f"Attendance reason failed: {r.get('name')}")
            text, level, policy = "", "", ""
        r["absent_reason"], r["reason_level"], r["reason_policy"] = text, level, policy


# plain-language rules, shown under the reason only when a rule changed the result
POL_MIN_HRS = "Minimum {h} hours are required to be marked present ({other})."
POL_SANDWICH = "Sandwich rule: when an employee is absent on the working days before and after a holiday, the holiday is also marked absent."
POL_ONE_PUNCH = "A day with only one punch has no working hours, so it is marked absent."
POL_INACTIVE = "Inactive / left employees are marked absent automatically."
POL_IN_TIME = "Check-in is taken as the shift start time unless Late Entry is ticked."
POL_OT_30 = "Overtime is counted in full 30-minute blocks."
POL_OT_LATE = "When the employee arrives late, overtime is counted in 15-minute blocks."
POL_LDH = "Duty is counted in 15-minute blocks; the shortfall from 8 hours is recorded as Less Duty Hours (LDH)."
POL_HOLIDAY_OT = "Permanent staff: all hours worked on a holiday are counted as overtime."
POL_SHORT_LEAVE = "Short leave hours are deducted from overtime."


def _hol_name(hol, day):
    """Holiday description is rich text (<div class="ql-editor"><p>Sunday</p></div>): keep only the words."""
    txt = " ".join(strip_html(hol.description or "").split()) if hol else ""
    return txt or day.strftime("%A")


def _span(a, b):
    return f"{_hm(a)}–{_hm(b)}"


def _sandwich(e, day, ctx):
    """sandwich.py: holiday block with Absent on the working day before AND after,
    and the employee did not come on any holiday of the block -> holidays Absent."""
    lst = e.holiday_list
    if not lst or (lst, day) not in ctx.holidays:
        return None, None
    before = add_days(day, -1)
    while (lst, before) in ctx.holidays:
        before = add_days(before, -1)
    after = add_days(day, 1)
    while (lst, after) in ctx.holidays:
        after = add_days(after, 1)
    b, a = ctx.around.get((e.name, before)), ctx.around.get((e.name, after))
    if b == "Absent" and a == "Absent":
        return f"Absent on holiday — employee was also absent on {_dmy(before)} and {_dmy(after)}.", POL_SANDWICH
    return (f"Holiday marked absent, but the sandwich rule does not apply "
            f"({_dmy(before)}: {b or 'no record'}, {_dmy(after)}: {a or 'no record'}). Please review."), None


def _out_before_in(in_t, out_t, start_dt, st, chk):
    """in_time_logic.py sets IN = shift start unless late entry is ticked. If the employee
    actually punched before the shift start (other shift / night duty), OUT ends up before IN."""
    n = int(chk.n or 0) if chk else 0
    if in_t and out_t and abs((in_t - out_t).total_seconds()) < 600 and not n:
        return f"Only one punch at {_hm(in_t)} — check-out missing.", POL_ONE_PUNCH
    if n and (chk.last_punch - chk.first_punch).total_seconds() < 600:
        return f"Only one punch at {_hm(chk.first_punch)} — check-out missing.", POL_ONE_PUNCH
    if start_dt and in_t == start_dt:
        return (f"Check-out {_hm(out_t)} is before the shift start {_hm(start_dt)} — the employee seems to have "
                f"worked another shift. Please check the shift ({st.name if st else '-'})."), POL_IN_TIME
    return f"Check-out {_dhm(out_t)} is before check-in {_dhm(in_t)}. Please correct the times.", None


def _reason(r, day, st, e, hol, chk, ctx):
    status = r.get("status") or ""
    in_t, out_t = r.get("in_time"), r.get("out_time")
    duty = flt(r.get("custom_duty_hours"))
    ot = flt(r.get("custom_overtime"))
    ldh = flt(r.get("custom_less_duty_hour"))
    allow_ot = bool(e.custom_allow_overtime)
    permanent = (e.employment_type or "").lower() == "permanent"
    parts, level, policies = [], "ok", []

    def say(text, policy=None):
        if text:
            parts.append(text)
        if policy and policy not in policies:
            policies.append(policy)

    def bump(new):
        nonlocal level
        order = ["ok", "info", "warn", "bad"]
        if order.index(new) > order.index(level):
            level = new

    # shift window of this day (night shifts end the next day)
    start_dt = end_dt = None
    if st and st.start and st.end:
        start_dt = datetime.combine(day, st.start)
        end_dt = datetime.combine(day, st.end)
        if end_dt <= start_dt:
            end_dt += timedelta(days=1)

    punch_problem = bool(in_t and out_t and out_t <= in_t)
    worked_min = (out_t - in_t).total_seconds() / 60 if in_t and out_t and not punch_problem else None
    span = _span(in_t, out_t) if in_t and out_t else ""

    # in_time_logic.py: IN = shift start unless "late entry" is ticked (then the first punch)
    saved_late = flt(r.get("custom_late_minutes"))          # what overtime_calculation uses for the slab
    late_min = 0
    if (saved_late or r.get("late_entry")) and start_dt and in_t and in_t > start_dt and not punch_problem:
        late_min = (in_t - start_dt).total_seconds() / 60    # actual late = IN - shift start
    elif saved_late:
        late_min = saved_late
    early_min = (end_dt - out_t).total_seconds() / 60 if end_dt and out_t and not punch_problem and out_t < end_dt else 0

    if r.get("attendance_request"):
        bump("info")
        say(f"Approved through Attendance Request {r['attendance_request']}.")

    # ================= ABSENT =================
    if status == "Absent":
        bump("bad")
        if (e.status or "") != "Active":
            say(f"Employee is {e.status or 'not active'}.", POL_INACTIVE)
        elif hol:
            say(*_sandwich(e, day, ctx))
        elif punch_problem:
            say(*_out_before_in(in_t, out_t, start_dt, st, chk))
        elif in_t and out_t:
            min_h = 2 if allow_ot else 4
            if worked_min < 10:
                say(f"Only one punch at {_hm(in_t)} — check-out missing.", POL_ONE_PUNCH)
            elif worked_min < min_h * 60:
                say(f"Worked only {_mins(worked_min)} ({span}).",
                    POL_MIN_HRS.format(h=min_h, other="4 hours for staff without overtime" if allow_ot
                                       else "2 hours for overtime staff"))
            else:
                say(f"Marked absent although {_mins(worked_min)} were worked ({span}). Please review.")
        elif in_t:
            say(f"Only check-in at {_hm(in_t)} — check-out missing.", POL_ONE_PUNCH)
        elif out_t:
            say(f"Only check-out at {_hm(out_t)} — check-in missing.", POL_ONE_PUNCH)
        else:
            n = int(chk.n) if chk else 0
            if n == 0:
                say("No punch on the attendance device.")
            elif chk and int(chk.skipped or 0) >= n:
                say(f"{n} punch(es) found, but they are excluded from auto attendance.")
            elif n == 1:
                say(f"Only one punch at {_hm(chk.first_punch)} — check-in or check-out missing.", POL_ONE_PUNCH)
            else:
                say(f"{n} punches found ({_hm(chk.first_punch)}–{_hm(chk.last_punch)}) but not applied. Please review.")

    # ================= HOLIDAY / LEAVE =================
    elif status == "Holiday":
        bump("info")
        say(f"Holiday — {_hol_name(hol, day)}." if hol else "Holiday.")
    elif status == "On Leave":
        bump("info")
        say(f"On leave — {r.get('leave_type') or 'approved leave'}"
            + (f" ({r['leave_application']})" if r.get("leave_application") else "") + ".")
    elif status == "Rest":
        bump("info")
        say("Rest day.")

    # ================= WORKED DAYS =================
    if status in ("Present", "Work From Home", "Half Day"):
        if status == "Half Day":
            bump("warn")
            say(f"Half day ({r['leave_type']})." if r.get("leave_type") else "Half day.")

        if punch_problem:
            bump("bad")
            say(*_out_before_in(in_t, out_t, start_dt, st, chk))
        elif not in_t and not out_t:
            bump("warn")
            say("Marked present without punches.")
        elif not out_t:
            bump("bad")
            say(f"Check-out missing — only check-in at {_hm(in_t)}. Please verify.")
        elif not in_t:
            bump("bad")
            say(f"Check-in missing — only check-out at {_hm(out_t)}. Please verify.")

        grace = int(flt(st.late_entry_grace_period)) if st else 0
        if late_min >= 1 and not saved_late and grace and late_min <= grace:
            # within grace: no late minutes saved, the policy counts the day from the shift start
            say(f"Arrived {_hm(in_t)} — within the {grace}-min grace time.")
            if worked_min is not None and start_dt:
                worked_min = (out_t - start_dt).total_seconds() / 60
                span = _span(start_dt, out_t)
            late_min = 0
        if late_min >= 1:
            bump("warn")
            say(f"Late by {_mins(late_min)} — arrived {_hm(in_t)}, shift starts {_hm(start_dt)}."
                if start_dt else f"Late by {_mins(late_min)}.")
        if early_min >= 1 and status != "Half Day":
            bump("warn")
            say(f"Left {_mins(early_min)} early — checked out {_hm(out_t)}, shift ends {_hm(end_dt)}.")

        if ot < 0:
            bump("warn")
            say(f"Short leave of {abs(ot):g} h.", POL_SHORT_LEAVE)

        holiday_ot = permanent and hol and allow_ot and status == "Present"
        if holiday_ot and ot > 0:
            bump("info")
            say(f"Worked on {'weekly off' if hol.weekly_off else 'holiday'} "
                f"({_hol_name(hol, day)}) — {ot:g} h overtime.", POL_HOLIDAY_OT)
        else:
            if ldh > 0 and status != "Half Day":
                bump("warn")
                if worked_min is not None:
                    say(f"Short duty {ldh:g} h — worked {_mins(worked_min)} ({span}) instead of 8 h.", POL_LDH)
                else:
                    say(f"Short duty {ldh:g} h — duty {duty:g} h instead of 8 h.", POL_LDH)
            if ot > 0:
                bump("info")
                if worked_min is not None and worked_min > 480:
                    extra = worked_min - 480
                    expected = _ot_policy(worked_min, saved_late)
                    if abs(expected - ot * 60) > 1:
                        bump("warn")
                        say(f"Overtime {ot:g} h recorded — worked {_mins(worked_min)} ({span}), "
                            f"extra time {_mins(extra)}. Please verify.")
                    elif saved_late:
                        say(f"Overtime {ot:g} h — worked {_mins(worked_min)} ({span}), extra time {_mins(extra)}.",
                            POL_OT_LATE if expected != extra else None)
                    elif expected != extra:
                        say(f"Overtime {ot:g} h — worked {_mins(worked_min)} ({span}), extra time {_mins(extra)}.",
                            POL_OT_30)
                    else:
                        say(f"Overtime {ot:g} h — worked {_mins(worked_min)} ({span}).")
                else:
                    say(f"Overtime {ot:g} h recorded.")
            elif worked_min is not None and worked_min > 480 and status == "Present":
                extra = worked_min - 480
                if not allow_ot:
                    bump("info")
                    say(f"Full duty — stayed {_mins(extra)} extra; overtime is not allowed for this employee.")
                elif extra < (30 if not saved_late else 15):
                    say(f"Full duty — stayed {_mins(extra)} extra, less than one overtime block.",
                        POL_OT_LATE if saved_late else POL_OT_30)

        if status == "Present" and not parts and in_t and out_t:
            say(f"Full duty — {span}" + (f" ({st.name})." if st else "."))

    # who changed it by hand
    user = r.get("modified_by") or r.get("owner") or ""
    if user not in SYSTEM_USERS:
        say(f"Edited manually by {get_fullname(user)}.")

    return " ".join(parts), level, " ".join(policies)


def update_attendance(data):
    data = json.loads(data)
    if not data:
        return "No records to update"

    docnames = [row["name"] for row in data if row.get("name")]
    if not docnames:
        return "No valid records"

    # ✅ 1. Fetch ALL attendance records in ONE query
    placeholders = ", ".join(["%s"] * len(docnames))
    records = frappe.db.sql(f"""
        SELECT name, status, custom_duty_hours, custom_overtime, custom_less_duty_hour, in_time, out_time, employee
        FROM `tabAttendance`
        WHERE name IN ({placeholders})
    """, docnames, as_dict=True)

    existing = {rec["name"]: rec for rec in records}

    # ✅ 2. Fetch ALL employee overtime settings in ONE query
    employees = list(set(rec["employee"] for rec in records))
    emp_placeholders = ", ".join(["%s"] * len(employees))
    ot_records = frappe.db.sql(f"""
        SELECT name, custom_allow_overtime
        FROM `tabEmployee`
        WHERE name IN ({emp_placeholders})
    """, employees, as_dict=True)

    ot_map = {emp["name"]: emp["custom_allow_overtime"] for emp in ot_records}

    # ✅ 3. Unlink ALL checkins in ONE query
    frappe.db.sql(f"""
        UPDATE `tabEmployee Checkin`
        SET attendance = NULL
        WHERE attendance IN ({placeholders})
    """, docnames)

    # ✅ 4. Cancel ALL attendance in ONE query
    frappe.db.sql(f"""
        UPDATE `tabAttendance`
        SET docstatus = 2
        WHERE name IN ({placeholders})
    """, docnames)

    # ✅ 5. Update each row with direct SQL
    updated = 0
    logs_to_add = []

    for row in data:
        if not row.get("name"):
            continue

        docname = row["name"]
        old = existing.get(docname)
        if not old:
            continue

        employee = old["employee"]
        allow_overtime = ot_map.get(employee, 0)
        incoming_overtime = flt(row.get("custom_overtime") or 0)
        incoming_status = row.get("status")

        # Half Day: force 0.5 duty hours, zero overtime
        if incoming_status == "Half Day":
            final_duty_hours = 0.5
            final_overtime = 0
        else:
            final_duty_hours = flt(row.get("custom_duty_hours", 0))
            final_overtime = incoming_overtime if allow_overtime else flt(old["custom_overtime"] or 0)

        # ✅ LDH CALCULATE
        standard_hours = 8.0
        if 0 < final_duty_hours < standard_hours:
            final_less_duty = round(standard_hours - final_duty_hours, 2)
        else:
            final_less_duty = 0.0

        in_time_mysql  = convert_to_mysql_datetime(row.get("in_time"))
        out_time_mysql = convert_to_mysql_datetime(row.get("out_time"))

        # Direct SQL update
        frappe.db.sql("""
            UPDATE `tabAttendance`
            SET status = %s,
                custom_duty_hours = %s,
                custom_overtime = %s,
                custom_less_duty_hour = %s,
                in_time = %s,
                out_time = %s,
                docstatus = 1
            WHERE name = %s
        """, (incoming_status, final_duty_hours, final_overtime, final_less_duty, in_time_mysql, out_time_mysql, docname))

        # Build change logs
        logs = []
        if old["status"] != incoming_status:
            logs.append(f"Status changed from <b>{old['status']}</b> → <b>{incoming_status}</b>")
        if flt(old["custom_duty_hours"] or 0) != flt(final_duty_hours):
            logs.append(f"Duty Hours changed from <b>{flt(old['custom_duty_hours'] or 0)}</b> → <b>{final_duty_hours}</b>")
        if flt(old["custom_overtime"] or 0) != flt(final_overtime):
            logs.append(f"Overtime changed from <b>{flt(old['custom_overtime'] or 0)}</b> → <b>{final_overtime}</b>")
        if flt(old["custom_less_duty_hour"] or 0) != flt(final_less_duty):
            logs.append(f"Less Duty Hours changed from <b>{flt(old['custom_less_duty_hour'] or 0)}</b> → <b>{final_less_duty}</b>")
        if str(old["in_time"] or "") != str(in_time_mysql or ""):
            logs.append(f"In Time changed from <b>{old['in_time'] or '-'}</b> → <b>{in_time_mysql or '-'}</b>")
        if str(old["out_time"] or "") != str(out_time_mysql or ""):
            logs.append(f"Out Time changed from <b>{old['out_time'] or '-'}</b> → <b>{out_time_mysql or '-'}</b>")

        if logs:
            logs_to_add.append((docname, "<br>".join(logs)))

        updated += 1

    # ✅ 6. Single commit
    frappe.db.commit()

    # ✅ 7. Add comments after commit
    for docname, log_msg in logs_to_add:
        frappe.get_doc("Attendance", docname).add_comment("Info", log_msg)

    return f"{updated} Attendance record(s) corrected successfully"