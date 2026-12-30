import frappe


def execute():
	frappe.db.set_value(
		"Custom Field",
		{
			"dt": "Company",
			"fieldname": "hr_and_payroll_tab",
			"insert_after": "purchase_expense_contra_account",
		},
		"insert_after",
		"credit_limit",
	)
	frappe.clear_cache(doctype="Company")
