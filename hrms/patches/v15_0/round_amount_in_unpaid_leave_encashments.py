import frappe
from frappe.utils import flt


def execute():
	"""
	Rounds the amount of submitted Leave Encashments that are paid via Payment Entry and still Unpaid.
	A payment is always rounded, so it could never match an unrounded encashment amount.
	"""
	encashments = frappe.get_all(
		"Leave Encashment",
		filters={"docstatus": 1, "status": "Unpaid", "pay_via_payment_entry": 1},
		fields=["name", "encashment_amount", "paid_amount", "currency"],
	)

	updates = {}
	for encashment in encashments:
		precision = frappe.get_precision(
			"Leave Encashment", "encashment_amount", currency=encashment.currency
		)
		encashment_amount = flt(encashment.encashment_amount, precision)
		if encashment_amount == flt(encashment.encashment_amount):
			continue

		paid_amount = flt(encashment.paid_amount, precision)
		is_paid = paid_amount and paid_amount >= encashment_amount
		updates[encashment.name] = {
			"encashment_amount": encashment_amount,
			"status": "Paid" if is_paid else "Unpaid",
		}

	frappe.db.bulk_update("Leave Encashment", updates, update_modified=False)
