frappe.pages['attendance_correctio'].on_page_load = function(wrapper) {
    let page = frappe.ui.make_app_page({
        parent: wrapper,
        title: 'Attendance Correction Tool',
        single_column: true
    });

    page.body.html(`
        <div class="form-inline" style="gap:10px; display:flex; flex-wrap:wrap; align-items:center; margin-bottom:10px;">
            <div class="form-group">
                <label style="margin-right:5px;">Employee</label>
                <input type="text" class="form-control" id="employee" style="width:150px;">
            </div>

            <div class="form-group" id="department-wrapper">
                <!-- Department Link field will be injected here -->
            </div>

            <div class="form-group">
                <label style="margin-right:5px;">From Date</label>
                <input type="date" class="form-control" id="from_date" style="width:140px;">
            </div>

            <div class="form-group">
                <label style="margin-right:5px;">To Date</label>
                <input type="date" class="form-control" id="to_date" style="width:140px;">
            </div>

            <button class="btn btn-primary" id="load-data" style="margin-left:5px;">Load Data</button>
        </div>

        <hr>

        <div id="attendance-table"></div>

        <button class="btn btn-success" id="save-changes">Save Changes</button>
    `);

    // Department Link Field
    let department_field = frappe.ui.form.make_control({
        parent: page.body.find("#department-wrapper"),
        df: {
            fieldtype: "Link",
            options: "Department",
            label: "Department :",
            fieldname: "department",
            placeholder: "Select Department"
        },
        render_input: true
    });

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

        frappe.call({
            method: "attendance_correction.attendance_correction.page.attendance_correctio.attendance_correctio.get_attendance_records",
            args: { employee: emp, department: department, shift: shift, from_date: from_date, to_date: to_date },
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
                        <th style="width:90px;">Employee</th>
                        <th style="width:170px;">Name</th>
                        <th style="width:100px;">Date</th>
                        <th style="width:145px;">Status</th>
                        <th style="width:185px;">Duty Hrs</th>
                        <th style="width:185px;">OT Hrs</th>
                        <th style="width:185px;">LDH</th>
                        <th style="width:190px;">In Time</th>
                        <th style="width:190px;">Out Time</th>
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
                    <td>${row.employee_name}</td>
                    <td>${row.attendance_date}</td>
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
                </tr>
            `;
        });

        html += `
            </tbody>
            <tfoot>
                <tr>
                    <th colspan="2" style="text-align:right">Present Days:</th>
                    <th>${total_present_days}</th>
                    <th style="text-align:right">Total Duty Hrs:</th>
                    <th>${exact(total_duty)}</th>
                    <th style="text-align:right">OT Hrs:</th>
                    <th>${exact(total_overtime)}</th>
                    <th style="text-align:right">LDH:</th>
                    <th>${exact(total_ldh)}</th>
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

            $("tfoot tr th:nth-child(5)").text(exact(total_duty));
            $("tfoot tr th:nth-child(7)").text(exact(total_overtime));
            $("tfoot tr th:nth-child(9)").text(exact(total_ldh));
            $("tfoot tr th:nth-child(3)").text(total_present_days);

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

    .attendance-table-wrapper .table {
        background-color: var(--fg-color) !important;
        color: var(--text-color) !important;
        table-layout: fixed;
        width: 100%;
        min-width: 1440px;
    }

    .attendance-table-wrapper {
        overflow-x: auto;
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
    }

    .attendance-table-wrapper .table tbody tr:nth-child(even) td {
        background-color: var(--subtle-fg) !important;
    }

    /* Dirty row highlight */
    .attendance-table-wrapper .table tbody tr.row-dirty td {
        background-color: #cce5ff !important;
        border-left: 3px solid #0056b3 !important;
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
        padding: 4px 5px !important;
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
        padding: 4px 5px !important;
        margin: 0 auto !important;
        display: block !important;
        text-align: center !important;
    }

    .attendance-table-wrapper .table tfoot th {
        background-color: #2a4f8f !important;
        color: #ffffff !important;
    }

    /* Dark theme: row highlight and status colours */
    [data-theme="dark"] .attendance-table-wrapper .table tbody tr.row-dirty td {
        background-color: #1e3a5f !important;
        border-left-color: #4a90e2 !important;
    }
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