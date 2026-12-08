import frappe
import json
from decimal import Decimal
from frappe.model.document import Document
from frappe.utils import flt, formatdate, format_datetime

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
            "in_time", "out_time", "docstatus"
        ],
    )

    # ✅ Sort: date ascending, phir employee ID numeric ascending (1001, 1002, ...)
    def sort_key(row):
        emp = str(row.get("employee") or "")
        emp_num = int(emp) if emp.isdigit() else float("inf")
        return (row.get("attendance_date"), emp_num, emp)

    attendance_records.sort(key=sort_key)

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
# Update Attendance Records (Optimized)
# -----------------------------
@frappe.whitelist()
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
        SELECT name, status, custom_duty_hours, custom_overtime, custom_less_duty_hour, employee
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

        # ✅ LDH CALCULATE (exact decimal subtraction, nothing rounded)
        standard_hours = 8.0
        if 0 < final_duty_hours < standard_hours:
            final_less_duty = float(Decimal("8") - Decimal(str(final_duty_hours)))
        else:
            final_less_duty = 0.0

        # Direct SQL update. in_time / out_time are read-only in this tool and are never
        # written, so the stored values stay exactly as they are (down to the second).
        frappe.db.sql("""
            UPDATE `tabAttendance`
            SET status = %s,
                custom_duty_hours = %s,
                custom_overtime = %s,
                custom_less_duty_hour = %s,
                docstatus = 1
            WHERE name = %s
        """, (incoming_status, final_duty_hours, final_overtime, final_less_duty, docname))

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

        if logs:
            logs_to_add.append((docname, "<br>".join(logs)))

        updated += 1

    # ✅ 6. Single commit
    frappe.db.commit()

    # ✅ 7. Add comments after commit
    for docname, log_msg in logs_to_add:
        frappe.get_doc("Attendance", docname).add_comment("Info", log_msg)

    return f"{updated} Attendance record(s) corrected successfully"