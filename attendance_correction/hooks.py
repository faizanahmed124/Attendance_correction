app_name = "attendance_correction"
app_title = "Attendance Correction"
app_publisher = "Faizan"
app_description = "Attendance Correction"
app_email = "Faizanahmed1295@gmail.com"
app_license = "mit"

# Apps
# ------------------

# on_login = [
#     "attendance_correction.attendance_correction.security.ip_block.check_ip_on_login"
# ]

fixtures = [
    {
        "doctype": "Custom Field",
        "filters": [["fieldname", "like", "custom_%"]]
    }
]
# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "attendance_correction",
# 		"logo": "/assets/attendance_correction/logo.png",
# 		"title": "Attendance Correction",
# 		"route": "/attendance_correction",
# 		"has_permission": "attendance_correction.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/attendance_correction/css/attendance_correction.css"
# app_include_js = "/assets/attendance_correction/js/attendance_correction.js"
app_include_js = "attendance_lock.bundle.js"

# include js, css files in header of web template
# web_include_css = "/assets/attendance_correction/css/attendance_correction.css"
# web_include_js = "/assets/attendance_correction/js/attendance_correction.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "attendance_correction/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
doctype_list_js = {
	"Employee Checkin": "public/js/employee_checkin_list.js",
	"Activity Log": "public/js/activity_log_list.js",
}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "attendance_correction/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "attendance_correction.utils.jinja_methods",
# 	"filters": "attendance_correction.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "attendance_correction.install.before_install"
# after_install = "attendance_correction.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "attendance_correction.uninstall.before_uninstall"
# after_uninstall = "attendance_correction.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "attendance_correction.utils.before_app_install"
# after_app_install = "attendance_correction.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "attendance_correction.utils.before_app_uninstall"
# after_app_uninstall = "attendance_correction.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "attendance_correction.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

doctype_js = {
	"Leave Encashment": "public/js/leave_encashment.js"
}

override_doctype_class = {
	"Leave Encashment": "attendance_correction.attendance_correction.overrides.leave_encashment.CustomLeaveEncashment",
	"Attendance": "attendance_correction.attendance_correction.overrides.attendance.CustomAttendance",
}

# Document Events
# ---------------
# Hook on document methods and events

_sync = "attendance_correction.attendance_correction.overrides.leave_encashment.sync_on_leave_change"

# Draft Leave Encashments follow Leave Allocation / Leave Application changes
_auto_create = "attendance_correction.attendance_correction.overrides.leave_encashment.auto_create_encashment"

doc_events = {
	"Leave Allocation": {
		"on_submit": [_sync, _auto_create],
		"on_update_after_submit": _sync,
		"on_cancel": _sync,
	},
	"Leave Application": {"on_submit": _sync, "on_cancel": _sync},
	"Activity Log": {"before_insert": "attendance_correction.attendance_correction.security.login_flag.flag_login"},
	"Employee Checkin": {
		"after_insert": "attendance_correction.attendance_correction.overrides.attendance_duplication.on_checkin",
		"on_update": "attendance_correction.attendance_correction.overrides.attendance_duplication.on_checkin",
	},
	"Attendance": {
		"before_insert": "attendance_correction.attendance_correction.doctype.attendance_check.attendance_check.fill_checked_by",
		"before_validate": "attendance_correction.attendance_correction.overrides.attendance_duplication.remove_absent_before_other_status"
	},
}

after_migrate = [
	"attendance_correction.attendance_correction.security.login_flag.ensure_field",
	"attendance_correction.attendance_correction.overrides.attendance_duplication.after_migrate",
	# "Payroll User" role for the Duplicate Attendance Tool
	"attendance_correction.attendance_correction.page.duplicate_attendance_tool.duplicate_attendance_tool.ensure_role",
]

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# Nightly check that draft Leave Encashment days / amounts match leave balances
scheduler_events = {
	"cron": {
		"1 0 * * *": [
			"attendance_correction.attendance_correction.overrides.leave_encashment_sync.reconcile_draft_encashments"
		],
		"*/15 * * * *": [
			"attendance_correction.attendance_correction.overrides.attendance_duplication.process_open_sessions",
			"attendance_correction.attendance_correction.overrides.link_skipped_logs.link_recent",
		],
		"5 0 * * *": [
			"attendance_correction.attendance_correction.overrides.attendance_duplication.remove_duplicate_attendance"
		],
	}
}

# scheduler_events = {
# 	"all": [
# 		"attendance_correction.tasks.all"
# 	],
# 	"daily": [
# 		"attendance_correction.tasks.daily"
# 	],
# 	"hourly": [
# 		"attendance_correction.tasks.hourly"
# 	],
# 	"weekly": [
# 		"attendance_correction.tasks.weekly"
# 	],
# 	"monthly": [
# 		"attendance_correction.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "attendance_correction.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "attendance_correction.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other frappe apps
# override_doctype_dashboards = {
# 	"Task": "attendance_correction.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["attendance_correction.utils.before_request"]
# after_request = ["attendance_correction.utils.after_request"]

# Job Events
# ----------
# before_job = ["attendance_correction.utils.before_job"]
# after_job = ["attendance_correction.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"attendance_correction.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }


# on_login = [
#     "attendance_correction.attendance_correction.security.ip_block.check_ip_on_login"
# ]
