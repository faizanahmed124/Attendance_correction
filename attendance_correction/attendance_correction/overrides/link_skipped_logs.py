import frappe
from frappe.utils import add_days, getdate, nowdate

LOOKBACK_DAYS = 3


def link_skipped_logs(from_date=None, to_date=None, dry_run=0):
	"""Link punches that have skip_auto_attendance set but no attendance to the Absent attendance of their day.

	A lone IN or lone OUT never gets paired, so the day stays Absent and HRMS flags the punch as
	skipped ("attendance already marked") without linking it. The punch is the reason the day was
	looked at, so it must show on the attendance.

	Only Absent attendance is touched, and only punches that are skipped and unlinked. The day of
	a punch is its shift start date (night shift OUT belongs to the day the shift began).

	  bench --site atshr.com execute attendance_correction.attendance_correction.overrides.link_skipped_logs.link_skipped_logs \
	    --kwargs "{'from_date': '2026-11-01', 'to_date': '2026-12-15', 'dry_run': 1}"
	"""
	dry_run = int(dry_run)
	to_date = getdate(to_date or nowdate())
	from_date = getdate(from_date or add_days(to_date, -LOOKBACK_DAYS))

	args = {"start": f"{add_days(from_date, -1)} 00:00:00", "end": f"{add_days(to_date, 2)} 00:00:00"}
	select = """
		select c.name log, c.employee, c.log_type, c.time, a.name attendance, a.attendance_date
		from `tabEmployee Checkin` c
		join `tabAttendance` a on a.employee = c.employee and a.docstatus = 1 and a.status = 'Absent' and {on}
		where c.skip_auto_attendance = 1 and (c.attendance is null or c.attendance = '')
			and c.time >= %(start)s and c.time < %(end)s
		order by c.employee, c.time"""
	# 1. the day the shift started
	rows = frappe.db.sql(
		select.format(on="a.attendance_date = date(coalesce(c.shift_start, c.time))"), args, as_dict=True
	)
	# 2. HRMS sometimes tags a punch with the previous day's shift (that day is already complete). A punch
	# long after that shift ended belongs to the day it happened on.
	rows += frappe.db.sql(
		select.format(
			on="a.attendance_date = date(c.time) and date(c.shift_start) < date(c.time)"
			" and c.time > date_add(c.shift_end, interval 2 hour)"
		),
		args,
		as_dict=True,
	)
	rows = [r for r in rows if from_date <= getdate(r.attendance_date) <= to_date]

	seen = set()
	for r in rows:
		if r.log in seen:
			continue  # two Absent records for one day: the first one wins
		seen.add(r.log)
		if dry_run:
			print(f"{r.attendance_date} {r.employee:<8} {r.log_type:<4} {r.time}  -> {r.attendance}")
		else:
			frappe.db.set_value("Employee Checkin", r.log, "attendance", r.attendance, update_modified=False)
	if not dry_run:
		frappe.db.commit()  # nosemgrep
	if dry_run:
		print(f"\n{len(seen)} punches {'would be linked' if dry_run else 'linked'} ({from_date} to {to_date})")
	return len(seen)


def link_recent():
	"""Scheduler (every 15 min): the last few days."""
	try:
		link_skipped_logs()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="link_skipped_logs failed")
