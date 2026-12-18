// Successful logins are coloured by who logged in:
//   blue   = Mobile App  (user has only Employee / Attendance User / Checkin Users)
//   orange = System Login (user has any other role)
const core_indicator = (frappe.listview_settings["Activity Log"] || {}).get_indicator;

frappe.listview_settings["Activity Log"] = Object.assign(frappe.listview_settings["Activity Log"] || {}, {
	add_fields: ["custom_login_type"],
	get_indicator(doc) {
		if (doc.operation == "Login" && doc.status == "Success") {
			if (doc.custom_login_type == "Mobile App") return [__("Mobile App"), "blue", "custom_login_type,=,Mobile App"];
			if (doc.custom_login_type == "System Login") return [__("System Login"), "orange", "custom_login_type,=,System Login"];
		}
		return core_indicator && core_indicator(doc);
	},
});
