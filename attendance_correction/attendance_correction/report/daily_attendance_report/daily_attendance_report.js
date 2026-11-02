frappe.query_reports["Daily Attendance Report"] = {
	filters: [
		{
			fieldname: "date",
			label: __("Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
		},
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "department",
			label: __("Department"),
			fieldtype: "Link",
			options: "Department",
			get_query: () => {
				const company = frappe.query_report.get_filter_value("company");
				return company ? { filters: { company: company } } : {};
			},
		},
	],

	onload: function (report) {
		const handler = () => print_attendance_sheet(report);
		// Button in the page actions area, beside the Actions menu
		if (typeof report.page.add_button === "function") {
			report.page.add_button(__("Print"), handler, { icon: "printer", btn_class: "btn-default" });
		} else {
			report.page.add_inner_button(__("Print"), handler);
		}
	},

	formatter: function (value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && column.fieldname === "absent" && data.absent > 0) {
			value = `<span style="color: var(--red-500); font-weight: bold;">${value}</span>`;
		}
		return value;
	},
};

function print_attendance_sheet(report) {
	// keep department rows only (skips the automatic "Total" row)
	const rows = (frappe.query_report.data || []).filter(
		(r) => r && r.sr !== undefined && r.sr !== "" && Number.isInteger(Number(r.sr))
	);

	if (!rows.length) {
		frappe.msgprint(__("No data to print. Run the report first."));
		return;
	}

	const date_val = report.get_filter_value("date");
	const company = (report.get_filter_value("company") || "").toUpperCase();
	const dt = frappe.datetime.str_to_obj(date_val);
	// d/m/yyyy, same as the paper sheet
	const date_str = `${dt.getDate()}/${dt.getMonth() + 1}/${dt.getFullYear()}`;

	const sum = (k) => rows.reduce((a, r) => a + (Number(r[k]) || 0), 0);
	const esc = frappe.utils.escape_html;

	const body = rows
		.map(
			(r, i) => `
		<tr>
			<td class="sr">${i + 1}</td>
			<td class="dept">${esc(r.department)}</td>
			<td>${r.total_workers}</td>
			<td>${r.shift_a}</td>
			<td>${r.shift_b}</td>
			<td>${r.absent}</td>
			<td>${r.total}</td>
		</tr>`
		)
		.join("");

	const html = `<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>Daily Attendance Report - ${esc(date_str)}</title>
<style>
	@page { size: A4 portrait; margin: 10mm; }
	* { box-sizing: border-box; }
	body { font-family: Arial, Helvetica, sans-serif; margin: 0; color: #000; }
	table { width: 100%; border-collapse: collapse; table-layout: fixed; }
	th, td { border: 1px solid #000; text-align: center; vertical-align: middle; padding: 4px; }
	thead th { font-size: 10px; font-weight: bold; background: #fff; }
	thead tr.top th { height: 14mm; font-size: 12px; }
	tbody td { font-size: 17px; height: 13mm; }
	tbody td.sr { font-size: 10px; font-weight: bold; }
	tbody td.dept { font-size: 10px; font-weight: bold; text-transform: uppercase; }
	tfoot td { font-size: 19px; height: 14mm; }
	tfoot td.label { font-size: 10px; font-weight: bold; vertical-align: bottom; text-align: left; }
	col.c-sr { width: 7%; }
	col.c-dept { width: 21%; }
	.sign { width: 100%; border-collapse: collapse; margin-top: -1px; }
	.sign td { border: 1px solid #000; height: 26mm; vertical-align: bottom; text-align: left;
		font-size: 10px; font-weight: bold; padding: 4px 6px; width: 33.33%; }
</style>
</head>
<body>
<table>
	<colgroup>
		<col class="c-sr"><col class="c-dept"><col><col><col><col><col>
	</colgroup>
	<thead>
		<tr class="top">
			<th colspan="2">${esc(date_str)}</th>
			<th colspan="2">${esc(company)}</th>
			<th colspan="3">DAILY ATTENDANCE REPORT</th>
		</tr>
		<tr>
			<th>SR:#</th>
			<th>DEPARTMENT</th>
			<th>TOTAL WORKERS OF DEPARTMENT</th>
			<th>SHIFT A DAY</th>
			<th>SHIFT B NIGHT</th>
			<th>ABSENT</th>
			<th>TOTAL</th>
		</tr>
	</thead>
	<tbody>${body}</tbody>
	<tfoot>
		<tr>
			<td colspan="2" class="label">TOTAL WORKER</td>
			<td>${sum("total_workers")}</td>
			<td>${sum("shift_a")}</td>
			<td>${sum("shift_b")}</td>
			<td>${sum("absent")}</td>
			<td>${sum("total")}</td>
		</tr>
	</tfoot>
</table>
<table class="sign">
	<tr>
		<td>PREPARED..............................</td>
		<td>RECHECKED..............................</td>
		<td>DIRECTOR SB..............................</td>
	</tr>
</table>
</body>
</html>`;

	const w = window.open("", "_blank");
	if (!w) {
		frappe.msgprint(__("Please allow pop-ups for this site to print."));
		return;
	}
	w.document.open();
	w.document.write(html);
	w.document.close();
	w.focus();
	setTimeout(() => w.print(), 300);
}