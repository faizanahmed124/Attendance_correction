// Keeps a user on the Attendance Checking Tool until the employees they ticked are saved.
(function () {
	const PAGE = "attendance-checking-tool";
	let tool = null; // set once the tool page has loaded

	const on_tool = () => frappe.get_route()[0] === PAGE;
	const leaves_tool = (args) => !args.flat().join("/").includes(PAGE);

	// before the tool is loaded (fresh login, new tab) only the browser backup is known
	function unsaved() {
		if (tool) return tool.count();
		try {
			return JSON.parse(localStorage.getItem("attendance_check_pending:" + frappe.session.user) || "[]").length;
		} catch (e) {
			return 0;
		}
	}

	// calls through set_route are stopped before the page changes, and carried out after Save
	const orig = frappe.set_route;
	frappe.set_route = function (...args) {
		if (tool && unsaved() && on_tool() && leaves_tool(args)) {
			tool.ask(() => orig.apply(this, args));
			return Promise.resolve();
		}
		return orig.apply(this, args);
	};

	// links, back button, typed URLs, fresh logins: come back to the tool
	let wanted = null;
	function enforce() {
		if (!unsaved()) {
			wanted = null;
		} else if (!on_tool()) {
			wanted = frappe.get_route();
			orig.call(frappe, PAGE);
		} else if (wanted && tool) {
			const target = wanted;
			wanted = null;
			tool.ask(() => frappe.set_route(target));
		}
	}
	frappe.router.on("change", enforce);

	frappe.provide("frappe.attendance_guard");
	frappe.attendance_guard.register = (t) => { tool = t; };
})();
