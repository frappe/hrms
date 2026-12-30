import json

import frappe


def execute():
	"""The list showed Status as an indicator column (`status_field`); it is a plain Status column now.
	Sites that chose their own list columns get Status in the indicator's place."""
	columns = frappe.db.get_value("List View Settings", "Job Applicant", "fields")
	if not columns:
		return

	columns = json.loads(columns)
	has_status = any(column.get("fieldname") == "status" for column in columns)
	updated = []
	for column in columns:
		if column.get("fieldname") != "status_field":
			updated.append(column)
		elif not has_status:
			updated.append({**column, "fieldname": "status", "label": "Status"})
			has_status = True

	if updated != columns:
		frappe.db.set_value(
			"List View Settings", "Job Applicant", "fields", json.dumps(updated), update_modified=False
		)
