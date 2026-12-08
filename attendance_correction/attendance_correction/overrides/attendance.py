import frappe
from frappe.utils import cint
from hrms.hr.doctype.attendance.attendance import Attendance

# Temporary switch in site_config.json. Remove it (or set 0) to restore the standard HRMS rule.
FLAG = "allow_duplicate_attendance_draft"


class CustomAttendance(Attendance):
	def _duplicate_draft_allowed(self):
		return self.docstatus == 0 and cint(frappe.conf.get(FLAG))

	def validate_duplicate_record(self):
		if not self._duplicate_draft_allowed():
			super().validate_duplicate_record()

	def validate_overlapping_shift_attendance(self):
		if not self._duplicate_draft_allowed():
			super().validate_overlapping_shift_attendance()
