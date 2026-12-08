"""One-off manual fixes for a single attendance record."""
import frappe
from frappe.utils import flt, get_datetime, getdate


def set_status(employee, date, status="Present", dry_run=1):
	"""Change the status of one employee's attendance for a date, keeping its in/out time.

	If working hours are 0 (e.g. flipped to Absent by the minimum hours rule) they are worked
	out again from in/out time, and duty hours / overtime are recalculated.

	  bench --site atshr.com execute attendance_correction.attendance_correction.overrides.manual_fix.set_status \
	    --kwargs "{'employee': '6460', 'date': '2026-11-27', 'status': 'Present', 'dry_run': 1}"
	"""
	dry_run = int(dry_run)
	rows = frappe.get_all(
		"Attendance",
		filters={"employee": employee, "attendance_date": getdate(date), "docstatus": ["<", 2]},
		fields=["name", "status", "docstatus", "in_time", "out_time", "working_hours", "custom_overtime"],
	)
	if len(rows) != 1:
		print(f"{len(rows)} attendance records found for {employee} on {date}, expected 1: {rows}")
		return
	row = rows[0]
	print(
		f"{row.name}: {row.status} in={row.in_time} out={row.out_time} "
		f"wh={row.working_hours} ot={row.custom_overtime}"
	)

	values = {"status": status}
	if not flt(row.working_hours) and row.in_time and row.out_time:
		hours = (get_datetime(row.out_time) - get_datetime(row.in_time)).total_seconds() / 3600
		values["working_hours"] = max(round(hours, 2), 0)
	print(f"-> {values}")
	if dry_run:
		print("Dry run, nothing changed.")
		return

	frappe.db.set_value("Attendance", row.name, values)
	try:
		from attendance_custom_logic.attendance_custom_logic.overtime_calculation import calculate_overtime

		calculate_overtime(frappe.get_doc("Attendance", row.name))
	except Exception:
		frappe.log_error(title="manual_fix.set_status: overtime recalculation failed")
		print("Overtime recalculation failed (see Error Log); status changed.")
	frappe.db.commit()  # nosemgrep
	after = frappe.db.get_value(
		"Attendance", row.name, ["status", "working_hours", "custom_duty_hours", "custom_overtime"], as_dict=True
	)
	print(f"Done: {after}")
