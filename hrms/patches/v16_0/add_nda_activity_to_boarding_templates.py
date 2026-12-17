import frappe

from hrms.hr.doctype.employee_onboarding.onboarding_activities import add_standard_activities


def execute():
	for name in frappe.get_all(
		"Employee Boarding Activity",
		filters={"parenttype": "Employee Boarding Template", "parentfield": "onboarding_activities"},
		pluck="parent",
		distinct=True,
	):
		template = frappe.get_doc("Employee Boarding Template", name)
		count = len(template.onboarding_activities)
		add_standard_activities(template, disabled=1)
		if len(template.onboarding_activities) == count:
			continue
		template.flags.ignore_links = template.flags.ignore_mandatory = True
		template.save(ignore_permissions=True)
