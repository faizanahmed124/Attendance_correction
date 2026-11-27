frappe.query_reports["Monthly Late Entry Report"] = {
	filters: [
		{ fieldname: "month", label: "Month", fieldtype: "Select", reqd: 1,
			options: "January\nFebruary\nMarch\nApril\nMay\nJune\nJuly\nAugust\nSeptember\nOctober\nNovember\nDecember",
			default: moment().format("MMMM") },
		{ fieldname: "year", label: "Year", fieldtype: "Int", reqd: 1, default: moment().year() },
		{ fieldname: "min_count", label: "Minimum late days", fieldtype: "Int", default: 3 },
		{ fieldname: "department", label: "Department", fieldtype: "Link", options: "Department" },
		{ fieldname: "branch", label: "Branch", fieldtype: "Link", options: "Branch",
			get_query: () => ({ filters: { name: ["in", ["Managerial Staff", "Marketing",
				"Permanent Staff With Overtime", "Permanent Staff Without Overtime"]] } }) },
		{ fieldname: "grace", label: "Extra grace (minutes)", fieldtype: "Int", default: 0 },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "late_count" && data && data.late_count) {
			value = `<span style="color:#c0332b;font-weight:bold">${value}</span>`;
		}
		return value;
	},
	onload(report) {
		report.page.add_inner_button(__("Print"), () => monthly_late_print(report)).addClass("btn-primary");
	},
};

function monthly_late_print(report) {
	const rows = (report.data || []).filter((r) => r && r.employee);
	if (!rows.length) {
		frappe.msgprint(__("Print ke liye koi record nahi hai."));
		return;
	}
	const f = report.get_filter_values() || {};
	const e = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	const base = frappe.urllib.get_base_url();

	let filt = "Month: <b>" + e(f.month) + " " + e(f.year) + "</b> &nbsp;|&nbsp; Late " + e(f.min_count || 3) + " or more times";
	if (f.department) filt += " &nbsp;|&nbsp; Department: <b>" + e(f.department) + "</b>";
	if (f.branch) filt += " &nbsp;|&nbsp; Branch: <b>" + e(f.branch) + "</b>";

	const total_late = rows.reduce((a, r) => a + cint(r.late_count), 0);

	const body = rows.map((r, i) => `
		<tr>
			<td class="c">${i + 1}</td>
			<td>${e(r.employee)}</td>
			<td>${e(r.employee_name)}</td>
			<td>${e(r.department)}</td>
			<td>${e(r.designation)}</td>
			<td class="c late">${e(r.late_count)}</td>
			<td>${e(r.late_dates)}</td>
			<td class="c">${e(r.total_late)}</td>
		</tr>`).join("");

	const html = `<!doctype html><html><head><meta charset="utf-8"><title>Monthly Late Entry Report</title>
	<style>
		@page { size: A4 portrait; margin: 12mm; }
		* { box-sizing: border-box; }
		body { font-family: Arial, Helvetica, sans-serif; color: #111; font-size: 11px; margin: 0;
			-webkit-print-color-adjust: exact; print-color-adjust: exact; }
		.head { display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #16233A; padding-bottom: 6px; margin-bottom: 8px; }
		.head img { height: 46px; }
		.title { text-align: right; }
		.title h2 { margin: 0; font-size: 17px; letter-spacing: 1px; color: #16233A; }
		.title div { font-size: 11.5px; margin-top: 3px; }
		table { width: 100%; border-collapse: collapse; }
		thead { display: table-header-group; }
		tr { page-break-inside: avoid; }
		th { background: #16233A; color: #fff; text-align: left; padding: 5px 6px; font-size: 11px; }
		td { padding: 5px 6px; border-bottom: 1px solid #ddd; vertical-align: top; }
		tbody tr:nth-child(even) td { background: #f5f7fa; }
		.c { text-align: center; }
		th.c { text-align: center; }
		.late { font-weight: bold; color: #c0332b; }
		.foot { display: flex; justify-content: space-between; margin-top: 10px; }
		.sign { margin-top: 45px; display: flex; justify-content: space-between; }
		.sign div { width: 30%; border-top: 1px solid #111; text-align: center; padding-top: 3px; }
	</style></head><body>
		<div class="head">
			<img src="${base}/files/atslogo.png" onerror="if(!this.dataset.t){this.dataset.t=1;this.src='${base}/files/ats.jpeg';}else{this.style.display='none';}">
			<div class="title"><h2>MONTHLY LATE ENTRY REPORT</h2><div>${filt}</div></div>
		</div>
		<table>
			<thead><tr>
				<th class="c" style="width:4%">#</th>
				<th style="width:9%">Employee</th>
				<th style="width:19%">Employee Name</th>
				<th style="width:16%">Department</th>
				<th style="width:15%">Designation</th>
				<th class="c" style="width:7%">Late Days</th>
				<th style="width:21%">Late Dates</th>
				<th class="c" style="width:9%">Total Late</th>
			</tr></thead>
			<tbody>${body}</tbody>
		</table>
		<div class="foot">
			<span>Employees: <b>${rows.length}</b> &nbsp;|&nbsp; Total late entries: <b>${total_late}</b></span>
			<span>Printed on ${e(frappe.datetime.str_to_user(frappe.datetime.now_datetime()))}</span>
		</div>
		<div class="sign"><div>Prepared By</div><div>HR Manager</div><div>Approved By</div></div>
	</body></html>`;

	const old = document.getElementById("monthly-late-print-frame");
	if (old) old.remove();
	const frame = document.createElement("iframe");
	frame.id = "monthly-late-print-frame";
	frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;";
	document.body.appendChild(frame);
	const doc = frame.contentWindow.document;
	doc.open();
	doc.write(html);
	doc.close();
	setTimeout(() => { frame.contentWindow.focus(); frame.contentWindow.print(); }, 1200);
}