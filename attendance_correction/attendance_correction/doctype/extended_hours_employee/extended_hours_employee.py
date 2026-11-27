import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import date_diff, getdate


class ExtendedHoursEmployee(Document):
	def validate(self):
		if self.from_date and self.to_date and getdate(self.from_date) > getdate(self.to_date):
			frappe.throw(_("From Date cannot be after To Date"))

		# informational only: sessions themselves have no time limit
		self.max_window_hours = (
			(date_diff(self.to_date, self.from_date) + 1) * 24 if self.from_date and self.to_date else 0
		)
