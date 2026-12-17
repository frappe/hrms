import frappe
from frappe.utils import getdate


def execute():
	"""Fill Accepted On from the saved change that made an offer Accepted. An offer without one stays blank."""
	frappe.reload_doc("hr", "doctype", "job_offer")

	offers = frappe.get_all(
		"Job Offer", filters={"status": "Accepted", "accepted_on": ("is", "not set")}, pluck="name"
	)
	if not offers:
		return

	versions = frappe.get_all(
		"Version",
		filters={"ref_doctype": "Job Offer", "docname": ("in", offers), "data": ("like", '%"Accepted"%')},
		fields=["docname", "data", "creation"],
		order_by="creation asc",
	)
	accepted_on = {}
	for version in versions:
		changes = frappe.parse_json(version.data).get("changed") or []
		if any(field == "status" and new == "Accepted" for field, _old, new in changes):
			# oldest first, so an offer accepted twice keeps the later day
			accepted_on[version.docname] = getdate(version.creation)

	for offer, day in accepted_on.items():
		frappe.db.set_value("Job Offer", offer, "accepted_on", day, update_modified=False)
