frappe.query_reports["Attendance Summary Report"] = {
	filters: [
		{ fieldname: "date", label: "Date", fieldtype: "Date", default: frappe.datetime.add_days(frappe.datetime.get_today(), -1), reqd: 1 },
		{ fieldname: "company", label: "Company", fieldtype: "Link", options: "Company" },
		{ fieldname: "branch", label: "Branch", fieldtype: "Link", options: "Branch" },
		{ fieldname: "department", label: "Department", fieldtype: "Link", options: "Department" },
		{ fieldname: "shift", label: "Shift", fieldtype: "Link", options: "Shift Type" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && data.is_total) value = `<b>${value}</b>`;
		else if (column.fieldname === "absent" && data && data.absent) value = `<span style="color:#c0332b;font-weight:bold">${value}</span>`;
		return value;
	},
	onload(report) {
		report.page.add_inner_button(__("Print"), () => att_summary_print(report)).addClass("btn-primary");
	},
};

function att_summary_print(report) {
	const rows = (report.data || []).filter((r) => r && r.department);
	if (!rows.length) {
		frappe.msgprint(__("Print ke liye koi record nahi hai."));
		return;
	}
	const f = report.get_filter_values() || {};
	const e = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	const n = (v) => cint(v);
	const logo = frappe.urllib.get_base_url() + "/files/atslogo.png";

	let filt = "Date: <b>" + e(frappe.datetime.str_to_user(f.date)) + "</b>";
	if (f.company) filt += " &nbsp;|&nbsp; Company: <b>" + e(f.company) + "</b>";
	if (f.branch) filt += " &nbsp;|&nbsp; Branch: <b>" + e(f.branch) + "</b>";
	if (f.department) filt += " &nbsp;|&nbsp; Department: <b>" + e(f.department) + "</b>";
	if (f.shift) filt += " &nbsp;|&nbsp; Shift: <b>" + e(f.shift) + "</b>";

	let i = 0;
	const body = rows.map((r) => {
		if (r.is_total) {
			return `<tr class="tot"><td></td><td>TOTAL</td><td class="c">${n(r.permanent)}</td><td class="c">${n(r.daily)}</td>
				<td class="c">${n(r.total)}</td><td class="c">${n(r.absent)}</td></tr>`;
		}
		i += 1;
		return `<tr><td class="c">${i}</td><td>${e(r.department)}</td><td class="c">${n(r.permanent)}</td>
			<td class="c">${n(r.daily)}</td><td class="c">${n(r.total)}</td>
			<td class="c ${n(r.absent) ? "abs" : ""}">${n(r.absent)}</td></tr>`;
	}).join("");

	const html = `<!doctype html><html><head><meta charset="utf-8"><title>Attendance Summary</title>
	<style>
		@page { size: A4 portrait; margin: 12mm; }
		* { box-sizing: border-box; }
		body { font-family: Arial, Helvetica, sans-serif; color: #111; font-size: 12px; margin: 0;
			-webkit-print-color-adjust: exact; print-color-adjust: exact; }
		.head { display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #16233A; padding-bottom: 6px; margin-bottom: 10px; }
		.head img { height: 46px; }
		.title { text-align: right; }
		.title h2 { margin: 0; font-size: 18px; letter-spacing: 1px; color: #16233A; }
		.title div { font-size: 12px; margin-top: 3px; }
		table { width: 100%; border-collapse: collapse; }
		thead { display: table-header-group; }
		tr { page-break-inside: avoid; }
		th { background: #16233A; color: #fff; padding: 6px; font-size: 12px; border: 1px solid #16233A; }
		td { padding: 5px 6px; border: 1px solid #ccc; }
		.c { text-align: center; }
		.abs { font-weight: bold; color: #c0332b; }
		.tot td { font-weight: bold; background: #e9edf3; border-top: 2px solid #16233A; }
		.foot { text-align: right; margin-top: 8px; font-size: 11px; }
		.sign { margin-top: 50px; display: flex; justify-content: space-between; }
		.sign div { width: 30%; border-top: 1px solid #111; text-align: center; padding-top: 3px; }
	</style></head><body>
		<div class="head">
			<img src="${logo}" onerror="this.style.display='none'">
			<div class="title"><h2>ATTENDANCE SUMMARY</h2><div>${filt}</div></div>
		</div>
		<table>
			<thead><tr>
				<th style="width:6%">#</th>
				<th style="width:34%;text-align:left">Department</th>
				<th style="width:15%">Permanent Staff</th>
				<th style="width:15%">Daily Wages Staff</th>
				<th style="width:15%">Total Staff</th>
				<th style="width:15%">Absent</th>
			</tr></thead>
			<tbody>${body}</tbody>
		</table>
		<div class="foot">Printed on ${e(frappe.datetime.str_to_user(frappe.datetime.now_datetime()))}</div>
		<div class="sign"><div>Prepared By</div><div>HR Manager</div><div>Approved By</div></div>
	</body></html>`;

	const old = document.getElementById("att-summary-print-frame");
	if (old) old.remove();
	const frame = document.createElement("iframe");
	frame.id = "att-summary-print-frame";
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