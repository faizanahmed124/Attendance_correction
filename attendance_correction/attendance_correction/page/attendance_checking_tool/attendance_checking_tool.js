frappe.pages["attendance-checking-tool"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: "Attendance Checking Tool",
		single_column: true,
	});
	const API = "attendance_correction.attendance_correction.page.attendance_checking_tool.attendance_checking_tool.";
	const today = frappe.datetime.get_today();

	let rows = [];
	let shown = null; // date range of the rows on screen
	let me = frappe.session.user_fullname || frappe.session.user;

	// Ticked but not yet saved. The user cannot switch away until these are saved. They are also
	// backed up in the browser, so after closing the tab they are still waiting to be saved.
	const STORE = "attendance_check_pending:" + frappe.session.user;
	const key = (r) => r.employee + "|" + r.attendance_date;
	const pending = new Map();
	function restore() {
		try {
			const saved = JSON.parse(localStorage.getItem(STORE) || "[]");
			pending.clear();
			saved.forEach((r) => pending.set(key(r), r));
		} catch (e) { /* unreadable backup or storage disabled */ }
	}
	restore();
	function backup() {
		try {
			if (pending.size) localStorage.setItem(STORE, JSON.stringify([...pending.values()]));
			else localStorage.removeItem(STORE);
		} catch (e) { /* storage full or disabled */ }
	}

	const f = {};
	const add = (fieldname, label, fieldtype, extra) => {
		f[fieldname] = page.add_field(Object.assign({ fieldname, label, fieldtype }, extra || {}));
	};
	add("from_date", __("From Date"), "Date", { default: today });
	add("to_date", __("To Date"), "Date", { default: today });
	// parent (group) departments are not offered
	add("department", __("Department"), "Link", { options: "Department", get_query: () => ({ filters: { is_group: 0 } }) });
	add("branch", __("Branch"), "Link", { options: "Branch" });
	add("employee", __("Employee ID"), "Link", { options: "Employee" });

	page.set_primary_action(__("Save"), () => save(), "check");
	page.set_secondary_action(__("Load"), () => load(), "refresh");

	$(`<div style="padding:15px 20px;">
		<div id="ac-summary" class="text-muted" style="margin-bottom:8px;"></div>
		<div style="overflow:auto;"><table class="table table-bordered table-hover" id="ac-table">
			<thead><tr style="background:var(--control-bg);">
				<th id="ac-sort-id" style="cursor:pointer;user-select:none;" title="${__("Sort by Id")}">${__("Id")} <span id="ac-sort-arrow"></span></th><th>${__("Name")}</th><th>${__("Date")}</th>
				<th>${__("In")}</th><th>${__("Out")}</th><th>${__("Status")}</th>
				<th>${__("Duty H")}</th><th>${__("OT.H")}</th><th>${__("LDH")}</th>
				<th style="width:40px;"><input type="checkbox" id="ac-all"></th>
			</tr></thead><tbody id="ac-body"></tbody></table></div>
	</div>`).appendTo($(wrapper).find(".page-content"));
	const $body = $("#ac-body", wrapper);

	const esc = frappe.utils.escape_html;

	// Same status colours as the Attendance Correction Tool (Work From Home has none there, so teal)
	// status: [class, light background, light text, dark background, dark text]
	const STATUS_STYLE = {
		Present: ["present", "#d4edda", "#155724", "#173d27", "#8fe3a8"],
		Absent: ["absent", "#f8d7da", "#ea0920", "#4a1c22", "#ff9aa4"],
		"Half Day": ["half", "#fff1c1", "#9a6b00", "#453708", "#ffd966"],
		Rest: ["rest", "#e0f0ff", "#004b87", "#12344d", "#9fd3ff"],
		Holiday: ["holiday", "#e8d9ff", "#5b2c83", "#33224d", "#d4b8ff"],
		"On Leave": ["leave", "#ffe5d0", "#b45309", "#4a2c12", "#ffbf8a"],
		"Work From Home": ["wfh", "#d2f4ee", "#0f6b5c", "#0f3f3a", "#7fe0d0"],
	};
	if (!document.getElementById("ac-status-style")) {
		const css = Object.values(STATUS_STYLE).map(([c, bg, fg, dark_bg, dark_fg]) =>
			`.ac-status-${c} { background: ${bg}; color: ${fg}; }`
			+ `[data-theme="dark"] .ac-status-${c} { background: ${dark_bg}; color: ${dark_fg}; }`).join("");
		$(`<style id="ac-status-style">.ac-status { display: inline-block; min-width: 120px; padding: 3px 10px;
			border-radius: 6px; font-weight: 700; text-align: center; white-space: nowrap; }${css}</style>`).appendTo("head");
	}
	function status_html(status) {
		const style = STATUS_STYLE[status];
		return style ? `<span class="ac-status ac-status-${style[0]}">${esc(__(status))}</span>` : esc(status || "");
	}
	// Id column sort: serial (natural, so 2 comes before 10), ascending or descending
	let id_dir = 1;
	const id_cmp = new Intl.Collator(undefined, { numeric: true }).compare;
	function sort_rows() {
		rows.sort((a, b) => id_dir * id_cmp(a.employee, b.employee) || a.attendance_date.localeCompare(b.attendance_date));
		$("#ac-sort-arrow", wrapper).text(id_dir === 1 ? "▲" : "▼");
	}
	$(wrapper).on("click", "#ac-sort-id", () => { id_dir = -id_dir; render(); });
	let render_token = 0;
	const checked_title = (r) => (r.checked ? __("Checked by {0}", [r.checked_by]) : "");
	function row_html(r, i) {
		return `<tr data-i="${i}"><td>${esc(r.employee)}</td><td>${esc(r.employee_name || "")}</td>`
			+ `<td>${frappe.datetime.str_to_user(r.attendance_date)}</td>`
			+ `<td>${r.in_time}</td><td>${r.out_time}</td><td>${status_html(r.status)}</td>`
			+ `<td>${r.duty_h}</td><td>${r.ot_h}</td><td>${r.ldh}</td>`
			+ `<td><input type="checkbox" class="ac-row" ${r.checked ? "checked disabled" : ""} title="${esc(checked_title(r))}"></td></tr>`;
	}
	// Build HTML in big chunks (one innerHTML write each) so large result sets paint quickly
	function render() {
		const token = ++render_token;
		sort_rows();
		const el = $body[0];
		el.innerHTML = "";
		const CHUNK = 500;
		let i = 0;
		const step = () => {
			if (token !== render_token) return;
			const parts = [];
			for (const end = Math.min(i + CHUNK, rows.length); i < end; i++) parts.push(row_html(rows[i], i));
			el.insertAdjacentHTML("beforeend", parts.join(""));
			if (i < rows.length) requestAnimationFrame(step);
		};
		step();
		summary();
	}

	function summary() {
		const n = rows.filter((r) => r.checked).length;
		$("#ac-summary", wrapper).text(
			(rows.length ? __("{0} of {1} checked", [n, rows.length]) : __("No attendance records found."))
			+ (pending.size ? " — " + __("{0} not saved yet", [pending.size]) : ""));
		const all = rows.length > 0 && n === rows.length;
		$("#ac-all", wrapper).prop({ checked: all, disabled: all });
	}

	// One way only: there is no untick
	function check_row(i) {
		const r = rows[i];
		if (r.checked) return;
		r.checked = 1;
		r.checked_by = me;
		pending.set(key(r), { employee: r.employee, attendance_date: r.attendance_date });
		show_checked(i);
	}

	$(wrapper).on("change", ".ac-row", function () {
		check_row($(this).closest("tr").data("i"));
		backup();
		summary();
	});
	$(wrapper).on("change", "#ac-all", function () {
		const box = this;
		box.checked = false;
		const n = rows.filter((r) => !r.checked).length;
		if (!n) return summary();
		frappe.confirm(__("Check all {0} remaining records? This cannot be undone.", [n]), () => {
			rows.forEach((_, i) => check_row(i));
			backup();
			summary();
		});
	});

	let req = 0;

	function load() {
		const v = Object.fromEntries(Object.entries(f).map(([k, x]) => [k, x.get_value() || ""]));
		if (!v.from_date || !v.to_date) return;
		if (frappe.datetime.str_to_obj(v.from_date) > frappe.datetime.str_to_obj(v.to_date)) return;
		must_save(() => {
			const my = ++req;
			$("#ac-summary", wrapper).text(__("Loading..."));
			frappe.call({
				method: API + "get_records",
				args: v,
				callback: (r) => {
					if (my !== req) return; // a newer request superseded this one
					me = r.message.user;
					rows = r.message.rows;
					shown = { from_date: v.from_date, to_date: v.to_date };
					rows.forEach((x) => { if (pending.has(key(x))) { x.checked = 1; x.checked_by = me; } });
					render();
				},
			});
		});
	}

	let dialog = null;
	const close_dialog = () => { if (dialog) dialog.hide(); dialog = null; };

	// Popup with Save as the only way forward (closing it stays on the page)
	function must_save(proceed) {
		if (!pending.size) return proceed && proceed();
		close_dialog();
		dialog = new frappe.ui.Dialog({
			title: __("Save required"),
			fields: [{ fieldtype: "HTML", options: `<p style="font-size:14px;">${__("{0} employees are checked by {1}. Save to continue.", [pending.size, esc(me)])}</p>` }],
			primary_action_label: __("Save"),
			primary_action() { close_dialog(); save(proceed); },
		});
		dialog.show();
	}

	let saving = false;

	// proceed runs only once the save has gone through
	function save(proceed) {
		if (saving) return;
		const sent = [...pending.entries()];
		if (!sent.length) {
			frappe.show_alert({ message: __("Nothing to save"), indicator: "orange" });
			return proceed && proceed();
		}
		saving = true;
		frappe.call({
			method: API + "save_checks", freeze: true,
			args: { checked: JSON.stringify(sent.map(([, r]) => r)) },
			callback: (r) => {
				saving = false;
				sent.forEach(([k]) => pending.delete(k));
				backup();
				frappe.show_alert({ message: __("{0} employees checked by {1}", [r.message.added, esc(r.message.user)]), indicator: "green" });
				if (rows.length) summary();
				proceed && proceed();
			},
			always: () => { saving = false; },
		});
	}

	function show_checked(i) {
		const box = $body[0].querySelector(`tr[data-i="${i}"] .ac-row`);
		if (box) { box.checked = true; box.disabled = true; box.title = checked_title(rows[i]); }
	}

	// Show what other users have checked, without reloading the table
	function sync() {
		if (!shown || saving) return;
		const my = req;
		frappe.call({
			method: API + "get_checks",
			args: shown,
			callback: (r) => {
				if (my !== req) return; // the table was reloaded meanwhile
				const checks = new Map(r.message.checks.map((c) => [key(c), c.checked_by]));
				rows.forEach((x, i) => {
					if (!checks.has(key(x))) return;
					x.checked = 1;
					x.checked_by = checks.get(key(x));
					show_checked(i);
				});
				checks.forEach((_, k) => pending.delete(k)); // someone's check is already saved
				backup();
				if (!pending.size) close_dialog();
				if (rows.length) summary();
			},
		});
	}

	let sync_timer = null;
	const visible = () => !document.hidden && frappe.get_route()[0] === "attendance-checking-tool";
	function sync_soon() {
		clearTimeout(sync_timer);
		sync_timer = setTimeout(() => visible() && sync(), 500);
	}
	frappe.realtime.on("attendance_checked", sync_soon);
	document.addEventListener("visibilitychange", sync_soon);
	setInterval(() => visible() && sync(), 30000); // in case the live connection is down
	$(wrapper).on("show", sync_soon); // coming back to the tool from another page

	// ticks made or saved in another tab
	window.addEventListener("storage", (e) => {
		if (e.key !== STORE) return;
		restore();
		rows.forEach((x, i) => {
			if (!pending.has(key(x)) || x.checked) return;
			x.checked = 1;
			x.checked_by = me;
			show_checked(i);
		});
		if (!pending.size) close_dialog();
		if (rows.length) summary();
		sync_soon();
	});

	// Closing or reloading the tab: the browser asks first; unsaved ticks stay unsaved
	window.addEventListener("beforeunload", (e) => { if (pending.size) { e.preventDefault(); e.returnValue = ""; } });

	// Leaving for another page is stopped by public/js/attendance_lock.bundle.js
	// The page must still open if that script is not there (assets not built, or a tab opened before an update):
	// an error here stops Frappe from showing the page at all.
	if (frappe.attendance_guard) frappe.attendance_guard.register({ count: () => pending.size, ask: must_save });
	else console.warn("attendance_lock.bundle.js is not loaded: leaving with unsaved checks is not blocked");

	must_save(); // left unsaved from earlier (tab closed, fresh login...)
};
