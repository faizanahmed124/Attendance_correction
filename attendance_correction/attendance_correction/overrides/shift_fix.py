"""Ek shift ki attendance ko Employee Checkins ke hisaab se check/theek karna (one-off).

Server down hone jaisi surat mein jab bohat se employees ki attendance galat Absent ya missing ho.
Dry run pehle: kuch nahi badalta, sirf list dikhata hai.
"""
import frappe
from frappe.utils import add_days, getdate

from attendance_correction.attendance_correction.overrides.attendance_duplication import is_active_for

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


def _employees_for(day, shift=None):
	"""Employees with a check-in belonging to the shift date `day` (any shift if `shift` is None)."""
	cond = "AND shift = %(shift)s" if shift else "AND shift IS NOT NULL AND shift != ''"
	return frappe.db.sql_list(
		f"""
		SELECT DISTINCT employee FROM `tabEmployee Checkin`
		WHERE (DATE(shift_start) = %(day)s
		       OR (shift_start IS NULL AND time BETWEEN %(from)s AND %(to)s))
		  {cond}
		ORDER BY employee
		""",
		{"shift": shift, "day": day, "from": f"{day} 12:00:00", "to": f"{add_days(day, 1)} 08:00:00"},
	)


def _fix_day(day, shift, dry_run, counts, extended, quiet=False, strict=False, include_missing=False):
	from hrms.hr.doctype.employee_checkin.employee_checkin import mark_attendance_and_link_log

	def note(emp, text, key):
		counts[key] = counts.get(key, 0) + 1
		if not quiet or key in ("fixed", "error"):
			name = (frappe.db.get_value("Employee", emp, "employee_name") or "")[:27]
			print(f"{day} {emp:<8} {name:<28} {text}")

	for emp in _employees_for(day, shift):
		try:
			if emp in extended and is_active_for(emp, day):
				note(emp, "Extended Hours Employee, alag module (correct_range)", "extended")
				continue

			existing = frappe.get_all(
				"Attendance",
				filters={"employee": emp, "attendance_date": day, "docstatus": ["<", 2]},
				fields=["name", "status", "working_hours", "leave_application", "attendance_request"],
			)
			if strict and ((not existing and not include_missing) or any(a.status != "Absent" for a in existing)):
				counts["not_absent"] = counts.get("not_absent", 0) + 1
				continue
			if any(a.status in ("Present", "Half Day", "Work From Home") and (a.working_hours or 0) > 0 for a in existing):
				counts["theek"] = counts.get("theek", 0) + 1
				continue
			if any(a.leave_application or a.attendance_request or a.status == "On Leave" for a in existing):
				note(emp, "leave/request, chhor diya", "leave")
				continue

			# logs flagged skip_auto_attendance are included on purpose: HRMS flagged them
			# ("attendance already marked") because a wrong Absent got there first
			logs = _logs_for(emp, day)
			if strict and not any(l.skip_auto_attendance for l in logs):
				counts["no_skip_flag"] = counts.get("no_skip_flag", 0) + 1
				continue
			emp_shift = shift or next((l.shift for l in logs if l.shift), None)
			if len(logs) < 2:
				note(emp, f"{len(logs)} punch, check-out nahi, chhor diya", "no_out")
				continue
			if not emp_shift or not all(l.shift_actual_start for l in logs):
				note(emp, "checkins par shift timing nahi, chhor diya", "no_shift")
				continue
			for l in logs:
				l.shift = emp_shift
			new = _evaluate(emp_shift, logs)
			min_hours = 2 if frappe.db.get_value("Employee", emp, "custom_allow_overtime") else 4
			old = ", ".join(f"{a.status} {a.working_hours or 0}" for a in existing) or "attendance nahi"
			if new["status"] == "Absent" or (new["working_hours"] or 0) < min_hours:
				note(emp, f"{old} -> HRMS ke hisaab se bhi Absent/kam hours ({(new['working_hours'] or 0):.2f}h), chhor diya", "legit_absent")
				continue

			msg = f"{emp_shift}: {old} -> {new['status']} {(new['working_hours'] or 0):.2f}h"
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
				new["early_exit"], new["in_time"], new["out_time"], emp_shift,
			)
			frappe.db.commit()  # nosemgrep
			note(emp, f"{msg}  THEEK HO GAYA", "fixed")
		except Exception as e:  # noqa: BLE001
			frappe.db.rollback()
			note(emp, f"ERROR: {e}", "error")


def run_range(from_date, to_date, shift=None, dry_run=1):
	"""Wrongly Absent / missing attendance theek karna, check-ins ke hisaab se, date range ke liye.

	Wajah: raat ki shift ka OUT HRMS ke auto attendance se pehle aaya, "absent if no check-in"
	job ne pehle Absent bana di, aur HRMS ne checkins "already marked" keh kar skip kar diye.

	  bench --site atshr.com execute attendance_correction.attendance_correction.overrides.shift_fix.run_range \
	    --kwargs "{'from_date': '2026-11-21', 'to_date': '2026-11-28', 'dry_run': 1}"
	  (shift='Shift-B' dein to sirf us shift ke; dry_run 0 asal fix)

	Theek attendance, leave, Extended Hours employees, bina OUT wale aur jin ke hours HRMS ke
	hisaab se bhi kam/Absent hain, ko nahi chhera jata.
	"""
	dry_run = int(dry_run)
	extended = set(frappe.get_all("Extended Hours Employee", pluck="employee"))
	counts = {}
	day, end = getdate(from_date), getdate(to_date)
	print(f"\n{'DRY RUN' if dry_run else 'FIX'} {shift or 'all shifts'} {day} to {end}\n")
	while day <= end:
		_fix_day(day, shift, dry_run, counts, extended)
		day = add_days(day, 1)
	print("\nKhulasa:", ", ".join(f"{k}={v}" for k, v in counts.items()))
	if dry_run:
		print("Ye sirf dry run tha, kuch nahi badla.")
	return counts


def fix_skipped_absent(from_date, to_date, dry_run=1, include_missing=0):
	"""Sirf wo attendance jo Absent hain AND jin ke checkins par skip_auto_attendance laga hai.

	Present / Half Day / On Leave / koi bhi aur status (manual edit wali) ko nahi chheda jata.
	include_missing=1 par jin ki attendance bani hi nahi (skip flag + IN/OUT hain) wo bhi ban jati hain.
	Check-in aur check-out dono hon aur HRMS ke hisaab se Present/Half Day bane to Absent hata kar
	dobara mark hoti hai (checkins link ho jate hain).

	  bench --site atshr.com execute attendance_correction.attendance_correction.overrides.shift_fix.fix_skipped_absent \
	    --kwargs "{'from_date': '2026-11-21', 'to_date': '2026-11-30', 'dry_run': 1}"
	"""
	dry_run = int(dry_run)
	extended = set(frappe.get_all("Extended Hours Employee", pluck="employee"))
	counts = {}
	day, end = getdate(from_date), getdate(to_date)
	print(f"\n{'DRY RUN' if dry_run else 'FIX'} skipped-Absent {day} to {end}\n")
	while day <= end:
		_fix_day(day, None, dry_run, counts, extended, strict=True, include_missing=bool(int(include_missing)))
		day = add_days(day, 1)
	print("\nKhulasa:", ", ".join(f"{k}={v}" for k, v in counts.items()))
	if dry_run:
		print("Ye sirf dry run tha, kuch nahi badla.")
	return counts


def run_shift(date="2026-11-21", shift="Shift-B", dry_run=1):
	"""Ek date, ek shift. run_range ka chhota roop."""
	return run_range(date, date, shift=shift, dry_run=dry_run)


def heal_recent(days=2):
	"""Scheduler (daily): pichhle `days` dinon ki wrongly Absent attendance khud theek karta hai."""
	extended = set(frappe.get_all("Extended Hours Employee", pluck="employee"))
	counts = {}
	for back in range(1, int(days) + 1):
		_fix_day(add_days(getdate(), -back), None, 0, counts, extended, quiet=True)
	if counts.get("fixed") or counts.get("error"):
		frappe.logger().info(f"[shift_fix.heal_recent] {counts}")
