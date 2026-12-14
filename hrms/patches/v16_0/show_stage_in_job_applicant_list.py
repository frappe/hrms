import json

import frappe


def execute():
	"""Sites that chose their own Job Applicant list columns keep Status, which is now hidden.
	Show Stage in its place."""
	replace_status_column()
	frappe.db.delete(
		"Property Setter", {"doc_type": "Job Applicant", "field_name": "status", "property": "in_list_view"}
	)
	frappe.clear_cache(doctype="Job Applicant")


def replace_status_column():
	columns = frappe.db.get_value("List View Settings", "Job Applicant", "fields")
	if not columns:
		return

	columns = json.loads(columns)
	has_stage = any(column.get("fieldname") == "stage" for column in columns)
	updated = []
	for column in columns:
		if column.get("fieldname") != "status":
			updated.append(column)
		elif not has_stage:
			updated.append({**column, "fieldname": "stage", "label": "Stage"})
			has_stage = True

	if updated != columns:
		frappe.db.set_value(
			"List View Settings", "Job Applicant", "fields", json.dumps(updated), update_modified=False
		)
