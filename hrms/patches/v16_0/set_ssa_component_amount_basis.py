import frappe


def execute():
	SSA = frappe.qb.DocType("Salary Structure Assignment")
	(
		frappe.qb.update(SSA)
		.set(SSA.calculate_component_amount_from, "Base and Variable")
		.where(SSA.calculate_component_amount_from.isnull() | (SSA.calculate_component_amount_from == ""))
	).run()
