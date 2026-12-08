import frappe
from frappe import _
from frappe.model.document import Document


CHECKED_BY_FIELD = "custom_checked_by"


class AttendanceCheck(Document):
	def before_insert(self):
		# always the logged-in user, whatever the request says
		self.checked_by = frappe.session.user
		self.checked_by_name = frappe.utils.get_fullname(self.checked_by)

	def validate(self):
		clash = frappe.db.exists(
			"Attendance Check",
			{"employee": self.employee, "attendance_date": self.attendance_date, "name": ("!=", self.name)},
		)
		if clash:
			frappe.throw(_("{0} is already checked for {1}").format(self.employee, self.attendance_date))

	def on_update(self):
		set_checked_by(self.employee, self.attendance_date, self.checked_by_name or self.checked_by)
		# employee/date edited on an existing check: clear the old attendance
		before = self.get_doc_before_save()
		if before and (before.employee != self.employee or str(before.attendance_date) != str(self.attendance_date)):
			set_checked_by(before.employee, before.attendance_date, "")

	def on_trash(self):
		set_checked_by(self.employee, self.attendance_date, "")


def fill_checked_by(doc, method=None):
	"""An Attendance created again for an already checked date keeps showing who checked it."""
	check = frappe.db.get_value(
		"Attendance Check",
		{"employee": doc.employee, "attendance_date": doc.attendance_date},
		["checked_by_name", "checked_by"],
		as_dict=True,
	)
	doc.set(CHECKED_BY_FIELD, (check.checked_by_name or check.checked_by) if check else None)


def set_checked_by(employee, attendance_date, value):
	"""Mirror the checker's name onto the Attendance rows (shown as a list column)."""
	if not frappe.db.has_column("Attendance", CHECKED_BY_FIELD):
		return
	frappe.db.sql(
		f"update `tabAttendance` set `{CHECKED_BY_FIELD}` = %s where employee = %s and attendance_date = %s",
		(value or None, employee, attendance_date),
	)


def backfill_checked_by():
	"""Sync existing checks onto Attendance (run after the field is created)."""
	if not frappe.db.has_column("Attendance", CHECKED_BY_FIELD):
		return
	frappe.db.sql(
		f"""
		update `tabAttendance` a
		join `tabAttendance Check` c on c.employee = a.employee and c.attendance_date = a.attendance_date
		set a.`{CHECKED_BY_FIELD}` = coalesce(nullif(c.checked_by_name, ''), c.checked_by)
		"""
	)
