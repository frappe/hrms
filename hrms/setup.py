import os
from collections import defaultdict

import frappe
from frappe import N_ as _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.desk.page.setup_wizard.setup_wizard import make_records
from frappe.permissions import add_permission, update_permission_property

from hrms.hr.doctype.appointment_letter_template.appointment_letter_template import create_default_template
from hrms.hr.doctype.interview_type.interview_type import create_default_types
from hrms.overrides.company import delete_company_fixtures
from hrms.subscription_utils import is_new_hr_site, set_hrms_as_default_app


def after_install():
	create_custom_fields(get_custom_fields(), ignore_validate=True)
	rename_employee_details_tab()
	set_employee_form_layout()
	create_salary_slip_loan_fields()
	make_fixtures()
	set_default_salary_slip_print_format()
	create_default_template()
	setup_notifications()
	update_hr_defaults()
	add_non_standard_user_types()
	set_single_defaults()
	setup_repost_defaults()
	create_default_role_profiles()
	create_default_boarding_template()
	setup_preboarding_candidate()
	create_default_types()
	setup_email_template_scopes()
	create_hiring_email_templates()
	set_hiring_email_template_defaults()
	run_post_install_patches()
	add_default_hr_permissions()
	restrict_employee_ctc()
	show_employee_name_in_links()

	if is_new_hr_site():
		set_hrms_as_default_app()


def set_default_salary_slip_print_format():
	if frappe.get_meta("Salary Slip").default_print_format or frappe.db.exists(
		"Property Setter", {"doc_type": "Salary Slip", "property": "default_print_format"}
	):
		return

	if not frappe.db.exists(
		"Print Format", {"name": "Salary Slip Classic", "doc_type": "Salary Slip", "disabled": 0}
	):
		return

	frappe.make_property_setter(
		{
			"doctype_or_field": "DocType",
			"doctype": "Salary Slip",
			"property": "default_print_format",
			"property_type": "Data",
			"value": "Salary Slip Classic",
		}
	)


def before_uninstall():
	delete_custom_fields(get_custom_fields())
	delete_custom_fields(get_salary_slip_loan_fields())
	frappe.db.delete("Property Setter", EMPLOYEE_DETAILS_TAB_LABEL)
	for setter in get_employee_layout_setters():
		frappe.db.delete("Property Setter", setter)
	frappe.db.delete("Property Setter", EMPLOYEE_CTC_PERMLEVEL)
	# a choice the site made in Customize Form is not system generated, so it stays
	frappe.db.delete("Property Setter", {**EMPLOYEE_NAME_IN_LINKS, "is_system_generated": 1})
	delete_company_fixtures()


def before_disable():
	"""Hide the customizations of this app. The site calls this while the app is still active."""
	from frappe.custom import hide_customizations

	hide_customizations(get_customizations())


def after_enable():
	"""Show the customizations of this app again. The site calls this after the app is active."""
	from frappe.custom import unhide_customizations

	unhide_customizations(get_customizations())


EMPLOYEE_DETAILS_TAB_LABEL = {"doc_type": "Employee", "field_name": "basic_details_tab", "property": "label"}


def rename_employee_details_tab():
	"""The first tab is also labelled Overview, so it is renamed to Details."""
	make_property_setter(
		"Employee", "basic_details_tab", "label", "Details", "Data", validate_fields_for_doctype=False
	)


# The Employee form, grouped as the profile shows it. Only the layout changes: these ERPNext tabs
# become sections, each moved with its fields to the end of the tab it is grouped under.
EMPLOYEE_TABS_TO_SECTIONS = {
	"personal_details": "contact_details",
	"employment_details": "attendance_and_leave_details",
	"profile_tab": "attendance_and_leave_details",
}
EMPLOYEE_TAB_LABELS = {
	"contact_details": "Personal",
	"attendance_and_leave_details": "Employment",
	"salary_information": "Payroll",
	# ERPNext labels it Profile, the same as the profile tab this app adds
	"profile_tab": "Background",
}


def set_employee_form_layout():
	"""Group the Employee form into Personal, Employment and Payroll.

	A site that arranged the form itself in Customize Form keeps its order. Those property setters
	are not system generated, and the ones made here are, so disabling the app leaves the site's own.
	"""
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	def make(fieldname, property, value, property_type="Data"):
		make_property_setter(
			"Employee", fieldname, property, value, property_type, validate_fields_for_doctype=False
		)

	make("profile_tab", "label", EMPLOYEE_TAB_LABELS["profile_tab"])
	if frappe.db.exists(
		"Property Setter", {"doc_type": "Employee", "property": "field_order", "is_system_generated": 0}
	):
		return

	make_property_setter(
		"Employee", None, "field_order", frappe.as_json(get_employee_field_order()), "Data", for_doctype=True
	)
	for fieldname in EMPLOYEE_TABS_TO_SECTIONS:
		make(fieldname, "fieldtype", "Section Break")
		make(fieldname, "collapsible", "0", "Check")
	for fieldname, label in EMPLOYEE_TAB_LABELS.items():
		make(fieldname, "label", label)


def get_employee_field_order() -> list[str]:
	"""ERPNext's own fields in the grouped order. The custom fields follow their insert_after, and
	a field ERPNext adds later follows the field before it."""
	fields = frappe.get_doc("DocType", "Employee").fields
	order = [field.fieldname for field in fields]
	tab_breaks = {field.fieldname for field in fields if field.fieldtype == "Tab Break"}
	kept_tabs = tab_breaks - set(EMPLOYEE_TABS_TO_SECTIONS)

	def up_to_next(start: str, tabs: set[str]) -> list[str]:
		end = order.index(start) + 1
		while end < len(order) and order[end] not in tabs:
			end += 1
		return order[order.index(start) : end]

	for section, tab in EMPLOYEE_TABS_TO_SECTIONS.items():
		moved = up_to_next(section, tab_breaks)
		for fieldname in moved:
			order.remove(fieldname)
		position = order.index(up_to_next(tab, kept_tabs)[-1]) + 1
		order[position:position] = moved

	return order


def get_employee_layout_setters() -> list[dict]:
	setters = [{"doc_type": "Employee", "property": "field_order", "is_system_generated": 1}]
	for fieldname in EMPLOYEE_TABS_TO_SECTIONS:
		for property in ("fieldtype", "collapsible"):
			setters.append(
				{
					"doc_type": "Employee",
					"field_name": fieldname,
					"property": property,
					"is_system_generated": 1,
				}
			)
	for fieldname in EMPLOYEE_TAB_LABELS:
		setters.append(
			{"doc_type": "Employee", "field_name": fieldname, "property": "label", "is_system_generated": 1}
		)
	return setters


EMPLOYEE_CTC_PERMLEVEL = {"doc_type": "Employee", "field_name": "ctc", "property": "permlevel"}

# at permission level 1, CTC is hidden from other roles that can open an Employee, like a custom manager role;
# the Employee role sees only their own record
CTC_ROLE_PERMISSIONS = {
	"HR Manager": {"write": 1},
	"HR User": {"write": 1},
	"Employee": {},
}


def restrict_employee_ctc():
	make_property_setter("Employee", "ctc", "permlevel", 1, "Int", validate_fields_for_doctype=False)

	for role, ptypes in CTC_ROLE_PERMISSIONS.items():
		if not frappe.db.exists("Custom DocPerm", {"parent": "Employee", "role": role, "permlevel": 1}):
			add_permission("Employee", role, permlevel=1)

		for ptype, value in ptypes.items():
			update_permission_property("Employee", role, permlevel=1, ptype=ptype, value=value)


EMPLOYEE_NAME_IN_LINKS = {"doc_type": "Employee", "property": "show_title_field_in_link"}


def show_employee_name_in_links():
	"""Show the employee's name instead of the ID wherever an Employee is linked.
	A site that already set this either way keeps its choice."""
	if frappe.db.exists("Property Setter", EMPLOYEE_NAME_IN_LINKS):
		return

	make_property_setter(
		"Employee",
		None,
		"show_title_field_in_link",
		1,
		"Check",
		for_doctype=True,
	)


def get_regional_custom_fields():
	"""Return the custom fields that the country of each company adds.

	A country with no regional module, or with no function for these fields, adds nothing.
	"""
	sources = []
	for country in frappe.get_all("Company", pluck="country", distinct=True):
		try:
			getter = frappe.get_attr(f"hrms.regional.{frappe.scrub(country)}.setup.get_custom_fields")
		except (ImportError, AttributeError):
			continue
		sources.append(getter())

	return sources


def get_customizations():
	field_sources = [get_custom_fields(), *get_regional_custom_fields()]
	if "lending" in frappe.get_installed_apps():
		field_sources.append(get_salary_slip_loan_fields())

	fieldnames = defaultdict(list)
	for custom_fields in field_sources:
		for doctype, fields in custom_fields.items():
			fieldnames[doctype].extend(field["fieldname"] for field in fields)

	return {
		"Custom Field": [
			{"dt": doctype, "fieldname": ("in", fields)} for doctype, fields in fieldnames.items()
		],
		"Property Setter": [
			{"doc_type": "Salary Slip", "field_name": "rounded_total", "property": "hidden"},
			{"doc_type": "Salary Slip", "field_name": "rounded_total", "property": "print_hide"},
			EMPLOYEE_DETAILS_TAB_LABEL,
			*get_employee_layout_setters(),
			EMPLOYEE_CTC_PERMLEVEL,
			EMPLOYEE_NAME_IN_LINKS,
		],
		"Custom DocPerm": [
			{"parent": doctype, "role": role}
			for role, permissions in HR_ROLE_PERMISSIONS.items()
			for doctype in permissions
		],
	}


def after_app_install(app_name):
	"""Set up loan integration with payroll"""
	if app_name != "lending":
		return

	print("Updating payroll setup for loans")
	create_custom_fields(get_salary_slip_loan_fields(), ignore_validate=True)
	add_lending_docperms_to_ess()


def before_app_uninstall(app_name):
	"""Clean up loan integration with payroll"""
	if app_name != "lending":
		return

	print("Updating payroll setup for loans")
	delete_custom_fields(get_salary_slip_loan_fields())
	remove_lending_docperms_from_ess()


def get_custom_fields():
	"""HR specific custom fields that need to be added to the masters in ERPNext"""
	return {
		"Company": [
			{
				"fieldname": "hr_and_payroll_tab",
				"fieldtype": "Tab Break",
				"label": _("HR & Payroll"),
				"insert_after": "purchase_expense_contra_account",
			},
			{
				"fieldname": "hr_settings_section",
				"fieldtype": "Section Break",
				"label": _("HR & Payroll Settings"),
				"insert_after": "hr_and_payroll_tab",
			},
			{
				"depends_on": "eval:!doc.__islocal",
				"fieldname": "default_expense_claim_payable_account",
				"fieldtype": "Link",
				"ignore_user_permissions": 1,
				"label": _("Default Expense Claim Payable Account"),
				"no_copy": 1,
				"options": "Account",
				"insert_after": "hr_settings_section",
			},
			{
				"fieldname": "default_employee_advance_account",
				"fieldtype": "Link",
				"ignore_user_permissions": 1,
				"label": _("Default Employee Advance Account"),
				"no_copy": 1,
				"options": "Account",
				"insert_after": "default_expense_claim_payable_account",
			},
			{
				"fieldname": "column_break_10",
				"fieldtype": "Column Break",
				"insert_after": "default_employee_advance_account",
			},
			{
				"depends_on": "eval:!doc.__islocal",
				"fieldname": "default_payroll_payable_account",
				"fieldtype": "Link",
				"ignore_user_permissions": 1,
				"label": _("Default Payroll Payable Account"),
				"no_copy": 1,
				"options": "Account",
				"insert_after": "column_break_10",
			},
		],
		"Department": [
			{
				"fieldname": "section_break_4",
				"fieldtype": "Section Break",
				"insert_after": "disabled",
			},
			{
				"fieldname": "payroll_cost_center",
				"fieldtype": "Link",
				"label": _("Payroll Cost Center"),
				"options": "Cost Center",
				"insert_after": "section_break_4",
			},
			{
				"fieldname": "column_break_9",
				"fieldtype": "Column Break",
				"insert_after": "payroll_cost_center",
			},
			{
				"description": _("Days for which Holidays are blocked for this department."),
				"fieldname": "leave_block_list",
				"fieldtype": "Link",
				"in_list_view": 1,
				"label": _("Leave Block List"),
				"options": "Leave Block List",
				"insert_after": "column_break_9",
			},
			{
				"description": _("The first Approver in the list will be set as the default Approver."),
				"fieldname": "approvers",
				"fieldtype": "Section Break",
				"label": _("Approvers"),
				"insert_after": "leave_block_list",
			},
			{
				"fieldname": "shift_request_approver",
				"fieldtype": "Table",
				"label": _("Shift Request Approver"),
				"options": "Department Approver",
				"insert_after": "approvers",
			},
			{
				"fieldname": "leave_approvers",
				"fieldtype": "Table",
				"label": _("Leave Approver"),
				"options": "Department Approver",
				"insert_after": "shift_request_approver",
			},
			{
				"fieldname": "expense_approvers",
				"fieldtype": "Table",
				"label": _("Expense Approver"),
				"options": "Department Approver",
				"insert_after": "leave_approvers",
			},
		],
		"Designation": [
			{
				"fieldname": "appraisal_template",
				"fieldtype": "Link",
				"label": _("Appraisal Template"),
				"options": "Appraisal Template",
				"insert_after": "description",
				"allow_in_quick_entry": 1,
			},
			{
				"fieldname": "required_skills_section",
				"fieldtype": "Section Break",
				"label": _("Required Skills"),
				"insert_after": "appraisal_template",
			},
			{
				"fieldname": "skills",
				"fieldtype": "Table",
				"label": _("Skills"),
				"options": "Designation Skill",
				"insert_after": "required_skills_section",
			},
		],
		"Employee": [
			# no insert_after, so the profile is the first tab
			{
				"fieldname": "profile",
				"fieldtype": "Tab Break",
				"label": _("Profile"),
			},
			{
				"fieldname": "employee_profile",
				"fieldtype": "Vue Component",
				"options": "hrms.employee_profile",
				"label": _("Profile"),
				"insert_after": "profile",
				"depends_on": "eval:!doc.__islocal",
			},
			# what the employee writes about themselves, shown and edited in the profile above
			{
				"fieldname": "profile_sections",
				"fieldtype": "Table",
				"options": "Employee Profile Section",
				"label": _("Profile Sections"),
				"insert_after": "employee_profile",
				"hidden": 1,
			},
			{
				"fieldname": "overview_tab",
				"fieldtype": "Tab Break",
				"label": _("Overview"),
				"insert_after": "profile_sections",
			},
			# The employee uploads these from their profile, and HR verifies them here. Before Passport
			# Details: after a tab's last field, a custom section would land in the next tab.
			{
				"fieldname": "documents_section",
				"fieldtype": "Section Break",
				"label": _("Documents"),
				"insert_after": "health_insurance_no",
			},
			{
				"fieldname": "documents",
				"fieldtype": "Table",
				"options": "Employee Document",
				"label": _("Documents"),
				"insert_after": "documents_section",
			},
			{
				"fieldname": "overview_html",
				"fieldtype": "HTML",
				"label": _("Overview HTML"),
				"insert_after": "overview_tab",
				"depends_on": "eval:!doc.__islocal",
			},
			{
				"fieldname": "employment_type",
				"fieldtype": "Link",
				"ignore_user_permissions": 1,
				"label": _("Employment Type"),
				"options": "Employment Type",
				"insert_after": "department",
				"in_list_view": 1,
			},
			{
				"fieldname": "job_applicant",
				"fieldtype": "Link",
				"label": _("Job Applicant"),
				"options": "Job Applicant",
				"insert_after": "employment_details",
				"depends_on": "eval:doc.job_applicant",
				"read_only": 1,
			},
			{
				"fieldname": "job_offer",
				"fieldtype": "Link",
				"label": _("Job Offer"),
				"options": "Job Offer",
				"insert_after": "job_applicant",
				"depends_on": "eval:doc.job_offer",
				"read_only": 1,
			},
			{
				"fieldname": "grade",
				"fieldtype": "Link",
				"label": _("Grade"),
				"options": "Employee Grade",
				"insert_after": "branch",
			},
			{
				"fieldname": "default_shift",
				"fieldtype": "Link",
				"label": _("Default Shift"),
				"options": "Shift Type",
				"insert_after": "holiday_list",
			},
			{
				"collapsible": 1,
				"fieldname": "health_insurance_section",
				"fieldtype": "Section Break",
				"label": _("Health Insurance"),
				"insert_after": "health_details",
			},
			{
				"fieldname": "health_insurance_provider",
				"fieldtype": "Link",
				"label": _("Health Insurance Provider"),
				"options": "Employee Health Insurance",
				"insert_after": "health_insurance_section",
			},
			{
				"depends_on": "eval:doc.health_insurance_provider",
				"fieldname": "health_insurance_no",
				"fieldtype": "Data",
				"label": _("Health Insurance No"),
				"insert_after": "health_insurance_provider",
			},
			{
				"fieldname": "approvers_section",
				"fieldtype": "Section Break",
				"label": _("Approvers"),
				"insert_after": "default_shift",
			},
			{
				"fieldname": "expense_approver",
				"fieldtype": "Link",
				"label": _("Expense Approver"),
				"options": "User",
				"insert_after": "approvers_section",
				"ignore_user_permissions": 1,
			},
			{
				"fieldname": "leave_approver",
				"fieldtype": "Link",
				"label": _("Leave Approver"),
				"options": "User",
				"insert_after": "expense_approver",
				"ignore_user_permissions": 1,
			},
			{
				"fieldname": "column_break_45",
				"fieldtype": "Column Break",
				"insert_after": "leave_approver",
			},
			{
				"fieldname": "shift_request_approver",
				"fieldtype": "Link",
				"label": _("Shift Request Approver"),
				"options": "User",
				"insert_after": "column_break_45",
				"ignore_user_permissions": 1,
			},
			{
				"fieldname": "employee_advance_account",
				"fieldtype": "Link",
				"label": _("Employee Advance Account"),
				"options": "Account",
				"insert_after": "salary_mode",
			},
			{
				"fieldname": "salary_cb",
				"fieldtype": "Column Break",
				"insert_after": "employee_advance_account",
			},
			{
				"fetch_from": "department.payroll_cost_center",
				"fetch_if_empty": 1,
				"fieldname": "payroll_cost_center",
				"fieldtype": "Link",
				"label": _("Payroll Cost Center"),
				"options": "Cost Center",
				"insert_after": "salary_cb",
			},
		],
		"Project": [
			{
				"fieldname": "total_expense_claim",
				"fieldtype": "Currency",
				"label": _("Total Expense Claim (via Expense Claims)"),
				"read_only": 1,
				"insert_after": "total_costing_amount",
			},
		],
		"Task": [
			{
				"fieldname": "total_expense_claim",
				"fieldtype": "Currency",
				"label": _("Total Expense Claim (via Expense Claim)"),
				"options": "Company:company:default_currency",
				"read_only": 1,
				"insert_after": "total_costing_amount",
			},
		],
		"Timesheet": [
			{
				"fieldname": "salary_slip",
				"fieldtype": "Link",
				"label": _("Salary Slip"),
				"no_copy": 1,
				"options": "Salary Slip",
				"print_hide": 1,
				"read_only": 1,
				"insert_after": "column_break_3",
			},
		],
		"Terms and Conditions": [
			{
				"default": "1",
				"fieldname": "hr",
				"fieldtype": "Check",
				"label": _("HR"),
				"insert_after": "buying",
			},
		],
	}


def make_fixtures():
	records = [
		# expense claim type
		{"doctype": "Expense Claim Type", "name": _("Calls"), "expense_type": _("Calls")},
		{"doctype": "Expense Claim Type", "name": _("Food"), "expense_type": _("Food")},
		{"doctype": "Expense Claim Type", "name": _("Medical"), "expense_type": _("Medical")},
		{"doctype": "Expense Claim Type", "name": _("Others"), "expense_type": _("Others")},
		{"doctype": "Expense Claim Type", "name": _("Travel"), "expense_type": _("Travel")},
		# vehicle service item
		{"doctype": "Vehicle Service Item", "service_item": "Brake Oil"},
		{"doctype": "Vehicle Service Item", "service_item": "Brake Pad"},
		{"doctype": "Vehicle Service Item", "service_item": "Clutch Plate"},
		{"doctype": "Vehicle Service Item", "service_item": "Engine Oil"},
		{"doctype": "Vehicle Service Item", "service_item": "Oil Change"},
		{"doctype": "Vehicle Service Item", "service_item": "Wheels"},
		# leave type
		{
			"doctype": "Leave Type",
			"leave_type_name": _("Casual Leave"),
			"name": _("Casual Leave"),
			"allow_encashment": 1,
			"is_carry_forward": 1,
			"max_continuous_days_allowed": "3",
			"include_holiday": 1,
		},
		{
			"doctype": "Leave Type",
			"leave_type_name": _("Compensatory Off"),
			"name": _("Compensatory Off"),
			"allow_encashment": 0,
			"is_carry_forward": 0,
			"include_holiday": 1,
			"is_compensatory": 1,
		},
		{
			"doctype": "Leave Type",
			"leave_type_name": _("Sick Leave"),
			"name": _("Sick Leave"),
			"allow_encashment": 0,
			"is_carry_forward": 0,
			"include_holiday": 1,
		},
		{
			"doctype": "Leave Type",
			"leave_type_name": _("Privilege Leave"),
			"name": _("Privilege Leave"),
			"allow_encashment": 0,
			"is_carry_forward": 0,
			"include_holiday": 1,
		},
		{
			"doctype": "Leave Type",
			"leave_type_name": _("Leave Without Pay"),
			"name": _("Leave Without Pay"),
			"allow_encashment": 0,
			"is_carry_forward": 0,
			"is_lwp": 1,
			"include_holiday": 1,
		},
		# Employment Type
		{"doctype": "Employment Type", "employee_type_name": _("Full-time")},
		{"doctype": "Employment Type", "employee_type_name": _("Part-time")},
		{"doctype": "Employment Type", "employee_type_name": _("Probation")},
		{"doctype": "Employment Type", "employee_type_name": _("Contract")},
		{"doctype": "Employment Type", "employee_type_name": _("Commission")},
		{"doctype": "Employment Type", "employee_type_name": _("Piecework")},
		{"doctype": "Employment Type", "employee_type_name": _("Intern")},
		{"doctype": "Employment Type", "employee_type_name": _("Apprentice")},
		# Job Applicant Source
		{"doctype": "Job Applicant Source", "source_name": _("Website Listing")},
		{"doctype": "Job Applicant Source", "source_name": _("Walk In")},
		{"doctype": "Job Applicant Source", "source_name": _("Employee Referral")},
		{"doctype": "Job Applicant Source", "source_name": _("Campaign")},
		# Offer Term
		{"doctype": "Offer Term", "offer_term": _("Date of Joining")},
		{"doctype": "Offer Term", "offer_term": _("Annual Salary")},
		{"doctype": "Offer Term", "offer_term": _("Probationary Period")},
		{"doctype": "Offer Term", "offer_term": _("Employee Benefits")},
		{"doctype": "Offer Term", "offer_term": _("Working Hours")},
		{"doctype": "Offer Term", "offer_term": _("Stock Options")},
		{"doctype": "Offer Term", "offer_term": _("Department")},
		{"doctype": "Offer Term", "offer_term": _("Job Description")},
		{"doctype": "Offer Term", "offer_term": _("Responsibilities")},
		{"doctype": "Offer Term", "offer_term": _("Leaves per Year")},
		{"doctype": "Offer Term", "offer_term": _("Notice Period")},
		{"doctype": "Offer Term", "offer_term": _("Incentives")},
		# Email Account
		{"doctype": "Email Account", "email_id": "jobs@example.com", "append_to": "Job Applicant"},
	]

	make_records(records)


def setup_notifications():
	base_path = frappe.get_app_path("hrms", "hr", "doctype")

	# Leave Application
	response = frappe.read_file(
		os.path.join(base_path, "leave_application/leave_application_email_template.html")
	)
	records = [
		{
			"doctype": "Email Template",
			"name": _("Leave Application Notification"),
			"response": response,
			"subject": (
				'Leave Application {% if status == "Open" %}Pending Approval'
				"{% else %}{{ status }}{% endif %}: {{ name }}"
			),
			"owner": frappe.session.user,
		}
	]

	# Interview
	response = frappe.read_file(
		os.path.join(base_path, "interview/interview_reminder_notification_template.html")
	)
	records += [
		{
			"doctype": "Email Template",
			"name": _("Interview Reminder"),
			"response": response,
			"subject": _("Interview Reminder"),
			"owner": frappe.session.user,
		}
	]
	response = frappe.read_file(
		os.path.join(base_path, "interview/interview_feedback_reminder_template.html")
	)
	records += [
		{
			"doctype": "Email Template",
			"name": _("Interview Feedback Reminder"),
			"response": response,
			"subject": _("Interview Feedback Reminder"),
			"owner": frappe.session.user,
		}
	]

	# Exit Interview
	response = frappe.read_file(
		os.path.join(base_path, "exit_interview/exit_questionnaire_notification_template.html")
	)
	records += [
		{
			"doctype": "Email Template",
			"name": _("Exit Questionnaire Notification"),
			"response": response,
			"subject": _("Exit Questionnaire Notification"),
			"owner": frappe.session.user,
		}
	]

	make_records(records)


# the templates HRMS ships, and the DocType each one is written for
EMAIL_TEMPLATE_SCOPES = {
	"Leave Application Notification": "Leave Application",
	"Leave Approval Notification": "Leave Application",
	"Leave Status Notification": "Leave Application",
	"Exit Questionnaire Notification": "Employee Separation",
	"Interview Reminder": "Interview",
	"Interview Feedback Reminder": "Interview",
	# ERPNext's DocType; skipped where it isn't installed
	"Dispatch Notification": "Delivery Trip",
}

GREETING = 'Hi {{ applicant_name.split(" ")[0] }},'
HIRING_ROLE = '{{ frappe.db.get_value("Job Opening", job_title, "job_title") or "the role" }}'
# the upcoming interview of the applicant: its type, date, time and who they will meet
INTERVIEW_DETAILS = (
	'{% set interview = (frappe.get_all("Interview", filters={"job_applicant": name, "docstatus": 0, "status": "Pending"}, '
	'fields=["name", "interview_type", "scheduled_on", "from_time"], order_by="scheduled_on asc", limit=1) or [None])[0] %}'
	"{% if interview %}"
	'{% set people = frappe.get_all("Interview Detail", filters={"parent": interview.name}, pluck="interviewer") %}'
	"Your {{ interview.interview_type }} interview is confirmed for "
	'{{ frappe.utils.formatdate(interview.scheduled_on, "d MMMM") }} at '
	'{{ frappe.utils.format_time(interview.from_time, "h:mm a") }}.'
	"{% if people %} You will meet "
	"{% for user in people %}{{ frappe.get_fullname(user) }}{% if not loop.last %}, {% endif %}{% endfor %}.{% endif %}"
	"{% else %}Your interview is confirmed.{% endif %}"
)

HIRING_EMAIL_TEMPLATES = {
	"Application received": (
		"We received your application",
		[
			GREETING,
			f"Thank you for applying for {HIRING_ROLE}. We have received your application and our team is reviewing it. We will be in touch soon.",
			"Regards,",
		],
	),
	"Interview invitation": (
		f"Interview invitation for {HIRING_ROLE}",
		[
			GREETING,
			f"Thank you for your interest in {HIRING_ROLE}. We would like to invite you to interview. We will share a few times with you shortly.",
			"Regards,",
		],
	),
	"Interview confirmation": (
		f"Your interview for {HIRING_ROLE} is confirmed",
		[
			GREETING,
			INTERVIEW_DETAILS,
			"If you need to change the time, just reply to this email and we will find another slot.",
			"Regards,",
		],
	),
	"Rejection after interview": (
		f"Your interview for {HIRING_ROLE}",
		[
			GREETING,
			f"Thank you for taking the time to interview with us for {HIRING_ROLE}. We enjoyed learning more about you. After careful consideration, we have decided not to move forward with your application.",
			"We appreciate the effort you put in and wish you all the best.",
			"Regards,",
		],
	),
	"Applicant rejection": (
		f"Your application for {HIRING_ROLE}",
		[
			GREETING,
			f"Thank you for your interest in {HIRING_ROLE} and for the time you put into applying. After careful consideration, we have decided not to move forward with your application.",
			"We appreciate you considering us and wish you all the best.",
			"Regards,",
		],
	),
}


# Job Offer fields: applicant_name, designation, job_applicant. The role is the opening's title.
OFFER_ROLE = (
	'{{ (job_applicant and frappe.db.get_value("Job Opening", '
	'frappe.db.get_value("Job Applicant", job_applicant, "job_title"), "job_title")) or designation or "the role" }}'
)
# Accept and Decline buttons; each opens a page where the candidate confirms that answer.
# See job_offer.get_offer_response_url
OFFER_RESPONSE_BUTTONS = (
	'<a class="email-btn email-btn-primary" href="{{ get_offer_response_url(name, "accept") }}">Accept offer</a>'
	"&nbsp;&nbsp;"
	'<a class="email-btn" href="{{ get_offer_response_url(name, "decline") }}">Decline offer</a>'
)
OFFER_EMAIL_TEMPLATES = {
	"Offer letter": (
		"Your job offer from {{ company }}",
		[
			GREETING,
			f"We are delighted to offer you the {OFFER_ROLE} role. Your offer letter is attached.",
			"Please review it and tell us your answer:",
			OFFER_RESPONSE_BUTTONS,
			"If you have any questions, reply to this email.",
			"Regards,",
		],
	),
	"Offer follow-up": (
		"Following up on your job offer",
		[
			GREETING,
			f"I wanted to check in on the offer we sent for the {OFFER_ROLE} role. Have you had a chance to review it?",
			"When you are ready, tell us your answer:",
			OFFER_RESPONSE_BUTTONS,
			"If you have any questions, reply to this email and we will be glad to help.",
			"Regards,",
		],
	),
}


def setup_email_template_scopes():
	"""Ties the shipped templates to their DocType so the composer lists them only there.
	Only templates with no DocType yet are set."""
	for template, doctype in EMAIL_TEMPLATE_SCOPES.items():
		if not frappe.db.exists("DocType", doctype):
			continue
		if frappe.db.exists("Email Template", template) and not frappe.db.get_value(
			"Email Template", template, "reference_doctype"
		):
			frappe.db.set_value("Email Template", template, "reference_doctype", doctype)


def create_hiring_email_templates():
	"""Adds the hiring templates that are missing; ones a site already has are left as they are."""
	for templates, doctype in (
		(HIRING_EMAIL_TEMPLATES, "Job Applicant"),
		(OFFER_EMAIL_TEMPLATES, "Job Offer"),
	):
		for name, (subject, paragraphs) in templates.items():
			if frappe.db.exists("Email Template", name):
				continue
			frappe.get_doc(
				{
					"doctype": "Email Template",
					"name": name,
					"subject": subject,
					"reference_doctype": doctype,
					"response": "".join(f"<p>{paragraph}</p>" for paragraph in paragraphs),
				}
			).insert(ignore_permissions=True)


# HR Settings field: the shipped template it starts with
HIRING_TEMPLATE_DEFAULTS = {
	"offer_email_template": "Offer letter",
	"rejection_email_template": "Applicant rejection",
}


def set_hiring_email_template_defaults():
	"""Points the empty HR Settings template fields at the shipped templates."""
	for fieldname, template in HIRING_TEMPLATE_DEFAULTS.items():
		if not frappe.db.get_single_value("HR Settings", fieldname) and frappe.db.exists(
			"Email Template", template
		):
			frappe.db.set_single_value("HR Settings", fieldname, template)


def update_hr_defaults():
	hr_settings = frappe.get_doc("HR Settings")
	hr_settings.emp_created_by = "Naming Series"

	hr_settings.send_interview_reminder = 1
	hr_settings.interview_reminder_template = _("Interview Reminder")
	hr_settings.remind_before = "00:15:00"

	hr_settings.send_interview_feedback_reminder = 1
	hr_settings.feedback_reminder_notification_template = _("Interview Feedback Reminder")

	hr_settings.exit_questionnaire_notification_template = _("Exit Questionnaire Notification")
	hr_settings.save()


def set_single_defaults():
	for dt in ("HR Settings", "Payroll Settings"):
		default_values = frappe.get_all(
			"DocField",
			filters={"parent": dt},
			fields=["fieldname", "default"],
			as_list=True,
		)
		if default_values:
			try:
				doc = frappe.get_doc(dt, dt)
				for fieldname, value in default_values:
					doc.set(fieldname, value)
				doc.flags.ignore_mandatory = True
				doc.save()
			except frappe.ValidationError:
				pass


def create_default_role_profiles():
	for role_profile_name, roles in DEFAULT_ROLE_PROFILES.items():
		if frappe.db.exists("Role Profile", role_profile_name):
			continue

		role_profile = frappe.new_doc("Role Profile")
		role_profile.role_profile = role_profile_name
		for role in roles:
			role_profile.append("roles", {"role": role})

		role_profile.insert(ignore_permissions=True)


def get_post_install_patches():
	return (
		"erpnext.patches.v13_0.move_tax_slabs_from_payroll_period_to_income_tax_slab",
		"erpnext.patches.v13_0.move_doctype_reports_and_notification_from_hr_to_payroll",
		"erpnext.patches.v13_0.move_payroll_setting_separately_from_hr_settings",
		"erpnext.patches.v13_0.update_start_end_date_for_old_shift_assignment",
		"erpnext.patches.v13_0.updates_for_multi_currency_payroll",
		"erpnext.patches.v13_0.update_reason_for_resignation_in_employee",
		"erpnext.patches.v13_0.set_company_in_leave_ledger_entry",
		"erpnext.patches.v13_0.rename_stop_to_send_birthday_reminders",
		"erpnext.patches.v13_0.set_training_event_attendance",
		"erpnext.patches.v14_0.set_payroll_cost_centers",
		"erpnext.patches.v13_0.update_employee_advance_status",
		"erpnext.patches.v13_0.update_expense_claim_status_for_paid_advances",
		"erpnext.patches.v14_0.delete_employee_transfer_property_doctype",
		"erpnext.patches.v13_0.set_payroll_entry_status",
		# HRMS
		"create_country_fixtures",
		"update_allocate_on_in_leave_type",
		"update_performance_module_changes",
	)


def run_post_install_patches():
	print("\nPatching Existing Data...")

	POST_INSTALL_PATCHES = get_post_install_patches()
	frappe.flags.in_patch = True

	try:
		for patch in POST_INSTALL_PATCHES:
			patch_name = patch.split(".")[-1]
			if not patch_name:
				continue

			frappe.get_attr(f"hrms.patches.post_install.{patch_name}.execute")()
	finally:
		frappe.flags.in_patch = False


# LENDING APP SETUP & CLEANUP
def create_salary_slip_loan_fields():
	if "lending" in frappe.get_installed_apps():
		create_custom_fields(get_salary_slip_loan_fields(), ignore_validate=True)


def add_lending_docperms_to_ess():
	doc = frappe.get_doc("User Type", "Employee Self Service")

	loan_docperms = get_lending_docperms_for_ess()
	append_docperms_to_user_type(loan_docperms, doc)

	doc.flags.ignore_links = True
	doc.save(ignore_permissions=True)


def remove_lending_docperms_from_ess():
	doc = frappe.get_doc("User Type", "Employee Self Service")

	loan_docperms = get_lending_docperms_for_ess()

	for row in list(doc.user_doctypes):
		if row.document_type in loan_docperms:
			doc.user_doctypes.remove(row)

	doc.flags.ignore_links = True
	doc.save(ignore_permissions=True)


# ESS USER TYPE SETUP & CLEANUP
def add_non_standard_user_types():
	user_types = get_user_types_data()

	for user_type, data in user_types.items():
		create_custom_role(data)
		create_user_type(user_type, data)


def get_user_types_data():
	return {
		"Employee Self Service": {
			"role": "Employee Self Service",
			"apply_user_permission_on": "Employee",
			"user_id_field": "user_id",
			"doctypes": {
				# masters
				"Holiday List": ["read"],
				"Employee": ["read", "write"],
				"Company": ["read"],
				# payroll
				"Salary Slip": ["read"],
				"Employee Benefit Application": ["read", "write", "create", "delete"],
				# expenses
				"Expense Claim": ["read", "write", "create", "delete"],
				"Expense Claim Type": ["read"],
				"Employee Advance": ["read", "write", "create", "delete"],
				# leave and attendance
				"Leave Type": ["read"],
				"Leave Application": ["read", "write", "create", "delete"],
				"Attendance Request": ["read", "write", "create", "delete"],
				"Compensatory Leave Request": ["read", "write", "create", "delete"],
				# tax
				"Employee Tax Exemption Declaration": ["read", "write", "create", "delete"],
				"Employee Tax Exemption Proof Submission": ["read", "write", "create", "delete"],
				# projects
				"Timesheet": ["read", "write", "create", "delete", "submit", "cancel", "amend"],
				# trainings
				"Training Program": ["read"],
				"Training Event": ["read"],
				"Training Feedback": ["read", "write", "create", "delete", "submit", "cancel", "amend"],
				# shifts
				"Employee Checkin": ["read"],
				"Shift Request": ["read", "write", "create", "delete"],
				# misc
				"Employee Grievance": ["read", "write", "create", "delete"],
				"Employee Referral": ["read", "write", "create", "delete"],
				"Travel Request": ["read", "write", "create", "delete"],
			},
		}
	}


def get_lending_docperms_for_ess():
	return {
		"Loan": ["read"],
		"Loan Application": ["read", "write", "create", "delete", "submit"],
		"Loan Product": ["read"],
	}


def create_default_boarding_template():
	from hrms.hr.doctype.employee_boarding_template.employee_boarding_template import (
		create_default_template,
	)

	create_default_template()


def setup_preboarding_candidate():
	from hrms.hr.doctype.employee_request.employee_request import setup_preboarding_candidate

	setup_preboarding_candidate()


def create_custom_role(data):
	if data.get("role") and not frappe.db.exists("Role", data.get("role")):
		frappe.get_doc(
			{"doctype": "Role", "role_name": data.get("role"), "desk_access": 1, "is_custom": 1}
		).insert(ignore_permissions=True)


def create_user_type(user_type, data):
	if frappe.db.exists("User Type", user_type):
		doc = frappe.get_cached_doc("User Type", user_type)
		doc.user_doctypes = []
	else:
		doc = frappe.new_doc("User Type")
		doc.update(
			{
				"name": user_type,
				"role": data.get("role"),
				"user_id_field": data.get("user_id_field"),
				"apply_user_permission_on": data.get("apply_user_permission_on"),
			}
		)

	docperms = data.get("doctypes")
	if doc.role == "Employee Self Service" and "lending" in frappe.get_installed_apps():
		docperms.update(get_lending_docperms_for_ess())

	append_docperms_to_user_type(docperms, doc)

	doc.flags.ignore_links = True
	doc.save(ignore_permissions=True)


def append_docperms_to_user_type(docperms, doc):
	existing_doctypes = [d.document_type for d in doc.user_doctypes]

	for doctype, perms in docperms.items():
		if doctype in existing_doctypes:
			continue

		args = {"document_type": doctype}
		for perm in perms:
			args[perm] = 1

		doc.append("user_doctypes", args)


def update_select_perm_after_install():
	if not frappe.flags.update_select_perm_after_migrate:
		return

	frappe.flags.ignore_select_perm = False
	for row in frappe.get_all("User Type", filters={"is_standard": 0}):
		print("Updating user type :- ", row.name)
		doc = frappe.get_doc("User Type", row.name)
		doc.flags.ignore_links = True
		doc.save()

	frappe.flags.update_select_perm_after_migrate = False


def delete_custom_fields(custom_fields: dict):
	"""
	:param custom_fields: a dict like `{'Salary Slip': [{fieldname: 'loans', ...}]}`
	"""
	for doctype, fields in custom_fields.items():
		frappe.db.delete(
			"Custom Field",
			{
				"fieldname": ("in", [field["fieldname"] for field in fields]),
				"dt": doctype,
			},
		)

		frappe.clear_cache(doctype=doctype)


DEFAULT_ROLE_PROFILES = {
	"HR": [
		"HR User",
		"HR Manager",
		"Leave Approver",
		"Expense Approver",
	],
}


def get_salary_slip_loan_fields():
	return {
		"Salary Slip": [
			{
				"fieldname": "loan_repayment_sb_1",
				"fieldtype": "Section Break",
				"label": _("Loan Repayment"),
				"depends_on": "total_loan_repayment",
				"insert_after": "base_total_deduction",
			},
			{
				"fieldname": "loans",
				"fieldtype": "Table",
				"label": _("Employee Loan"),
				"options": "Salary Slip Loan",
				"print_hide": 1,
				"insert_after": "loan_repayment_sb_1",
			},
			{
				"fieldname": "loan_details_sb_1",
				"fieldtype": "Section Break",
				"depends_on": "eval:doc.docstatus != 0",
				"insert_after": "loans",
			},
			{
				"fieldname": "total_principal_amount",
				"fieldtype": "Currency",
				"label": _("Total Principal Amount"),
				"default": "0",
				"options": "Company:company:default_currency",
				"read_only": 1,
				"insert_after": "loan_details_sb_1",
			},
			{
				"fieldname": "total_interest_amount",
				"fieldtype": "Currency",
				"label": _("Total Interest Amount"),
				"default": "0",
				"options": "Company:company:default_currency",
				"read_only": 1,
				"insert_after": "total_principal_amount",
			},
			{
				"fieldname": "loan_cb_1",
				"fieldtype": "Column Break",
				"insert_after": "total_interest_amount",
			},
			{
				"fieldname": "total_loan_repayment",
				"fieldtype": "Currency",
				"label": _("Total Loan Repayment"),
				"default": "0",
				"options": "Company:company:default_currency",
				"read_only": 1,
				"insert_after": "loan_cb_1",
			},
		],
		"Loan": [
			{
				"default": "0",
				"depends_on": 'eval:doc.applicant_type=="Employee"',
				"fieldname": "repay_from_salary",
				"fieldtype": "Check",
				"label": _("Repay From Salary"),
				"insert_after": "status",
			},
		],
		"Loan Repayment": [
			{
				"default": "0",
				"fieldname": "repay_from_salary",
				"fieldtype": "Check",
				"label": _("Repay From Salary"),
				"insert_after": "is_term_loan",
			},
			{
				"depends_on": "eval:doc.repay_from_salary",
				"fieldname": "payroll_payable_account",
				"fieldtype": "Link",
				"label": _("Payroll Payable Account"),
				"mandatory_depends_on": "eval:doc.repay_from_salary",
				"options": "Account",
				"insert_after": "payment_account",
			},
			{
				"default": "0",
				"depends_on": 'eval:doc.applicant_type=="Employee"',
				"fieldname": "process_payroll_accounting_entry_based_on_employee",
				"hidden": 1,
				"fieldtype": "Check",
				"label": _("Process Payroll Accounting Entry based on Employee"),
				"insert_after": "repay_from_salary",
			},
		],
	}


# Project and Task perms are needed for the Employee Onboarding / Separation flow, which
# creates a Project and Tasks and assigns them to users. assign_to.add() does a read check
# on Task, and on_cancel deletes the Project and its Tasks.
_PROJECT_TASK_PERMS = {
	"Project": {"read": 1, "write": 1, "create": 1, "delete": 1},
	"Task": {"read": 1, "write": 1, "create": 1, "delete": 1},
}

# permissions this app grants on other apps' doctypes
HR_ROLE_PERMISSIONS = {
	"HR User": {
		"Role": {"read": 1},
		"Currency": {"read": 1},
		**_PROJECT_TASK_PERMS,
	},
	"HR Manager": {
		"Role": {"read": 1},
		"Currency": {"read": 1},
		"Email Account": {"read": 1},
		**_PROJECT_TASK_PERMS,
	},
}


def add_default_hr_permissions():
	for role, permissions in HR_ROLE_PERMISSIONS.items():
		for doctype, ptypes in permissions.items():
			add_permission(doctype, role)

			for ptype, value in ptypes.items():
				update_permission_property(doctype, role, permlevel=0, ptype=ptype, value=value)


def setup_repost_defaults():
	accounts_settings = frappe.get_doc("Accounts Settings")
	for x in frappe.get_hooks("repost_allowed_doctypes"):
		accounts_settings.append("repost_allowed_types", {"document_type": x})
	accounts_settings.save()
