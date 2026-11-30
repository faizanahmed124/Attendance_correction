"""Ek shift ki attendance ko Employee Checkins ke hisaab se check/theek karna (one-off).

Server down hone jaisi surat mein jab bohat se employees ki attendance galat Absent ya missing ho.
Dry run pehle: kuch nahi badalta, sirf list dikhata hai.
"""
import frappe
from frappe.utils import add_days, getdate

CHECKIN_FIELDS = [
    "name", "employee", "log_type", "time", "shift", "shift_start", "shift_end",
    "shift_actual_start", "shift_actual_end", "device_id", "attendance", "skip_auto_attendance",
]


def _logs_for(employee, day):
    """Is employee ke wo checkins jo is date ki shift ke hain (shift_start ki date se)."""
    nxt = add_days(day, 1)
    logs = frappe.get_all(
        "Employee Checkin",
        filters={
            "employee": employee,
            "shift_start": [">=", f"{day} 00:00:00"],
            "time": ["<", f"{add_days(day, 2)} 00:00:00"],
        },
        fields=CHECKIN_FIELDS,
        order_by="time asc",
    )
    logs = [l for l in logs if l.shift_start and getdate(l.shift_start) == getdate(day)]
    if logs:
        return logs
    # shift_start khali ho to us din ke punches
    return frappe.get_all(
        "Employee Checkin",
        filters={"employee": employee, "time": ["between", [f"{day} 00:00:00", f"{nxt} 00:00:00"]]},
        fields=CHECKIN_FIELDS,
        order_by="time asc",
    )


def _evaluate(shift_name, logs):
    st = frappe.get_cached_doc("Shift Type", shift_name)
    status, working_hours, late_entry, early_exit, in_time, out_time = st.get_attendance(logs)
    return {
        "status": status, "working_hours": working_hours, "late_entry": late_entry,
        "early_exit": early_exit, "in_time": in_time, "out_time": out_time,
    }


def run_shift(date="2026-11-21", shift="Shift-B", dry_run=1):
    """Ek shift ke un employees ki attendance check/theek karta hai jin ka us date ka checkin hai.

    Checkins se shuru hota hai (sirf Absent se nahi), is liye jis ki attendance bani hi nahi
    wo bhi pakda jata hai:
      * attendance Present/Half Day/WFH aur hours > 0  -> theek, skip
      * leave / attendance request / On Leave          -> skip
      * Extended Hours Employee                         -> skip (unka alag module hai:
        attendance_correction ... attendance_duplication.correct_range use karein)
      * check-out nahi (1 punch)                        -> skip
      * HRMS ke hisaab se bhi Absent / kam hours        -> skip
      * baqi (Absent ya attendance missing, hours theek) -> purani hata kar nayi banayi jati hai

    Dry run:
      bench --site atshr.com execute attendance_correction.attendance_correction.overrides.shift_fix.run_shift --kwargs "{'date': '2026-11-21', 'shift': 'Shift-B', 'dry_run': 1}"
    Asal fix: dry_run 0.
    """
    from hrms.hr.doctype.employee_checkin.employee_checkin import mark_attendance_and_link_log

    day = getdate(date)
    dry_run = int(dry_run)
    employees = frappe.db.sql_list(
        """
        SELECT DISTINCT employee FROM `tabEmployee Checkin`
        WHERE shift = %(shift)s
          AND (DATE(shift_start) = %(day)s
               OR (shift_start IS NULL AND time BETWEEN %(from)s AND %(to)s))
        ORDER BY employee
        """,
        {"shift": shift, "day": day, "from": f"{day} 12:00:00", "to": f"{add_days(day, 1)} 08:00:00"},
    )
    extended = set(frappe.get_all("Extended Hours Employee", pluck="employee"))
    print(f"\n{'DRY RUN' if dry_run else 'FIX'} {shift} {day}: {len(employees)} employees with check-ins\n")

    counts = {}

    def note(emp, text, key):
        counts[key] = counts.get(key, 0) + 1
        name = (frappe.db.get_value("Employee", emp, "employee_name") or "")[:27]
        print(f"{emp:<8} {name:<28} {text}")

    for emp in employees:
        try:
            if emp in extended:
                note(emp, "Extended Hours Employee, alag module (correct_range)", "extended")
                continue

            existing = frappe.get_all(
                "Attendance",
                filters={"employee": emp, "attendance_date": day, "docstatus": ["<", 2]},
                fields=["name", "status", "working_hours", "leave_application", "attendance_request"],
            )
            if any(a.status in ("Present", "Half Day", "Work From Home") and (a.working_hours or 0) > 0 for a in existing):
                counts["theek"] = counts.get("theek", 0) + 1
                continue
            if any(a.leave_application or a.attendance_request or a.status == "On Leave" for a in existing):
                note(emp, "leave/request, chhor diya", "leave")
                continue

            logs = [l for l in _logs_for(emp, day) if not l.skip_auto_attendance]
            if len(logs) < 2:
                note(emp, f"{len(logs)} punch, check-out nahi, chhor diya", "no_out")
                continue
            if not all(l.shift_actual_start for l in logs):
                note(emp, "checkins par shift timing nahi, chhor diya", "no_shift")
                continue
            for l in logs:
                l.shift = shift
            new = _evaluate(shift, logs)
            min_hours = 2 if frappe.db.get_value("Employee", emp, "custom_allow_overtime") else 4
            old = ", ".join(f"{a.status} {a.working_hours or 0}" for a in existing) or "attendance nahi"
            if new["status"] == "Absent" or (new["working_hours"] or 0) < min_hours:
                note(emp, f"{old} -> HRMS ke hisaab se bhi Absent/kam hours ({(new['working_hours'] or 0):.2f}h), chhor diya", "legit_absent")
                continue

            msg = f"{old} -> {new['status']} {(new['working_hours'] or 0):.2f}h"
            if dry_run:
                note(emp, f"{msg}  BADLEGA", "would_fix")
                continue

            for a in existing:
                doc = frappe.get_doc("Attendance", a.name)
                if doc.docstatus == 1:
                    doc.flags.ignore_permissions = True
                    doc.cancel()
                frappe.db.sql("UPDATE `tabEmployee Checkin` SET attendance = NULL WHERE attendance = %s", a.name)
                frappe.delete_doc("Attendance", a.name, ignore_permissions=True, force=True)
            mark_attendance_and_link_log(
                logs, new["status"], day, new["working_hours"], new["late_entry"],
                new["early_exit"], new["in_time"], new["out_time"], shift,
            )
            frappe.db.commit()
            note(emp, f"{msg}  THEEK HO GAYA", "fixed")
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            note(emp, f"ERROR: {e}", "error")

    print("\nKhulasa:", ", ".join(f"{k}={v}" for k, v in counts.items()))
    if dry_run:
        print("Ye sirf dry run tha, kuch nahi badla.")
    return counts
