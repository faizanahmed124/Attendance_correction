"""Keeps draft Leave Encashments in step with the employee's leave balance.

Live updates (on Leave Allocation / Leave Application changes) are wired in hooks.py through
overrides.leave_encashment.sync_on_leave_change. This module adds the nightly safety net:
it recalculates every draft Leave Encashment and corrects any whose Leave Balance,
Encashment Days or Encashment Amount no longer match the Leave Allocation / Leave Ledger.
Submitted and cancelled encashments are history and are never modified (mismatches are only logged).
"""

import frappe
from frappe.utils import flt

CHECKED_FIELDS = ("leave_allocation", "leave_balance", "actual_encashable_days", "encashment_days", "encashment_amount")


def _snapshot(doc):
	return {f: (doc.get(f) or "") if f == "leave_allocation" else flt(doc.get(f), 4) for f in CHECKED_FIELDS}


def reconcile_draft_encashments():
	"""Scheduler entry point (daily, just after midnight)."""
	fixed, failed = [], []

	for name in frappe.get_all("Leave Encashment", filters={"docstatus": 0}, pluck="name"):
		savepoint = "reconcile_" + name.replace("-", "_")
		frappe.db.savepoint(savepoint)
		try:
			doc = frappe.get_doc("Leave Encashment", name)
			before = _snapshot(doc)
			doc.flags.ignore_permissions = True
			doc.run_method("validate")  # recalculates in memory only
			after = _snapshot(doc)
			if before != after:
				doc.save()
				fixed.append({"name": name, "before": before, "after": after})
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			failed.append(name)
			frappe.log_error(
				title=f"Leave Encashment reconcile failed: {name}", message=frappe.get_traceback()
			)

	frappe.db.commit()

	if fixed or failed:
		frappe.log_error(
			title=f"Leave Encashment reconcile: {len(fixed)} corrected, {len(failed)} failed",
			message=frappe.as_json({"corrected": fixed, "failed": failed}, indent=1),
		)
