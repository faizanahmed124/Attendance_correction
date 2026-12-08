frappe.pages["duplicate-attendance-tool"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Duplicate Attendance Tool"),
		single_column: true,
	});
	const API = "attendance_correction.attendance_correction.page.duplicate_attendance_tool.duplicate_attendance_tool.";
	const esc = (v) => frappe.utils.escape_html(String(v ?? ""));

	let groups = []; // one per employee and date in the loaded range; the other filters only hide
	let applied = {}; // those filters as they were when Load was last pressed
	let departments = [];
	let loaded = null; // { from_date, to_date } of the rows on screen
	const selected = new Set(); // attendance names ticked for deletion
	let req = 0;
	let saving = false;

	// ------------------------------------------------------------ filters

	// nothing is shown or filtered until Load is pressed
	const from_field = page.add_field({ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1 });
	const to_field = page.add_field({ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1 });
	const dept_field = page.add_field({
		fieldname: "department", label: __("Department"), fieldtype: "Autocomplete",
		options: [], max_items: 1000, ignore_validation: 1, // part of a name filters too
	});
	const id_field = page.add_field({ fieldname: "employee", label: __("Employee ID"), fieldtype: "Data" });
	const name_field = page.add_field({ fieldname: "employee_name", label: __("Employee Name"), fieldtype: "Data" });

	// "All Departments" is a choice in the list and what the box shows when nothing else is chosen
	const ALL = __("All Departments");
	const set_department_choices = () => dept_field.set_data([ALL, ...departments]);
	const contains = dept_field.awesomplete.filter;
	// a box already holding a complete choice offers the whole list, not just that choice
	dept_field.awesomplete.filter = function (item, input) {
		return input === ALL || departments.includes(input) || contains.call(this, item, input);
	};
	set_department_choices();
	dept_field.$input.val(ALL)
		.on("focus click", function () {
			this.select(); // typing replaces the current choice
			dept_field.awesomplete.evaluate();
		})
		.on("blur", function () {
			if (!this.value.trim()) this.value = ALL;
		});

	page.set_primary_action(__("Save"), () => save(), "check");
	page.set_secondary_action(__("Load"), () => load(), "refresh");

	// ------------------------------------------------------------ layout

	$(`<style>
		.dat { padding: 16px 20px 24px; color: var(--heading-color); }
		.dat-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin-bottom: 14px; }
		.dat-card { border: 1px solid var(--border-color); border-radius: 10px; padding: 12px 16px; background: var(--card-bg); }
		.dat-card b { display: block; font-size: 22px; line-height: 1.3; color: var(--heading-color); }
		.dat-card span { font-size: 12px; color: var(--heading-color); }
		.dat-card.danger.on { border-color: var(--red-500); }
		.dat-card.danger.on b { color: var(--red-500); }
		.dat-bar { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; font-size: 12px; color: var(--heading-color); }
		.dat-scroll { overflow: auto; max-height: calc(100vh - 320px); min-height: 220px; border: 1px solid var(--border-color); border-radius: 10px; background: var(--card-bg); }
		.dat table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 12.5px; }
		.dat th, .dat td { padding: 9px 12px; border-bottom: 1px solid var(--border-color); white-space: nowrap; vertical-align: top; }
		.dat thead th { position: sticky; top: 0; z-index: 3; background: var(--control-bg); font-weight: 600; text-align: left; color: var(--heading-color); }
		.dat .num { text-align: right; font-variant-numeric: tabular-nums; }
		.dat .del { position: sticky; right: 0; z-index: 2; text-align: center; background: var(--card-bg); border-left: 1px solid var(--border-color); min-width: 74px; }
		.dat thead .del { z-index: 4; background: var(--control-bg); }
		.dat .del input { width: 17px; height: 17px; margin: 0; cursor: pointer; }
		.dat .del input:disabled { cursor: not-allowed; }
		.dat tr.rec.first td { border-top: 2px solid var(--gray-400); }
		.dat .badges { display: flex; gap: 4px; margin-top: 3px; }
		.dat tr.rec:hover td { background: var(--fg-hover-color); }
		.dat tr.rec.on td { background: var(--bg-red, #fff0f0); }
		.dat .sub { display: block; font-size: 11px; color: var(--heading-color); }
		.dat a, .dat .text-muted, .dat .indicator-pill.gray { color: var(--heading-color) !important; }
		.dat .empty { padding: 60px 20px; text-align: center; color: var(--heading-color); white-space: normal; }
	</style>
	<div class="dat">
		<div class="dat-cards">
			<div class="dat-card"><b data-k="employees">0</b><span>${__("Employees with duplicates")}</span></div>
			<div class="dat-card"><b data-k="records">0</b><span>${__("Attendance records")}</span></div>
			<div class="dat-card"><b data-k="extra">0</b><span>${__("Extra records (beyond one each)")}</span></div>
			<div class="dat-card danger"><b data-k="selected">0</b><span>${__("Ticked for deletion")}</span></div>
		</div>
		<div class="dat-bar"><span class="dat-info"></span></div>
		<div class="dat-scroll"><table>
			<thead><tr>
				<th>${__("Date")}</th><th>${__("Employee ID")}</th><th>${__("Employee Name")}</th><th>${__("Department")}</th>
				<th>${__("Attendance")}</th><th>${__("Status")}</th><th>${__("Shift")}</th>
				<th>${__("In")}</th><th>${__("Out")}</th>
				<th class="num">${__("Duty H")}</th>
				<th class="num">${__("OT H")}</th><th class="num">${__("Less Duty H")}</th>
				<th class="del">${__("Delete")}</th>
			</tr></thead>
			<tbody></tbody>
		</table></div>
	</div>`).appendTo(page.main);

	const $root = page.main.find(".dat");
	const $body = $root.find("tbody");

	// ------------------------------------------------------------ rendering

	const clock = (value, date) => {
		if (!value) return "—";
		const [day, time] = value.split(" ");
		const other = day !== date ? `<span class="sub">${esc(frappe.datetime.str_to_user(day))}</span>` : "";
		return esc(time.padStart(8, "0").slice(0, 5)) + other;
	};
	const hours = (v) => (v ? Number(v).toFixed(2) : "0");
	const pill = (text, color) => `<span class="indicator-pill ${color} no-indicator-dot">${esc(text)}</span>`;
	const STATUS_COLOR = { Present: "green", Absent: "red", "On Leave": "blue", "Half Day": "orange", "Work From Home": "blue", Rest: "gray", Holiday: "gray" };

	const typed = (field) => (field.$input.val() || "").trim();
	const read_filters = () => ({
		dept: typed(dept_field) === ALL ? "" : typed(dept_field).toLowerCase(),
		id: typed(id_field).toLowerCase(),
		name: typed(name_field).toLowerCase(),
	});

	const user_date = (d) => frappe.datetime.str_to_user(d);
	const range_text = ({ from_date, to_date }) =>
		from_date === to_date ? user_date(from_date) : __("{0} to {1}", [user_date(from_date), user_date(to_date)]);
	const group_key = (g) => `${g.date}|${g.employee}`;

	function visible_groups() {
		const { dept, id, name } = applied;
		const exact = departments.some((d) => d.toLowerCase() === dept);
		return groups.filter((g) =>
			(!dept || (exact ? g.department.toLowerCase() === dept : g.department.toLowerCase().includes(dept)))
			&& (!id || g.employee.toLowerCase().includes(id))
			&& (!name || g.employee_name.toLowerCase().includes(name)));
	}

	function record_html(g, r, first) {
		const on = selected.has(r.name);
		return `<tr class="rec${first ? " first" : ""}${on ? " on" : ""}" data-name="${esc(r.name)}" data-key="${esc(group_key(g))}">
			<td>${esc(user_date(g.date))}</td>
			<td><a href="/app/employee/${encodeURIComponent(g.employee)}" target="_blank"><b>${esc(g.employee)}</b></a></td>
			<td><b>${esc(g.employee_name)}</b>${first ? `<span class="badges">${group_badges(g)}</span>` : ""}</td>
			<td>${esc(g.department || __("No Department"))}</td>
			<td><a href="/app/attendance/${encodeURIComponent(r.name)}" target="_blank">${esc(r.name)}</a>
				<span class="sub">${r.docstatus === 1 ? __("Submitted") : __("Draft")}</span></td>
			<td>${pill(__(r.status), STATUS_COLOR[r.status] || "gray")}</td>
			<td>${esc(r.shift || "—")}</td>
			<td>${clock(r.in_time, g.date)}</td>
			<td>${clock(r.out_time, g.date)}</td>
			<td class="num">${hours(r.duty_h)}</td>
			<td class="num">${hours(r.ot_h)}</td><td class="num">${hours(r.less_h)}</td>
			<td class="del"><input type="checkbox" class="dat-tick" aria-label="${esc(__("Delete {0}", [r.name]))}"
				${on ? "checked" : ""} ${r.locked ? "disabled" : ""} title="${esc(r.locked)}"></td>
		</tr>`;
	}

	const group_badges = (g) => {
		const all = g.records.every((r) => selected.has(r.name));
		return (g.extended_hours ? pill(__("Extended Hours"), "blue") : "")
			+ (new Set(g.records.map((r) => r.shift)).size > 1 ? pill(__("Different shifts"), "yellow") : "")
			+ (all ? pill(__("All records ticked: no attendance will remain"), "red") : "");
	};

	const group_html = (g) => g.records.map((r, i) => record_html(g, r, !i)).join("");

	function message(text) {
		$body.html(`<tr><td colspan="13" class="empty">${esc(text)}</td></tr>`);
	}

	function render() {
		if (!loaded) return;
		const list = visible_groups();
		if (list.length) $body[0].innerHTML = list.map(group_html).join("");
		else if (groups.length) message(__("No employee with duplicate attendance matches these filters."));
		else message(__("No duplicate attendance found for {0}.", [range_text(loaded)]));
		summary();
	}

	function summary() {
		const list = visible_groups();
		const records = list.reduce((n, g) => n + g.records.length, 0);
		const set = (k, v) => $root.find(`[data-k="${k}"]`).text(v);
		set("employees", new Set(list.map((g) => g.employee)).size);
		set("records", records);
		set("extra", records - list.length);
		set("selected", selected.size);
		$root.find(".dat-card.danger").toggleClass("on", selected.size > 0);

		const shown = new Set(list.flatMap((g) => g.records.map((r) => r.name)));
		const hidden = [...selected].filter((n) => !shown.has(n)).length;
		let info = loaded ? __("Showing {0} of {1} duplicate cases (employee and date)", [list.length, groups.length]) : "";
		if (hidden) info += " — " + __("{0} ticked records are hidden by the filters", [hidden]);
		$root.find(".dat-info").text(info);

		page.btn_primary.prop("disabled", saving);
		// first span is the label; the last one is only the underlined shortcut letter
		page.btn_primary.find("span").first().text(selected.size ? __("Save ({0})", [selected.size]) : __("Save"));
	}

	$body.on("change", ".dat-tick", function () {
		const $tr = $(this).closest("tr");
		const name = $tr.attr("data-name");
		this.checked ? selected.add(name) : selected.delete(name);
		$tr.toggleClass("on", this.checked);
		const key = $tr.attr("data-key");
		const g = groups.find((x) => group_key(x) === key);
		if (g) $body.find("tr.first").filter((i, el) => el.dataset.key === key)
			.find(".badges").html(group_badges(g));
		summary();
	});

	// ------------------------------------------------------------ loading

	// the Load button: takes whatever is in the filters now
	function load() {
		const range = { from_date: from_field.get_value(), to_date: to_field.get_value() };
		const warn = (text) => frappe.show_alert({ message: text, indicator: "orange" });
		if (!range.from_date || !range.to_date) return warn(__("Select From Date and To Date first."));
		if (range.from_date > range.to_date) return warn(__("From Date cannot be after To Date."));
		const go = () => {
			applied = read_filters();
			fetch_range(range);
		};
		if (!selected.size || same_range(range, loaded)) return go();
		frappe.confirm(__("{0} ticked records are not saved. Load another date range and discard the ticks?", [selected.size]), go);
	}

	const same_range = (a, b) => !!b && a.from_date === b.from_date && a.to_date === b.to_date;

	function fetch_range(range) {
		const my = ++req;
		if (!same_range(range, loaded)) {
			// never leave another range's rows on screen
			groups = [];
			loaded = null;
			selected.clear();
			message(__("Loading..."));
			summary();
		}
		frappe.call({
			method: API + "get_duplicates",
			args: range,
			callback: (r) => {
				if (my !== req) return; // a newer request superseded this one
				const before = new Map(groups.flatMap((g) => g.records.map((x) => [x.name, x.modified])));
				groups = r.message.groups;
				loaded = range;
				// a tick survives a refresh only if that record is unchanged and still deletable
				const valid = new Set(groups.flatMap((g) => g.records)
					.filter((x) => !x.locked && before.get(x.name) === x.modified).map((x) => x.name));
				[...selected].forEach((n) => valid.has(n) || selected.delete(n));
				departments = r.message.departments;
				set_department_choices();
				render();
			},
			error: () => {
				if (my === req && !loaded) message(__("Could not load. Press Load to try again."));
			},
		});
	}

	// ------------------------------------------------------------ saving

	function save() {
		if (saving) return;
		if (!selected.size) return frappe.show_alert({ message: __("Tick at least one record first."), indicator: "orange" });
		const range = loaded;
		const chosen = groups
			.map((g) => ({ g, del: g.records.filter((r) => selected.has(r.name)) }))
			.filter((x) => x.del.length);
		const emptied = chosen.filter((x) => x.del.length === x.g.records.length);
		const extended = chosen.filter((x) => x.g.extended_hours);

		const lines = chosen.map((x) => x.del.map((r) =>
			`<tr><td>${esc(user_date(x.g.date))}</td><td>${esc(x.g.employee)}<br><span class="text-muted">${esc(x.g.employee_name)}</span></td>
			<td>${esc(r.name)}</td><td>${esc(__(r.status))}</td><td>${esc(r.shift || "—")}</td>
			<td>${x.g.records.length - x.del.length}</td></tr>`).join("")).join("");
		let warnings = "";
		if (emptied.length) {
			warnings += `<div class="alert alert-danger">${esc(__("These employees will have NO attendance left on the date shown: {0}",
				[emptied.map((x) => `${x.g.employee} ${x.g.employee_name} (${user_date(x.g.date)})`).join(", ")]))}</div>`;
		}
		if (extended.length) {
			warnings += `<div class="alert alert-warning">${esc(__("Extended Hours employees ({0}): the automatic job may rebuild their attendance from check-ins.",
				[[...new Set(extended.map((x) => x.g.employee))].join(", ")]))}</div>`;
		}

		const dialog = new frappe.ui.Dialog({
			title: __("Delete {0} attendance records of {1}?", [selected.size, range_text(range)]),
			size: "large",
			fields: [{
				fieldtype: "HTML",
				options: `${warnings}<div style="max-height:45vh;overflow:auto;"><table class="table table-bordered" style="font-size:12.5px;">
					<thead><tr><th>${__("Date")}</th><th>${__("Employee")}</th><th>${__("Attendance")}</th><th>${__("Status")}</th>
					<th>${__("Shift")}</th><th>${__("Records left")}</th></tr></thead><tbody>${lines}</tbody></table></div>
					<p class="text-muted">${__("The records are cancelled and removed from the Attendance list.")}</p>`,
			}],
			primary_action_label: __("Delete"),
			primary_action() {
				dialog.hide();
				send(range, chosen);
			},
		});
		dialog.get_primary_btn().removeClass("btn-primary").addClass("btn-danger");
		dialog.show();
	}

	function send(range, chosen) {
		if (saving) return;
		saving = true;
		summary();
		const selections = chosen.map((x) => ({
			employee: x.g.employee,
			date: x.g.date,
			seen: Object.fromEntries(x.g.records.map((r) => [r.name, r.modified])),
			delete: x.del.map((r) => r.name),
		}));
		frappe.call({
			method: API + "delete_records",
			args: { selections: JSON.stringify(selections) },
			freeze: true,
			freeze_message: __("Deleting attendance..."),
			callback: (r) => {
				selected.clear();
				frappe.show_alert({
					message: __("{0} attendance records deleted for {1} employees.", [r.message.deleted, r.message.employees]),
					indicator: "green",
				}, 7);
			},
			// on success and on refusal alike, show what is really there now
			always: () => {
				saving = false;
				summary();
				fetch_range(range);
			},
		});
	}

	window.addEventListener("beforeunload", (e) => { if (selected.size) { e.preventDefault(); e.returnValue = ""; } });
	// coming back from an Attendance form or another page
	$(wrapper).on("show", () => loaded && !saving && fetch_range(loaded));

	summary();
	from_field.set_value(frappe.datetime.get_today());
	to_field.set_value(frappe.datetime.get_today());
};
