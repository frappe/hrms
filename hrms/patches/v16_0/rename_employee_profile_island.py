import frappe


def execute():
	frappe.db.set_value(
		"Custom Field",
		{"dt": "Employee", "fieldname": "employee_profile", "options": "hrms.page.employee-profile"},
		"options",
		"hrms.employee_profile",
	)
