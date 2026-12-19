# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

# For license information, please see license.txt


import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.mapper import get_mapped_doc
from frappe.model.naming import append_number_if_name_exists
from frappe.utils import flt, getdate, validate_email_address

from hrms.hr.doctype.interview.interview import get_interviewers


class DuplicationError(frappe.ValidationError):
	pass


class JobApplicant(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		applicant_name: DF.Data
		applicant_rating: DF.Rating
		country: DF.Link | None
		cover_letter: DF.Text | None
		currency: DF.Link | None
		designation: DF.Link | None
		email_id: DF.Data
		employee_referral: DF.Link | None
		job_title: DF.Link | None
		lower_range: DF.Currency
		notes: DF.Data | None
		phone_number: DF.Data | None
		resume_attachment: DF.Attach | None
		resume_link: DF.Data | None
		source: DF.Link | None
		source_name: DF.Link | None
		status: DF.Literal["Open", "Replied", "Shortlisted", "Rejected", "Hold", "Accepted"]
		upper_range: DF.Currency
	# end: auto-generated types

	def onload(self):
		job_offer = frappe.get_all("Job Offer", filters={"job_applicant": self.name, "docstatus": ["!=", 2]})
		if job_offer:
			self.set_onload("job_offer", job_offer[0].name)

		employee = frappe.db.get_value("Employee", {"job_applicant": self.name}, "name") or ""
		self.set_onload("employee", employee)

	def autoname(self):
		if frappe.flags.in_web_form:
			self.name = f"{self.email_id}-{frappe.generate_hash(length=5)}"
			return

		self.name = self.email_id

		# applicant can apply more than once for a different job title or reapply
		if frappe.db.exists("Job Applicant", self.name):
			self.name = append_number_if_name_exists("Job Applicant", self.name)

	def validate(self):
		if self.email_id:
			validate_email_address(self.email_id, True)

		if self.employee_referral:
			self.set_status_for_employee_referral()

		if not self.applicant_name and self.email_id:
			guess = self.email_id.split("@")[0]
			self.applicant_name = " ".join([p.capitalize() for p in guess.split(".")])

	def before_insert(self):
		if self.job_title:
			job_opening = frappe.db.get_value(
				"Job Opening",
				self.job_title,
				["status", "publish", "prevent_duplicate_applicant", "closes_on"],
				as_dict=True,
			)
			if frappe.flags.in_web_form and not (
				job_opening and job_opening.publish and job_opening.status == "Open"
			):
				frappe.throw(_("This job opening is not accepting applications"), title=_("Not Allowed"))

			if not job_opening:
				return

			if job_opening.status == "Closed":
				frappe.throw(
					_("Cannot create a Job Applicant against a closed Job Opening"), title=_("Not Allowed")
				)
			if (frappe.flags.in_web_form or frappe.session.user == "Guest") and (
				not job_opening.publish
				or (job_opening.closes_on and getdate(job_opening.closes_on) < getdate())
			):
				frappe.throw(_("This job opening is not accepting applications"), title=_("Not Allowed"))
			if job_opening.prevent_duplicate_applicant and self.email_id:
				if frappe.db.exists(
					"Job Applicant", {"email_id": self.email_id, "job_title": self.job_title}
				):
					frappe.throw(
						_("You have already applied for this position."),
						exc=DuplicationError,
						title=_("Duplicate Application"),
					)

		if frappe.flags.in_web_form and not self.source:
			self.source = "Website Listing"

	def set_status_for_employee_referral(self):
		emp_ref = frappe.get_doc("Employee Referral", self.employee_referral)
		if self.status in ["Open", "Replied", "Hold"]:
			emp_ref.db_set("status", "In Process")
		elif self.status in ["Accepted", "Rejected"]:
			emp_ref.db_set("status", self.status)


KANBAN_COLUMNS = [
	{"column_name": "Open"},
	{"column_name": "Replied", "indicator": "Orange"},
	{"column_name": "Shortlisted", "indicator": "Blue"},
	{"column_name": "Accepted", "indicator": "Green"},
]


@frappe.whitelist()
def make_employee(source_name: str, target_doc: str | Document | None = None) -> Document:
	def set_missing_values(source, target):
		target.employee_name = source.applicant_name

		if not source.job_title:
			return

		job_opening = frappe.db.get_value(
			"Job Opening",
			source.job_title,
			["company", "department", "employment_type"],
			as_dict=True,
		)
		if not job_opening:
			return

		if job_opening.company:
			target.company = job_opening.company
		if job_opening.department:
			target.department = job_opening.department
		if job_opening.employment_type:
			target.employment_type = job_opening.employment_type

	return get_mapped_doc(
		"Job Applicant",
		source_name,
		{
			"Job Applicant": {
				"doctype": "Employee",
				"field_map": {
					"applicant_name": "first_name",
					"email_id": "personal_email",
					"phone_number": "cell_number",
					"currency": "salary_currency",
				},
				"field_no_map": ["status"],
			}
		},
		target_doc,
		set_missing_values,
	)


@frappe.whitelist(methods=["POST"])
def create_kanban_board(board_name: str) -> dict:
	frappe.has_permission("Job Applicant", throw=True)

	if frappe.db.exists("Kanban Board", board_name):
		return frappe.get_doc("Kanban Board", board_name).as_dict()

	board = frappe.new_doc("Kanban Board")
	board.kanban_board_name = board_name
	board.reference_doctype = "Job Applicant"
	board.field_name = "status"
	board.private = 0
	board.fields = json.dumps(["designation", "applicant_rating"])
	board.show_labels = 1

	for col in KANBAN_COLUMNS:
		board.append(
			"columns",
			{"column_name": col["column_name"], "indicator": col.get("indicator", ""), "status": "Active"},
		)

	board.insert(ignore_permissions=True)
	return board.as_dict()


@frappe.whitelist(methods=["POST"])
def create_interview(job_applicant: str, interview_type: str) -> Document:
	frappe.has_permission("Interview", ptype="create", throw=True)
	frappe.has_permission("Job Applicant", ptype="read", doc=job_applicant, throw=True)

	doc = frappe.get_doc("Job Applicant", job_applicant)

	round_designation = frappe.db.get_value("Interview Type", interview_type, "designation")

	if round_designation and doc.designation and round_designation != doc.designation:
		frappe.throw(
			_("Interview Type {0} is only applicable for the Designation {1}").format(
				interview_type, round_designation
			)
		)

	interview = frappe.new_doc("Interview")
	interview.interview_type = interview_type
	interview.job_applicant = doc.name
	interview.designation = doc.designation
	interview.resume_link = doc.resume_link
	interview.job_opening = doc.job_title

	interviewers = get_interviewers(interview_type)
	for d in interviewers:
		interview.append("interview_details", {"interviewer": d.interviewer})

	return interview


@frappe.whitelist(methods=["POST"])
def schedule_interview(
	job_applicant: str,
	interview_type: str,
	scheduled_on: str,
	from_time: str | None = None,
	to_time: str | None = None,
	interviewers: str | list | None = None,
) -> str:
	frappe.has_permission("Interview", ptype="create", throw=True)
	frappe.has_permission("Job Applicant", ptype="read", doc=job_applicant, throw=True)

	applicant = frappe.get_doc("Job Applicant", job_applicant)

	round_designation = frappe.db.get_value("Interview Type", interview_type, "designation")
	if round_designation and applicant.designation and round_designation != applicant.designation:
		frappe.throw(
			_("Interview Type {0} is only applicable for Designation {1}").format(
				frappe.bold(interview_type), frappe.bold(round_designation)
			)
		)

	interview = frappe.new_doc("Interview")
	interview.interview_type = interview_type
	interview.job_applicant = applicant.name
	interview.designation = applicant.designation
	interview.resume_link = applicant.resume_link
	interview.job_opening = applicant.job_title
	interview.scheduled_on = scheduled_on
	interview.from_time = from_time
	interview.to_time = to_time

	if isinstance(interviewers, str):
		interviewers = json.loads(interviewers)

	for entry in interviewers or []:
		if entry.get("interviewer"):
			interview.append("interview_details", {"interviewer": entry["interviewer"]})

	interview.insert(ignore_permissions=True)

	return interview.name


@frappe.whitelist()
def get_interview_details(job_applicant: str) -> dict:
	frappe.has_permission("Job Applicant", "read", job_applicant, throw=True)
	interview_details = frappe.db.get_all(
		"Interview",
		filters={"job_applicant": job_applicant, "docstatus": ["!=", 2]},
		fields=["name", "interview_type", "scheduled_on", "average_rating", "status"],
	)
	if not interview_details:
		return None

	interview_detail_map = {}
	meta = frappe.get_meta("Interview")
	number_of_stars = meta.get_options("average_rating") or 5

	for detail in interview_details:
		detail.average_rating = detail.average_rating * number_of_stars if detail.average_rating else 0

		interview_detail_map[detail.name] = detail

	return {"interviews": interview_detail_map, "stars": number_of_stars}


@frappe.whitelist()
def get_applicant_to_hire_percentage() -> dict:
	frappe.has_permission("Job Applicant", throw=True)

	total_applicants = frappe.db.count("Job Applicant")
	total_hired = frappe.db.count("Job Applicant", filters={"status": "Accepted"})

	return {
		"value": flt(total_hired) / flt(total_applicants) * 100 if total_applicants else 0,
		"fieldtype": "Percent",
	}
