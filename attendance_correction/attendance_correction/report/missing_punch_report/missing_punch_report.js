frappe.query_reports["Missing Punch Report"] = {
	filters: [
		{ fieldname: "month", label: "Month", fieldtype: "Select", reqd: 1,
			options: "January\nFebruary\nMarch\nApril\nMay\nJune\nJuly\nAugust\nSeptember\nOctober\nNovember\nDecember",
			default: moment().format("MMMM"), on_change: () => missing_punch_set_dates() },
		{ fieldname: "year", label: "Year", fieldtype: "Int", reqd: 1, default: moment().year(),
			on_change: () => missing_punch_set_dates() },
		{ fieldname: "from_date", label: "From Date", fieldtype: "Date", reqd: 1,
			default: moment().startOf("month").format("YYYY-MM-DD") },
		{ fieldname: "to_date", label: "To Date", fieldtype: "Date", reqd: 1,
			default: moment().format("YYYY-MM-DD") },
		{ fieldname: "department", label: "Department", fieldtype: "Link", options: "Department" },
		{ fieldname: "branch", label: "Branch", fieldtype: "Link", options: "Branch" },
		{ fieldname: "employee", label: "Employee", fieldtype: "Link", options: "Employee" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (["missing_in", "missing_out", "total"].includes(column.fieldname) && data && data[column.fieldname]) {
			value = `<span style="color:#c0332b;font-weight:bold">${value}</span>`;
		}
		return value;
	},
	onload(report) {
		report.page.add_inner_button(__("Print"), () => missing_punch_print(report)).addClass("btn-primary");
	},
};

// Month / Year badalne par From / To Date us mahine ki pehli aur aakhri tareekh ho jaati hai
function missing_punch_set_dates() {
	const r = frappe.query_report;
	const m = r.get_filter_value("month");
	const y = r.get_filter_value("year");
	if (!m || !y) return;
	const d = moment(m + " " + y, "MMMM YYYY");
	if (!d.isValid()) return;
	r.set_filter_value({
		from_date: d.clone().startOf("month").format("YYYY-MM-DD"),
		to_date: d.clone().endOf("month").format("YYYY-MM-DD"),
	});
}

function missing_punch_print(report) {
	const rows = (report.data || []).filter((r) => r && r.employee);
	if (!rows.length) {
		frappe.msgprint(__("Print ke liye koi record nahi hai."));
		return;
	}
	const f = report.get_filter_values() || {};
	const e = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	const base = frappe.urllib.get_base_url();

	let filt = "Period: <b>" + e(frappe.datetime.str_to_user(f.from_date)) + " to " + e(frappe.datetime.str_to_user(f.to_date)) + "</b>";
	if (f.department) filt += " &nbsp;|&nbsp; Department: <b>" + e(f.department) + "</b>";
	if (f.branch) filt += " &nbsp;|&nbsp; Branch: <b>" + e(f.branch) + "</b>";
	if (f.employee) filt += " &nbsp;|&nbsp; Employee: <b>" + e(f.employee) + "</b>";

	const t_in = rows.reduce((a, r) => a + cint(r.missing_in), 0);
	const t_out = rows.reduce((a, r) => a + cint(r.missing_out), 0);
	const body = rows.map((r, i) => `
		<tr>
			<td class="c">${i + 1}</td>
			<td>${e(r.employee)}</td>
			<td>${e(r.employee_name)}</td>
			<td>${e(r.department)}</td>
			<td>${e(r.designation)}</td>
			<td class="c">${e(r.shift)}</td>
			<td class="c miss">${e(r.missing_in)}</td>
			<td>${e(r.in_dates)}</td>
			<td class="c miss">${e(r.missing_out)}</td>
			<td>${e(r.out_dates)}</td>
		</tr>`).join("");

	const html = `<!doctype html><html><head><meta charset="utf-8"><title>Missing Punch Report</title>
	<style>
		@page { size: A4 landscape; margin: 10mm; }
		* { box-sizing: border-box; }
		body { font-family: Arial, Helvetica, sans-serif; color: #111; font-size: 11.5px; margin: 0;
			-webkit-print-color-adjust: exact; print-color-adjust: exact; }
		.head { display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #16233A; padding-bottom: 6px; margin-bottom: 8px; }
		.head img { height: 46px; }
		.title { text-align: right; }
		.title h2 { margin: 0; font-size: 18px; letter-spacing: 1px; color: #16233A; }
		.title div { font-size: 12px; margin-top: 3px; }
		table { width: 100%; border-collapse: collapse; }
		thead { display: table-header-group; }
		tr { page-break-inside: avoid; }
		th { background: #16233A; color: #fff; text-align: left; padding: 6px; font-size: 11.5px; }
		td { padding: 5px 6px; border-bottom: 1px solid #ddd; vertical-align: top; }
		tbody tr:nth-child(even) td { background: #f5f7fa; }
		.c { text-align: center; } th.c { text-align: center; }
		.miss { font-weight: bold; color: #c0332b; }
		.foot { display: flex; justify-content: space-between; margin-top: 10px; }
		.sign { margin-top: 45px; display: flex; justify-content: space-between; }
		.sign div { width: 30%; border-top: 1px solid #111; text-align: center; padding-top: 3px; }
	</style></head><body>
		<div class="head">
			<img src="${base}/files/atslogo.png" onerror="if(!this.dataset.t){this.dataset.t=1;this.src='${base}/files/ats.jpeg';}else{this.style.display='none';}">
			<div class="title"><h2>MISSING PUNCH REPORT</h2><div>${filt}</div></div>
		</div>
		<table>
			<thead><tr>
				<th class="c" style="width:4%">#</th>
				<th style="width:7%">Employee</th>
				<th style="width:15%">Employee Name</th>
				<th style="width:12%">Department</th>
				<th style="width:11%">Designation</th>
				<th class="c" style="width:7%">Shift</th>
				<th class="c" style="width:6%">Missing IN</th>
				<th style="width:15%">IN Missing Dates</th>
				<th class="c" style="width:6%">Missing OUT</th>
				<th>OUT Missing Dates</th>
			</tr></thead>
			<tbody>${body}</tbody>
		</table>
		<div class="foot">
			<span>Employees: <b>${rows.length}</b> &nbsp;|&nbsp; Missing Check-in: <b>${t_in}</b> &nbsp;|&nbsp; Missing Check-out: <b>${t_out}</b></span>
			<span>Printed on ${e(frappe.datetime.str_to_user(frappe.datetime.now_datetime()))}</span>
		</div>
		<div class="sign"><div>Prepared By</div><div>HR Manager</div><div>Approved By</div></div>
	</body></html>`;

	const old = document.getElementById("missing-punch-print-frame");
	if (old) old.remove();
	const frame = document.createElement("iframe");
	frame.id = "missing-punch-print-frame";
	frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;";
	document.body.appendChild(frame);
	const doc = frame.contentWindow.document;
	doc.open();
	doc.write(html);
	doc.close();
	setTimeout(() => { frame.contentWindow.focus(); frame.contentWindow.print(); }, 1200);
}