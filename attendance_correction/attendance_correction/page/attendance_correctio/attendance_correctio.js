frappe.pages['attendance_correctio'].on_page_load = function(wrapper) {
    let page = frappe.ui.make_app_page({
        parent: wrapper,
        title: 'Attendance Correction Tool',
        single_column: true
    });

    // full screen width for this page only
    $(wrapper).addClass("attendance-correction-page");

    page.body.html(`
        <div class="attendance-filters">
            <div class="filter-field">
                <label for="employee">Employee</label>
                <input type="text" class="form-control" id="employee" placeholder="Employee ID">
            </div>

            <div class="filter-field" id="department-wrapper">
                <!-- Department Link field will be injected here -->
            </div>

            <div class="filter-field" id="branch-wrapper">
                <!-- Branch Link field will be injected here -->
            </div>

            <div class="filter-field">
                <label for="from_date">From Date</label>
                <input type="date" class="form-control" id="from_date">
            </div>

            <div class="filter-field">
                <label for="to_date">To Date</label>
                <input type="date" class="form-control" id="to_date">
            </div>

            <button class="btn btn-primary" id="load-data">Load Data</button>
        </div>

        <div id="attendance-table"></div>

        <button class="btn btn-success" id="save-changes">Save Changes</button>
    `);

    // Department Link Field
    let department_field = frappe.ui.form.make_control({
        parent: page.body.find("#department-wrapper"),
        df: {
            fieldtype: "Link",
            options: "Department",
            label: "Department",
            fieldname: "department",
            placeholder: "Select Department"
        },
        render_input: true
    });

    // Branch Link Field
    let branch_field = frappe.ui.form.make_control({
        parent: page.body.find("#branch-wrapper"),
        df: {
            fieldtype: "Link",
            options: "Branch",
            label: "Branch",
            fieldname: "branch",
            placeholder: "Select Branch"
        },
        render_input: true
    });

    // Calendar range: 2026 up to 10 years after the current year
    const MIN_DATE = "2026-01-01";
    const MAX_DATE = `${new Date().getFullYear() + 10}-12-31`;
    page.body.find("#from_date, #to_date").attr({ min: MIN_DATE, max: MAX_DATE });

    const DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

    // "dd-MM-yyyy" -> weekday name
    function getDayName(date_str) {
        const [d, m, y] = String(date_str || "").split("-").map(Number);
        return d && m && y ? DAY_NAMES[new Date(y, m - 1, d).getDay()] : "";
    }

    let tableData = [];
    let originalData = {};
    let dirtyRows = new Set();

    function evaluateDirty(rowName, rowIndex) {
        const orig = originalData[rowName];
        const current = tableData[rowIndex];
        const fields = ["status", "custom_duty_hours", "custom_overtime", "in_time", "out_time"];
        const isDirty = fields.some(f => String(current[f] || "") !== String(orig[f] || ""));
        if (isDirty) {
            dirtyRows.add(rowName);
        } else {
            dirtyRows.delete(rowName);
        }
    }

    function checkOvertimeAllowed(row, inputEl) {
        frappe.call({
            method: "frappe.client.get_value",
            args: {
                doctype: "Employee",
                filters: { name: row.employee },
                fieldname: "custom_allow_overtime"
            },
            callback: function(r) {
                if (r.message && r.message.custom_allow_overtime == 0) {
                    frappe.msgprint({
                        title: __("Overtime Not Allowed"),
                        message: __("Sorry, overtime isn't allowed for this employee."),
                        indicator: "red"
                    });
                    const orig = originalData[row.name];
                    inputEl.val(orig ? orig.custom_overtime || 0 : row.custom_overtime || 0);
                    const i = parseInt(inputEl.data("i"));
                    tableData[i]["custom_overtime"] = orig ? orig.custom_overtime || 0 : row.custom_overtime || 0;
                    evaluateDirty(row.name, i);
                }
            }
        });
    }

    function getStatusClass(status) {
        if (status === "Present")  return "status-present";
        if (status === "Absent")   return "status-absent";
        if (status === "Half Day") return "status-half";
        if (status === "Rest")     return "status-rest";
        if (status === "Holiday")  return "status-holiday";
        if (status === "On Leave") return "status-leave";
        return "";
    }

    // ✅ Statuses that count as a full present day
    const FULL_DAY_STATUSES = ["Present", "Holiday", "On Leave"];

    function getPresentDayValue(status) {
        if (FULL_DAY_STATUSES.includes(status)) return 1;
        if (status === "Half Day") return 0.5;
        return 0;
    }

    // Drops only binary floating point noise (0.1 + 0.2 -> 0.3); 9 decimals is the database maximum
    function exact(n) {
        return parseFloat(n.toFixed(9));
    }

    // ✅ LDH calculate karo duty hours se
    function calcLDH(duty_hours) {
        const dh = parseFloat(duty_hours) || 0;
        if (dh > 0 && dh < 8) {
            return String(exact(8 - dh));
        }
        return "0";
    }

    $("#load-data").click(() => {
        const emp        = $("#employee").val();
        const department = department_field.get_value();
        const shift      = $("#shift").val();
        const from_date  = $("#from_date").val();
        const to_date    = $("#to_date").val();
        const branch     = branch_field.get_value();

        // min/max only limit the picker, a typed date can still be outside the range
        if ([from_date, to_date].some(d => d && (d < MIN_DATE || d > MAX_DATE))) {
            frappe.msgprint(__("Please select dates between {0} and {1}.",
                [frappe.datetime.str_to_user(MIN_DATE), frappe.datetime.str_to_user(MAX_DATE)]));
            return;
        }

        frappe.call({
            method: "attendance_correction.attendance_correction.page.attendance_correctio.attendance_correctio.get_attendance_records",
            args: { employee: emp, department: department, shift: shift, from_date: from_date, to_date: to_date, branch: branch },
            callback: function(r) {
                tableData = r.message || [];
                originalData = {};
                dirtyRows.clear();

                tableData.forEach(row => {
                    originalData[row.name] = {
                        status:                 row.status                 || "",
                        custom_duty_hours:      row.custom_duty_hours      || 0,
                        custom_overtime:        row.custom_overtime        || 0,
                        custom_less_duty_hour:  row.custom_less_duty_hour  || 0,
                        in_time:                row.in_time                || "",
                        out_time:               row.out_time               || ""
                    };
                });

                if (tableData.length === 0) {
                    $("#attendance-table").html("<p>No records found.</p>");
                } else {
                    renderTable(tableData);
                }
            }
        });
    });

    function renderTable(data) {
        let total_duty         = 0;
        let total_overtime     = 0;
        let total_ldh          = 0;
        let total_present_days = 0;

        let html = `
            <table class="table table-bordered attendance-col-sized">
                <thead>
                    <tr>
                        <th style="width:6%;">Employee</th>
                        <th style="width:11%;">Name</th>
                        <th style="width:7.5%;">Date</th>
                        <th style="width:8%;">Status</th>
                        <th style="width:5%;">Duty Hrs</th>
                        <th style="width:5%;">OT Hrs</th>
                        <th style="width:5%;">LDH</th>
                        <th style="width:11.5%;">In Time</th>
                        <th style="width:11.5%;">Out Time</th>
                        <th>Reason</th>
                    </tr>
                </thead>
                <tbody>
        `;

        data.forEach((row, i) => {
            total_duty         += parseFloat(row.custom_duty_hours)     || 0;
            total_overtime     += parseFloat(row.custom_overtime)       || 0;
            total_ldh          += parseFloat(row.custom_less_duty_hour) || 0;
            total_present_days += getPresentDayValue(row.status);

            const statusClass = getStatusClass(row.status);
            const ldh_val = row.custom_less_duty_hour || 0;

            html += `
                <tr data-name="${row.name}">
                    <td>${row.employee}</td>
                    <td title="${frappe.utils.escape_html(row.employee_name || "")}">${row.employee_name}</td>
                    <td class="date-cell">${row.attendance_date}<div class="day-name">${getDayName(row.attendance_date)}</div></td>
                    <td>
                        <select data-i="${i}" data-field="status" data-name="${row.name}"
                            class="form-control status-select ${statusClass}">
                            <option value="Present"  ${row.status === "Present"  ? "selected" : ""}>Present</option>
                            <option value="Absent"   ${row.status === "Absent"   ? "selected" : ""}>Absent</option>
                            <option value="Half Day" ${row.status === "Half Day" ? "selected" : ""}>Half Day</option>
                            <option value="Rest"     ${row.status === "Rest"     ? "selected" : ""}>Rest</option>
                            <option value="Holiday"  ${row.status === "Holiday"  ? "selected" : ""}>Holiday</option>
                            <option value="On Leave" ${row.status === "On Leave" ? "selected" : ""}>On Leave</option>
                        </select>
                    </td>
                    <td>
                        <input type="number" data-i="${i}" data-field="custom_duty_hours" data-name="${row.name}"
                            value="${row.custom_duty_hours || 0}" class="form-control duty-ot-input">
                    </td>
                    <td>
                        <input type="number" data-i="${i}" data-field="custom_overtime" data-name="${row.name}"
                            value="${row.custom_overtime || 0}" class="form-control duty-ot-input">
                    </td>
                    <td>
                        <input type="number" data-i="${i}" data-field="custom_less_duty_hour" data-name="${row.name}"
                            value="${ldh_val}" class="form-control duty-ot-input ldh-input" readonly>
                    </td>
                    <td>
                        <input type="text" data-i="${i}" data-field="in_time" data-name="${row.name}"
                            value="${row.in_time || ''}" class="form-control time-input" readonly tabindex="-1">
                    </td>
                    <td>
                        <input type="text" data-i="${i}" data-field="out_time" data-name="${row.name}"
                            value="${row.out_time || ''}" class="form-control time-input" readonly tabindex="-1">
                    </td>
                    <td class="reason-cell reason-${row.reason_level || ""}" title="${frappe.utils.escape_html((row.absent_reason || "") + (row.reason_policy ? "\nPolicy: " + row.reason_policy : ""))}"><div class="reason-text">${frappe.utils.escape_html(row.absent_reason || "")}${row.reason_policy ? ` <span class="reason-policy">Policy: ${frappe.utils.escape_html(row.reason_policy)}</span>` : ""}</div></td>
                </tr>
            `;
        });

        html += `
            </tbody>
            <tfoot>
                <tr>
                    <th colspan="2" style="text-align:right">Present Days:</th>
                    <th class="ft-present">${total_present_days}</th>
                    <th style="text-align:right">Total:</th>
                    <th class="ft-duty">${exact(total_duty)}</th>
                    <th class="ft-ot">${exact(total_overtime)}</th>
                    <th class="ft-ldh">${exact(total_ldh)}</th>
                    <th colspan="3"></th>
                </tr>
            </tfoot>
            </table>
        `;

        $("#attendance-table").html(`<div class="attendance-table-wrapper">${html}</div>`);

        // ✅ .off() prevents duplicate handlers on every Load Data click
        $("#attendance-table").off("change").on("change", "input, select", function() {
            const i       = parseInt($(this).data("i"));
            const field   = $(this).data("field");
            const rowName = $(this).data("name");
            const inputEl = $(this);
            const newVal  = inputEl.val();

            tableData[i][field] = newVal;

            // ✅ Half Day: force duty hours = 0.5, overtime = 0
            if (field === "status" && newVal === "Half Day") {
                tableData[i]["custom_duty_hours"] = 0.5;
                tableData[i]["custom_overtime"]   = 0;
                $(`tr[data-name="${rowName}"] input[data-field="custom_duty_hours"]`).val(0.5);
                $(`tr[data-name="${rowName}"] input[data-field="custom_overtime"]`).val(0);
            }

            if (field === "custom_overtime") {
                checkOvertimeAllowed(tableData[i], inputEl);
            }

            // ✅ Duty hours change hone par LDH live update karo
            if (field === "custom_duty_hours" || (field === "status" && newVal === "Half Day")) {
                const new_ldh = calcLDH(tableData[i]["custom_duty_hours"]);
                tableData[i]["custom_less_duty_hour"] = new_ldh;
                $(`tr[data-name="${rowName}"] input[data-field="custom_less_duty_hour"]`).val(new_ldh);
            }

            evaluateDirty(rowName, i);

            const $row = $(`tr[data-name="${rowName}"]`);
            if (dirtyRows.has(rowName)) {
                $row.addClass("row-dirty");
            } else {
                $row.removeClass("row-dirty");
            }

            // ✅ Footer live update
            let total_duty         = 0;
            let total_overtime     = 0;
            let total_ldh          = 0;
            let total_present_days = 0;

            tableData.forEach(row => {
                total_duty         += parseFloat(row.custom_duty_hours)     || 0;
                total_overtime     += parseFloat(row.custom_overtime)       || 0;
                total_ldh          += parseFloat(row.custom_less_duty_hour) || 0;
                total_present_days += getPresentDayValue(row.status);
            });

            $("tfoot th.ft-duty").text(exact(total_duty));
            $("tfoot th.ft-ot").text(exact(total_overtime));
            $("tfoot th.ft-ldh").text(exact(total_ldh));
            $("tfoot th.ft-present").text(total_present_days);

            if (field === "status") {
                inputEl
                    .removeClass("status-present status-absent status-half status-rest status-holiday status-leave")
                    .addClass(getStatusClass(newVal));
            }
        });
    }

    $("#save-changes").click(() => {
        if (tableData.length === 0) {
            frappe.msgprint("No data loaded.");
            return;
        }

        const changedRows = tableData.filter(row => dirtyRows.has(row.name));

        if (changedRows.length === 0) {
            frappe.msgprint("No changes detected.");
            return;
        }

        frappe.call({
            method: "attendance_correction.attendance_correction.page.attendance_correctio.attendance_correctio.update_attendance",
            args: { data: JSON.stringify(changedRows) },
            callback: function(r) {
                frappe.msgprint(r.message || "Attendance Updated Successfully");

                changedRows.forEach(row => {
                    originalData[row.name] = {
                        status:                row.status                || "",
                        custom_duty_hours:     row.custom_duty_hours     || 0,
                        custom_overtime:       row.custom_overtime       || 0,
                        custom_less_duty_hour: row.custom_less_duty_hour || 0,
                        in_time:               row.in_time               || "",
                        out_time:              row.out_time              || ""
                    };
                    dirtyRows.delete(row.name);
                    $(`tr[data-name="${row.name}"]`).removeClass("row-dirty");
                });
            }
        });
    });

    // Ctrl+S to save
    $(window).off("keydown.attendance_save").on("keydown.attendance_save", function(e) {
        if (e.ctrlKey && e.key === "s") {
            e.preventDefault();
            e.stopPropagation();
            $("#save-changes").click();
        }
    });
};

$(`<style>
    .page-head-content {
        position: relative !important;
    }

    .attendance-correction-page .container {
        max-width: 100% !important;
    }
    .attendance-correction-page .page-head .container,
    .attendance-correction-page .container.page-body {
        padding-left: 24px;
        padding-right: 24px;
    }

    /* a clipping ancestor would stop the table header from sticking */
    .attendance-correction-page .layout-main-section.frappe-card {
        overflow: visible;
    }

    .attendance-filters {
        display: flex;
        flex-wrap: wrap;
        align-items: flex-end;
        gap: 16px;
        padding: 16px 20px;
        margin-bottom: 16px;
        background-color: var(--fg-color);
        border: 1px solid var(--border-color);
        border-radius: 10px;
    }
    .attendance-filters .filter-field {
        flex: 1 1 170px;
        max-width: 280px;
    }
    .attendance-filters .frappe-control,
    .attendance-filters .form-group {
        margin: 0;
    }
    .attendance-filters .help-box {
        display: none !important;
    }
    .attendance-filters label,
    .attendance-filters .control-label {
        display: block;
        margin-bottom: 4px;
        padding: 0;
        font-size: 12px;
        font-weight: 600;
        color: var(--text-muted);
    }
    .attendance-filters input.form-control {
        width: 100%;
        height: 34px;
        background-color: var(--control-bg);
    }
    .attendance-filters #load-data {
        height: 34px;
        padding: 0 28px;
        font-weight: 600;
    }

    #save-changes {
        margin: 4px 0 24px;
        padding: 8px 28px;
        font-weight: 600;
    }

    .attendance-table-wrapper {
        margin-bottom: 12px;
    }

    .attendance-table-wrapper .table {
        background-color: var(--fg-color) !important;
        color: var(--text-color) !important;
        table-layout: fixed;
        width: 100%;
        min-width: 1250px;
        margin-bottom: 0;
        border-collapse: separate;
        border-spacing: 0;
        border-width: 0 !important;
    }

    .attendance-table-wrapper .table td,
    .attendance-table-wrapper .table th {
        background-color: var(--fg-color) !important;
        color: var(--text-color) !important;
        border-color: var(--border-color) !important;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        text-align: center !important;
        vertical-align: middle !important;
        font-size: 13.5px !important;
        height: 50px;
        padding: 6px 10px !important;
        border-width: 0 1px 1px 0 !important;
        border-style: solid !important;
    }

    .attendance-table-wrapper .table tr > :first-child {
        border-left-width: 1px !important;
    }

    /* the page scrolls; header stays below the title bar and totals at the screen bottom */
    .attendance-table-wrapper .table thead th {
        position: sticky;
        top: calc(var(--navbar-height) + var(--page-head-height));
        z-index: 2;
        border-top-width: 1px !important;
        height: 44px;
        font-weight: 700 !important;
        font-size: 12px !important;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        background-color: var(--subtle-fg) !important;
    }

    .attendance-table-wrapper .table tfoot th {
        position: sticky;
        bottom: 0;
        z-index: 2;
        height: 46px;
        font-size: 14px !important;
    }

    .attendance-table-wrapper .table thead tr > :first-child { border-top-left-radius: 10px; }
    .attendance-table-wrapper .table thead tr > :last-child  { border-top-right-radius: 10px; }
    .attendance-table-wrapper .table tfoot tr > :first-child { border-bottom-left-radius: 10px; }
    .attendance-table-wrapper .table tfoot tr > :last-child  { border-bottom-right-radius: 10px; }

    /* narrow screens only: sideways scroll (never vertical), so the header cannot stick */
    @media (max-width: 1320px) {
        .attendance-table-wrapper {
            overflow-x: auto;
        }
        .attendance-table-wrapper .table thead th {
            position: static;
        }
    }

    .attendance-table-wrapper .table td.date-cell {
        line-height: 1.25;
    }
    .attendance-table-wrapper .day-name {
        font-size: 11px;
        color: var(--text-muted);
    }

    /* compact inputs and status */
    .attendance-table-wrapper input.form-control,
    .attendance-table-wrapper select.status-select {
        font-size: 13px !important;
        height: 32px !important;
        width: 100% !important;
        padding: 4px 6px !important;
        border-radius: 8px !important;
    }

    .attendance-table-wrapper .table tbody tr:nth-child(even) td {
        background-color: var(--subtle-fg) !important;
    }

    /* Dirty row highlight */
    .attendance-table-wrapper .table tbody tr.row-dirty td {
        background-color: #cce5ff !important;
    }
    .attendance-table-wrapper .table tbody tr.row-dirty td:first-child {
        box-shadow: inset 3px 0 0 #0056b3;
    }

    /* Status select colors */
    .attendance-table-wrapper select.status-present {
        background-color: #d4edda !important;
        color: #155724 !important;
        font-weight: bold !important;
        -webkit-appearance: none;
        appearance: none;
        margin: 0 auto !important;
        display: block !important;
        text-align: center !important;
    }

    .attendance-table-wrapper select.status-absent {
        background-color: #f8d7da !important;
        color: #ea0920 !important;
        font-weight: bold !important;
        -webkit-appearance: none;
        appearance: none;
        margin: 0 auto !important;
        display: block !important;
        text-align: center !important;
    }

    .attendance-table-wrapper select.status-half {
        background-color: #fff1c1 !important;
        color: #9a6b00 !important;
        font-weight: bold !important;
        -webkit-appearance: none;
        appearance: none;
        margin: 0 auto !important;
        display: block !important;
        text-align: center !important;
    }

    .attendance-table-wrapper select.status-rest {
        background-color: #e0f0ff !important;
        color: #004b87 !important;
        font-weight: bold !important;
        -webkit-appearance: none;
        appearance: none;
        margin: 0 auto !important;
        display: block !important;
        text-align: center !important;
    }

    .attendance-table-wrapper select.status-holiday {
        background-color: #e8d9ff !important;
        color: #5b2c83 !important;
        font-weight: bold !important;
        -webkit-appearance: none;
        appearance: none;
        margin: 0 auto !important;
        display: block !important;
        text-align: center !important;
    }

    .attendance-table-wrapper select.status-leave {
        background-color: #ffe5d0 !important;
        color: #b45309 !important;
        font-weight: bold !important;
        -webkit-appearance: none;
        appearance: none;
        margin: 0 auto !important;
        display: block !important;
        text-align: center !important;
    }

    /* Narrow inputs for duty/overtime columns */
    .attendance-table-wrapper input.duty-ot-input {
        background-color: var(--control-bg) !important;
        color: var(--text-color) !important;
        border: 1px solid var(--border-color) !important;
        width: 100% !important;
        margin: 0 auto !important;
        display: block !important;
        text-align: center !important;
    }

    .attendance-table-wrapper input.form-control {
        background-color: var(--control-bg) !important;
        color: var(--text-color) !important;
        border: 1px solid var(--border-color) !important;
    }

    /* LDH read-only input style */
    .attendance-table-wrapper input.form-control.ldh-input {
        background-color: var(--subtle-accent, var(--control-bg)) !important;
        color: var(--text-muted) !important;
        border: 1px solid var(--border-color) !important;
        cursor: not-allowed !important;
    }

    /* Wider inputs for in/out time columns */
    .attendance-table-wrapper input.form-control.time-input {
        background-color: var(--control-bg) !important;
        cursor: not-allowed !important;
        color: var(--text-color) !important;
        border: 1px solid var(--border-color) !important;
        width: 100% !important;
        margin: 0 auto !important;
        display: block !important;
        text-align: center !important;
    }

    /* Reason column (all rows, read-only) */
    .attendance-table-wrapper .table td.reason-cell {
        white-space: normal !important;
        text-align: left !important;
        font-size: 12.5px !important;
        line-height: 18px;
        color: var(--text-muted) !important;
    }
    .attendance-table-wrapper .table td.reason-bad  { color: #b02a37 !important; font-weight: 600; }
    .attendance-table-wrapper .table td.reason-warn { color: #9a5b00 !important; }
    .attendance-table-wrapper .table td.reason-info { color: #1f5fa8 !important; }
    .attendance-table-wrapper .table td.reason-ok   { color: #2e7d32 !important; }
    .attendance-table-wrapper .table td.reason-cell .reason-policy {
        font-size: 11px;
        font-weight: 400;
        font-style: italic;
        color: var(--text-muted);
    }

    .attendance-table-wrapper .table tfoot th {
        background-color: #2a4f8f !important;
        color: #ffffff !important;
    }

    /* Dark theme: row highlight and status colours */
    [data-theme="dark"] .attendance-table-wrapper .table tbody tr.row-dirty td {
        background-color: #1e3a5f !important;
    }
    [data-theme="dark"] .attendance-table-wrapper .table td.reason-bad  { color: #ff9aa4 !important; }
    [data-theme="dark"] .attendance-table-wrapper .table td.reason-warn { color: #ffd966 !important; }
    [data-theme="dark"] .attendance-table-wrapper .table td.reason-info { color: #9fd3ff !important; }
    [data-theme="dark"] .attendance-table-wrapper .table td.reason-ok   { color: #8fe3a8 !important; }
    [data-theme="dark"] .attendance-table-wrapper select.status-present {
        background-color: #173d27 !important;
        color: #8fe3a8 !important;
    }
    [data-theme="dark"] .attendance-table-wrapper select.status-absent {
        background-color: #4a1c22 !important;
        color: #ff9aa4 !important;
    }
    [data-theme="dark"] .attendance-table-wrapper select.status-half {
        background-color: #453708 !important;
        color: #ffd966 !important;
    }
    [data-theme="dark"] .attendance-table-wrapper select.status-rest {
        background-color: #12344d !important;
        color: #9fd3ff !important;
    }
    [data-theme="dark"] .attendance-table-wrapper select.status-holiday {
        background-color: #33224d !important;
        color: #d4b8ff !important;
    }
    [data-theme="dark"] .attendance-table-wrapper select.status-leave {
        background-color: #4a2c12 !important;
        color: #ffbf8a !important;
    }
</style>`).appendTo("head");