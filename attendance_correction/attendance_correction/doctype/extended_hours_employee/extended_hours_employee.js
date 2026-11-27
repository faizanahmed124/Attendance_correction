frappe.ui.form.on("Extended Hours Employee", {
	from_date: set_total_hours,
	to_date: set_total_hours,
});

function set_total_hours(frm) {
	const days =
		frm.doc.from_date && frm.doc.to_date
			? frappe.datetime.get_day_diff(frm.doc.to_date, frm.doc.from_date) + 1
			: 0;
	frm.set_value("max_window_hours", days > 0 ? days * 24 : 0);
}
