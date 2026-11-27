frappe.query_reports["Late Entry Report"] = {
	filters: [
		{ fieldname: "date", label: "Date", fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1 },
		{ fieldname: "department", label: "Department", fieldtype: "Link", options: "Department" },
		{ fieldname: "branch", label: "Branch", fieldtype: "Link", options: "Branch",
			get_query: () => ({ filters: { name: ["in", ["Managerial Staff", "Marketing",
				"Permanent Staff With Overtime", "Permanent Staff Without Overtime"]] } }) },
		{ fieldname: "employee", label: "Employee", fieldtype: "Link", options: "Employee" },
		{ fieldname: "grace", label: "Extra grace (minutes)", fieldtype: "Int", default: 0 },
	],
	onload(report) {
		report.page.add_inner_button(__("Print"), () => late_entry_print(report)).addClass("btn-primary");
	},
};

function late_entry_print(report) {
	const rows = (report.data || []).filter((r) => r && r.employee);
	if (!rows.length) {
		frappe.msgprint(__("Print ke liye koi record nahi hai."));
		return;
	}
	const f = report.get_filter_values() || {};
	const e = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	const logo = frappe.urllib.get_base_url() + "/files/atslogo.png";

	let filt = "Date: <b>" + e(frappe.datetime.str_to_user(f.date)) + "</b>";
	if (f.department) filt += " &nbsp;|&nbsp; Department: <b>" + e(f.department) + "</b>";
	if (f.branch) filt += " &nbsp;|&nbsp; Branch: <b>" + e(f.branch) + "</b>";
	if (f.employee) filt += " &nbsp;|&nbsp; Employee: <b>" + e(f.employee) + "</b>";

	const body = rows.map((r, i) => `
		<tr>
			<td class="c">${i + 1}</td>
			<td>${e(r.employee)}</td>
			<td>${e(r.employee_name)}</td>
			<td>${e(r.department)}</td>
			<td>${e(r.designation)}</td>
			<td>${e(r.shift)}</td>
			<td class="c late">${e(r.first_in)}</td>
		</tr>`).join("");

	const html = `<!doctype html><html><head><meta charset="utf-8"><title>Late Entry Report</title>
	<style>
		@page { size: A4 portrait; margin: 12mm; }
		* { box-sizing: border-box; }
		body { font-family: Arial, Helvetica, sans-serif; color: #111; font-size: 11px; margin: 0; }
		.head { display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #16233A; padding-bottom: 6px; margin-bottom: 8px; }
		.head img { height: 46px; }
		.title { text-align: right; }
		.title h2 { margin: 0; font-size: 18px; letter-spacing: 1px; color: #16233A; }
		.title div { font-size: 12px; margin-top: 3px; }
		table { width: 100%; border-collapse: collapse; }
		thead { display: table-header-group; }
		tr { page-break-inside: avoid; }
		th { background: #16233A; color: #fff; text-align: left; padding: 5px 6px; font-size: 11px;
			-webkit-print-color-adjust: exact; print-color-adjust: exact; }
		td { padding: 4px 6px; border-bottom: 1px solid #ddd; }
		.c { text-align: center; }
		.late { font-weight: bold; color: #c0332b; }
		.foot { display: flex; justify-content: space-between; margin-top: 10px; }
		.sign { margin-top: 45px; display: flex; justify-content: space-between; }
		.sign div { width: 30%; border-top: 1px solid #111; text-align: center; padding-top: 3px; }
	</style></head><body>
		<div class="head">
			<img src="${logo}" onerror="this.style.display='none'">
			<div class="title"><h2>LATE ENTRY REPORT</h2><div>${filt}</div></div>
		</div>
		<table>
			<thead><tr>
				<th class="c" style="width:5%">#</th>
				<th style="width:12%">Employee</th>
				<th style="width:24%">Employee Name</th>
				<th style="width:20%">Department</th>
				<th style="width:17%">Designation</th>
				<th style="width:12%">Shift</th>
				<th class="c" style="width:10%">Check-in</th>
			</tr></thead>
			<tbody>${body}</tbody>
		</table>
		<div class="foot">
			<span>Total late employees: <b>${rows.length}</b></span>
			<span>Printed on ${e(frappe.datetime.str_to_user(frappe.datetime.now_datetime()))}</span>
		</div>
		<div class="sign"><div>Prepared By</div><div>HR Manager</div><div>Approved By</div></div>
	</body></html>`;

	const old = document.getElementById("late-entry-print-frame");
	if (old) old.remove();
	const frame = document.createElement("iframe");
	frame.id = "late-entry-print-frame";
	frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;";
	document.body.appendChild(frame);
	const doc = frame.contentWindow.document;
	doc.open();
	doc.write(html);
	doc.close();

	let done = false;
	const go = () => {
		if (done) return;
		done = true;
		frame.contentWindow.focus();
		frame.contentWindow.print();
	};
	const img = doc.querySelector("img");
	if (img && !img.complete) {
		img.onload = go;
		img.onerror = go;
		setTimeout(go, 2000);
	} else {
		setTimeout(go, 300);
	}
}