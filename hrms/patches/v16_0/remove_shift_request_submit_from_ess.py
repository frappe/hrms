import frappe


def execute():
	if not frappe.db.exists("User Type", "Employee Self Service"):
		return

	doc = frappe.get_doc("User Type", "Employee Self Service")
	row = next((d for d in doc.user_doctypes if d.document_type == "Shift Request"), None)
	if not row or not (row.submit or row.cancel or row.amend):
		return

	row.submit = row.cancel = row.amend = 0
	doc.flags.ignore_links = True
	doc.save(ignore_permissions=True)
