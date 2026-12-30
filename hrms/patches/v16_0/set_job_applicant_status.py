import frappe

from hrms.hr.doctype.job_applicant.job_applicant import CLOSED_STATUSES, get_status

BATCH_SIZE = 500

# Status is the hiring pipeline now. Hold became the On Hold check, and Accepted only stays past
# Shortlisted when an accepted offer or an employee backs it.
OLD_STATUSES = {"Open": "Applied", "Replied": "Applied", "Hold": "Applied", "Accepted": "Shortlisted"}


def execute():
	with_records = get_applicants_with_records()
	applicants = frappe.get_all("Job Applicant", fields=["name", "status", "on_hold"], order_by="creation")
	for start in range(0, len(applicants), BATCH_SIZE):
		for applicant in applicants[start : start + BATCH_SIZE]:
			set_status(applicant, with_records)
		frappe.db.commit()  # nosemgrep


def set_status(applicant, with_records):
	status = OLD_STATUSES.get(applicant.status, applicant.status)
	if applicant.name in with_records:
		status = get_status(frappe._dict(name=applicant.name, status=status))

	on_hold = 0 if status in CLOSED_STATUSES else int(applicant.on_hold or applicant.status == "Hold")
	values = {
		field: value
		for field, value in (("status", status), ("on_hold", on_hold))
		if value != applicant.get(field)
	}
	if values:
		frappe.db.set_value("Job Applicant", applicant.name, values, update_modified=False)


def get_applicants_with_records() -> set[str]:
	"""Applicants an interview, offer or employee links to; only their status can follow the records."""
	applicants = set()
	for doctype in ("Interview", "Job Offer", "Employee"):
		applicants.update(
			frappe.get_all(
				doctype, filters={"job_applicant": ["is", "set"]}, pluck="job_applicant", distinct=True
			)
		)
	return applicants
