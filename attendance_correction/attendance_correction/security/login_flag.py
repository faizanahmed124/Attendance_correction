import frappe

# A user holding ONLY these roles is a mobile-app user. Anyone with any other role can use the
# desk (system), so a successful login of that user is flagged "System Login".
MOBILE_ONLY_ROLES = {"Employee", "Attendance User", "Checkin Users"}

FIELD = "custom_login_type"
MOBILE = "Mobile App"
SYSTEM = "System Login"


def classify(user):
	"""Mobile App / System Login for a user, from the roles assigned on the User."""
	if not user or user == "Administrator":
		return SYSTEM
	roles = set(frappe.get_all("Has Role", filters={"parenttype": "User", "parent": user}, pluck="role"))
	return MOBILE if roles and roles <= MOBILE_ONLY_ROLES else SYSTEM


def ensure_field():
	"""Custom Field on Activity Log (runs after every migrate)."""
	if frappe.db.exists("Custom Field", {"dt": "Activity Log", "fieldname": FIELD}):
		return
	frappe.get_doc(
		{
			"doctype": "Custom Field",
			"dt": "Activity Log",
			"fieldname": FIELD,
			"label": "Login Type",
			"fieldtype": "Select",
			"options": f"\n{MOBILE}\n{SYSTEM}",
			"read_only": 1,
			"in_list_view": 1,
			"in_standard_filter": 1,
			"insert_after": "status",
		}
	).insert(ignore_permissions=True)


def flag_login(doc, method=None):
	"""Activity Log before_insert: stamp successful logins."""
	if doc.operation == "Login" and doc.status == "Success" and doc.meta.has_field(FIELD):
		doc.set(FIELD, classify(doc.user))


def backfill(days=30):
	"""Stamp the successful logins of the last `days` days that have no Login Type yet.

	  bench --site atshr.com execute attendance_correction.attendance_correction.security.login_flag.backfill --kwargs "{'days': 30}"
	"""
	ensure_field()
	frappe.db.commit()  # nosemgrep
	frappe.clear_cache(doctype="Activity Log")
	rows = frappe.db.sql(
		"""select name, user from `tabActivity Log`
		where operation = 'Login' and status = 'Success'
			and creation >= date_sub(now(), interval %s day)
			and (custom_login_type is null or custom_login_type = '')""",
		int(days),
		as_dict=True,
	)
	cache = {}
	for r in rows:
		kind = cache.setdefault(r.user, classify(r.user))
		frappe.db.set_value("Activity Log", r.name, FIELD, kind, update_modified=False)
	frappe.db.commit()  # nosemgrep
	print(f"{len(rows)} logins stamped, {len(cache)} users")
	return len(rows)
