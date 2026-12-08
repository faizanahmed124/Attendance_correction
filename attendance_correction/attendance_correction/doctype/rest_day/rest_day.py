import frappe
from frappe import _
from frappe.model.document import Document

REST = "Rest"


class RestDay(Document):
	def validate(self):
		clash = frappe.db.exists(
			"Rest Day",
			{
				"employee": self.employee,
				"rest_date": self.rest_date,
				"docstatus": 1,
				"name": ("!=", self.name),
			},
		)
		if clash:
			frappe.throw(_("{0} already has a Rest Day on {1}: {2}").format(self.employee, self.rest_date, clash))

	def on_submit(self):
		"""Whatever the attendance for that date is (Absent, Present, ...), it becomes Rest."""
		rows = frappe.get_all(
			"Attendance",
			filters={"employee": self.employee, "attendance_date": self.rest_date, "docstatus": ("<", 2)},
			fields=["name", "status", "docstatus"],
			order_by="docstatus desc, creation asc",
		)
		if not rows:
			doc = frappe.new_doc("Attendance")
			doc.employee = self.employee
			doc.attendance_date = self.rest_date
			doc.status = REST
			doc.flags.ignore_permissions = True
			doc.insert()
			doc.submit()
			self.db_set({"attendance": doc.name, "previous_status": ""})
			return

		keep, extra = rows[0], rows[1:]
		for row in extra:  # never leave two attendances for one date
			if row.docstatus == 1:
				frappe.get_doc("Attendance", row.name).cancel()
			frappe.delete_doc("Attendance", row.name, force=True, ignore_permissions=True)
		frappe.db.set_value("Attendance", keep.name, "status", REST)  # direct: bypasses status rules
		self.db_set({"attendance": keep.name, "previous_status": keep.status})

	def on_cancel(self):
		if not self.attendance or not frappe.db.exists("Attendance", self.attendance):
			return
		if frappe.db.get_value("Attendance", self.attendance, "status") != REST:
			return
		if self.previous_status:
			frappe.db.set_value("Attendance", self.attendance, "status", self.previous_status)
		else:
			doc = frappe.get_doc("Attendance", self.attendance)
			if doc.docstatus == 1:
				doc.cancel()
			frappe.delete_doc("Attendance", doc.name, force=True, ignore_permissions=True)
