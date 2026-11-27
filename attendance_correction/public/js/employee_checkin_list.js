// Log Type colours in the Employee Checkin list / report view, matching the mobile app:
// device IN green / OUT blue, mobile IN cyan / OUT orange (amber).
// Mobile check-ins are those whose Location / Device ID holds coordinates or an address instead of an IP.
const IP_RE = /^\d{1,3}(\.\d{1,3}){3}(:\d+)?$/;
const DEVICE_COLORS = { IN: "green", OUT: "blue" };
const MOBILE_COLORS = { IN: "cyan", OUT: "orange" };

const is_mobile = (device_id) => {
	const v = (device_id || "").trim();
	return v !== "" && !IP_RE.test(v);
};

const original = frappe.form.formatters.Select;
frappe.form.formatters.Select = function (value, df, options, doc) {
	if (df && df.parent === "Employee Checkin" && df.fieldname === "log_type" && doc) {
		const mobile = is_mobile(doc.device_id);
		const color = (mobile ? MOBILE_COLORS : DEVICE_COLORS)[value];
		if (color) {
			return `<span class="indicator-pill ${color} ellipsis"><span>${__(value)}${mobile ? " · Mobile" : ""}</span></span>`;
		}
	}
	return original.apply(this, arguments);
};

const settings = (frappe.listview_settings["Employee Checkin"] = frappe.listview_settings["Employee Checkin"] || {});
const base_onload = settings.onload;
settings.add_fields = [...new Set([...(settings.add_fields || []), "offshift", "device_id"])];
settings.onload = function (listview) {
	if (base_onload) base_onload.call(this, listview); // keep HRMS's "Fetch Shifts" action
	// Report view only passes visible columns to the formatter, so make sure device_id is one.
	if (listview.view_name !== "Report") return;
	setTimeout(() => {
		const has = (listview.columns || []).some((c) => c.docfield && c.docfield.fieldname === "device_id");
		if (!has) listview.add_column_to_datatable("device_id", "Employee Checkin");
	}, 500);
};
