frappe.query_reports["Shift Absent Report"] = {
	filters: [
		{ fieldname: "date", label: "Date", fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1 },
		{ fieldname: "shift", label: "Shift", fieldtype: "Link", options: "Shift Type" },
		{ fieldname: "department", label: "Department", fieldtype: "Link", options: "Department" },
		{ fieldname: "branch", label: "Branch", fieldtype: "Link", options: "Branch" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "status" && data && data.status) {
			value = `<span class="indicator-pill red">${value}</span>`;
		}
		return value;
	},
	onload(report) {
		report.page.add_inner_button(__("Print"), () => shift_absent_print(report)).addClass("btn-primary");
	},
};

function shift_absent_print(report) {
	const rows = (report.data || []).filter((r) => r && r.employee);
	if (!rows.length) {
		frappe.msgprint(__("Print ke liye koi record nahi hai."));
		return;
	}
	const f = report.get_filter_values() || {};
	const e = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	const dt = (d) => (d ? frappe.datetime.str_to_user(d) : "");
	const base = frappe.urllib.get_base_url();

	let filt = "Date: <b>" + dt(f.date) + "</b> &nbsp;|&nbsp; Shift: <b>" + (f.shift ? e(f.shift) : "All") + "</b>";
	if (f.department) filt += " &nbsp;|&nbsp; Department: <b>" + e(f.department) + "</b>";
	if (f.branch) filt += " &nbsp;|&nbsp; Branch: <b>" + e(f.branch) + "</b>";

	const section = (title, list) => {
		if (!list.length) return "";
		const body = list.map((r, i) => `
			<tr>
				<td class="c">${i + 1}</td>
				<td>${e(r.employee)}</td>
				<td>${e(r.employee_name)}</td>
				<td>${e(r.department)}</td>
				<td>${e(r.designation)}</td>
			</tr>`).join("");
		return `
		<div class="sec">
			<div class="sec-head"><span>${title} &nbsp;(${dt(list[0].date)})</span><span>Absent: ${list.length}</span></div>
			<table>
				<thead><tr>
					<th class="c" style="width:6%">#</th>
					<th style="width:12%">Employee</th>
					<th style="width:30%">Employee Name</th>
					<th style="width:26%">Department</th>
					<th>Designation</th>
				</tr></thead>
				<tbody>${body}</tbody>
			</table>
		</div>`;
	};
	const rows_a = rows.filter((r) => r.grp !== "B");
	const rows_b = rows.filter((r) => r.grp === "B");
	const sections = section("SHIFT A", rows_a) + section("SHIFT B", rows_b);
	const counts = [];
	if (rows_a.length) counts.push("Shift A absent: <b>" + rows_a.length + "</b>");
	if (rows_b.length) counts.push("Shift B absent: <b>" + rows_b.length + "</b>");
	counts.push("Total absent: <b>" + rows.length + "</b>");

	const html = `<!doctype html><html><head><meta charset="utf-8"><title>Shift Absent Report</title>
	<style>
		@page { size: A4 portrait; margin: 12mm; }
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
		td { padding: 5px 6px; border-bottom: 1px solid #ddd; }
		tbody tr:nth-child(even) td { background: #f5f7fa; }
		.c { text-align: center; }
		th.c { text-align: center; }
		.sec { margin-bottom: 14px; }
		.sec + .sec { margin-top: 6px; }
		.sec-head { display: flex; justify-content: space-between; background: #e8edf5; border-left: 5px solid #16233A;
			padding: 6px 10px; margin-bottom: 4px; font-size: 14px; font-weight: bold; color: #16233A; }
		.foot { display: flex; justify-content: space-between; margin-top: 10px; }
		.sign { margin-top: 45px; display: flex; justify-content: space-between; }
		.sign div { width: 30%; border-top: 1px solid #111; text-align: center; padding-top: 3px; }
	</style></head><body>
		<div class="head">
			<img src="${base}/files/atslogo.png" onerror="if(!this.dataset.t){this.dataset.t=1;this.src='${base}/files/ats.jpeg';}else{this.style.display='none';}">
			<div class="title"><h2>SHIFT ABSENT REPORT</h2><div>${filt}</div></div>
		</div>
		${sections}
		<div class="foot">
			<span>${counts.join(" &nbsp;|&nbsp; ")}</span>
			<span>Printed on ${e(frappe.datetime.str_to_user(frappe.datetime.now_datetime()))}</span>
		</div>
		<div class="sign"><div>Prepared By</div><div>HR Manager</div><div>Approved By</div></div>
	</body></html>`;

	const old = document.getElementById("shift-absent-print-frame");
	if (old) old.remove();
	const frame = document.createElement("iframe");
	frame.id = "shift-absent-print-frame";
	frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;";
	document.body.appendChild(frame);
	const doc = frame.contentWindow.document;
	doc.open();
	doc.write(html);
	doc.close();
	setTimeout(() => { frame.contentWindow.focus(); frame.contentWindow.print(); }, 1200);
}