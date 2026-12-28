# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

# For license information, please see license.txt


import json
from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.mapper import get_mapped_doc
from frappe.model.naming import append_number_if_name_exists
from frappe.utils import add_to_date, cint, escape_html, flt, getdate, now_datetime, validate_email_address

from hrms.hr.doctype.interview.interview import (
	close_open_interviews,
	get_interviewers,
	has_cleared_interview,
	has_interviews,
	is_not_cleared,
	reopen_closed_interviews,
	restore_interviews,
	stars_from_rating,
)
from hrms.hr.doctype.job_applicant.status_info import APPLICANT_FIELDS, ApplicantRecords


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
		on_hold: DF.Check
		phone_number: DF.Data | None
		rejection_note: DF.SmallText | None
		rejection_reason: DF.Literal[
			"",
			"Not qualified",
			"Failed interview",
			"Withdrew",
			"Hired elsewhere",
			"Salary mismatch",
			"No response",
			"Position filled",
			"Declined offer",
		]
		resume_attachment: DF.Attach | None
		resume_link: DF.Data | None
		source: DF.Link | None
		source_name: DF.Link | None
		status: DF.Literal["Applied", "Shortlisted", "Interviewing", "Offered", "Hired", "Rejected"]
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

		self.set_status()
		self.clear_rejection()
		self.clear_hold()

		if self.employee_referral:
			self.set_status_for_employee_referral()

		if not self.applicant_name and self.email_id:
			guess = self.email_id.split("@")[0]
			self.applicant_name = " ".join([p.capitalize() for p in guess.split(".")])

	def clear_rejection(self):
		"""The reason and note belong to a rejection; they go when the applicant is no longer rejected."""
		if self.status != "Rejected":
			self.rejection_reason = None
			self.rejection_note = None

	def clear_hold(self):
		if self.status in CLOSED_STATUSES:
			self.on_hold = 0

	def set_status(self):
		self.validate_status_move()
		self.reopen_interviews_when_moved_back()
		self.close_interviews_when_rejected()
		self.status = get_status(self)

	def validate_status_move(self):
		"""Applied, Shortlisted and Rejected are set by hand (Kanban drag, list edit, the form);
		Interviewing, Offered and Hired follow the interviews, offers and employee records."""
		previous = self.get_doc_before_save()
		previous_status = previous.status if previous else "Applied"
		if self.status == previous_status:
			return

		status_by_records = get_status(self)
		if self.status == status_by_records:
			return

		name = self.applicant_name or self.name
		if self.status in FOLLOWS_RECORDS_STATUSES:
			frappe.throw(get_follows_records_messages()[self.status].format(name), title=_("Not Allowed"))

		# leaving Rejected lands where the records put them; a status outside the options is left to
		# the Select check
		messages = get_stay_in_status_messages()
		if previous_status != "Rejected" and status_by_records in messages:
			frappe.throw(messages[status_by_records].format(name), title=_("Not Allowed"))

	def reopen_interviews_when_moved_back(self):
		"""Leaving Rejected, by any path, reopens the drafts a rejection closed."""
		previous = self.get_doc_before_save()
		if previous and previous.status == "Rejected" and self.status != "Rejected":
			reopen_closed_interviews(self.name)

	def close_interviews_when_rejected(self):
		"""Turning Rejected, by any path, closes the drafts still awaiting a result; the closed ones
		stay in `flags.closed_interviews` for an Undo."""
		previous = self.get_doc_before_save()
		if previous and previous.status != "Rejected" and self.status == "Rejected":
			self.flags.closed_interviews = close_open_interviews(self.name, "Rejected")

	@frappe.whitelist()
	def put_on_hold(self):
		self.check_permission("write")
		self.check_can_hold()
		self.on_hold = 1
		self.save()

	@frappe.whitelist()
	def resume(self):
		self.check_permission("write")
		if not self.on_hold:
			return
		self.on_hold = 0
		self.save()

	def check_can_hold(self):
		if self.status in CLOSED_STATUSES:
			frappe.throw(
				_("{0} is {1}, so they can't be put on hold.").format(
					self.applicant_name or self.name, _(self.status)
				),
				title=_("Not Allowed"),
			)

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
				frappe.throw(_("This opening is closed to new applicants."), title=_("Not Allowed"))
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
		emp_ref.db_set("status", REFERRAL_STATUS.get(self.status, "In Process"))


FOLLOWS_RECORDS_STATUSES = ("Interviewing", "Offered", "Hired")

# the hiring is over: nothing left to hold
CLOSED_STATUSES = ("Rejected", "Hired")

REFERRAL_STATUS = {"Hired": "Accepted", "Rejected": "Rejected"}


def get_follows_records_messages() -> dict[str, str]:
	return {
		"Interviewing": _("Schedule an interview to move {0} to Interviewing."),
		"Offered": _("Create a job offer to move {0} to Offered."),
		"Hired": _("Mark the job offer as accepted to move {0} to Hired."),
	}


def get_stay_in_status_messages() -> dict[str, str]:
	return {
		"Interviewing": _(
			"{0} has an interview, so they stay in Interviewing. Cancel the interview to move them back."
		),
		"Offered": _("{0} has a job offer, so they stay in Offered. Cancel the offer to move them back."),
		"Hired": _("{0} is already hired, so they stay in Hired."),
	}


def get_status(applicant) -> str:
	"""The status of an applicant (`name` and the stored or picked `status`); the first matching rule wins.

	Rejected, Applied and Shortlisted are set by hand. The others follow the records, and when those
	go (a cancelled interview or offer) the applicant is back to Shortlisted."""
	if applicant.status == "Rejected":
		return "Rejected"

	if has_accepted_offer(applicant.name) or frappe.db.exists("Employee", {"job_applicant": applicant.name}):
		return "Hired"

	# a draft offer counts: the candidate is at the offer stage while it is being prepared
	if frappe.db.exists(
		"Job Offer",
		{
			"job_applicant": applicant.name,
			"docstatus": ["<", 2],
			"status": ["not in", ["Rejected", "Cancelled", "Accepted"]],
		},
	):
		return "Offered"

	if has_interviews(applicant.name):
		return "Interviewing"

	if applicant.status == "Applied":
		return "Applied"

	return "Shortlisted"


def has_accepted_offer(applicant: str) -> bool:
	return bool(
		frappe.db.exists("Job Offer", {"job_applicant": applicant, "docstatus": 1, "status": "Accepted"})
	)


def update_status(applicant: str | None):
	"""Store the status after an interview, offer or employee changed, and refresh open lists."""
	if not applicant:
		return

	current = frappe.db.get_value("Job Applicant", applicant, ["name", "status"], as_dict=True)
	if not current:
		return

	status = get_status(current)
	if status == current.status:
		return

	doc = frappe.get_doc("Job Applicant", applicant)
	values = {"status": status}
	if status in CLOSED_STATUSES:
		values["on_hold"] = 0
	doc.db_set(values, notify=True)
	if doc.employee_referral:
		doc.set_status_for_employee_referral()


def update_linked_statuses(doc: Document):
	"""Store the status of the applicant a record links to, and of the one it linked to before."""
	before = doc.get_doc_before_save()
	for applicant in dict.fromkeys((doc.get("job_applicant"), before and before.get("job_applicant"))):
		update_status(applicant)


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
def get_interview_details(job_applicant: str) -> list[dict] | None:
	"""The applicant's interviews, newest first, for the form's Interview Summary."""
	frappe.has_permission("Job Applicant", "read", job_applicant, throw=True)
	interviews = frappe.get_all(
		"Interview",
		filters={"job_applicant": job_applicant, "docstatus": ["!=", 2]},
		fields=["name", "interview_type", "scheduled_on", "from_time", "average_rating", "status"],
		order_by="scheduled_on desc, creation desc",
	)
	if not interviews:
		return None

	results = defaultdict(list)
	for row in frappe.get_all(
		"Interview Feedback",
		filters={"interview": ["in", [interview.name for interview in interviews]], "docstatus": 1},
		fields=["interview", "result"],
	):
		results[row.interview].append(row.result)

	for interview in interviews:
		interview.feedback_results = results[interview.name]
		interview.is_not_cleared = is_not_cleared(interview)
		interview.from_time = str(interview.from_time or "")
		interview.average_rating = stars_from_rating(interview.average_rating)
	return interviews


@frappe.whitelist()
def get_applicant_to_hire_percentage() -> dict:
	frappe.has_permission("Job Applicant", throw=True)

	total_applicants = frappe.db.count("Job Applicant")
	total_hired = frappe.db.count("Job Applicant", filters={"status": "Hired"})

	return {
		"value": flt(total_hired) / flt(total_applicants) * 100 if total_applicants else 0,
		"fieldtype": "Percent",
	}


@frappe.whitelist(methods=["GET"])
def get_applicant_status(job_applicant: str) -> dict:
	"""The status and the fact about it, for the form's headline."""
	frappe.has_permission("Job Applicant", "read", doc=job_applicant, throw=True)
	applicant = frappe.get_list("Job Applicant", filters={"name": job_applicant}, fields=APPLICANT_FIELDS)[0]
	return ApplicantRecords([applicant]).get_status_info(applicant)


@frappe.whitelist(methods=["GET"])
def get_offer_readiness(job_applicant: str) -> dict:
	"""Whether making an offer needs a confirmation: they were interviewed but none cleared."""
	frappe.has_permission("Job Applicant", "read", doc=job_applicant, throw=True)
	is_cleared = has_cleared_interview(job_applicant)
	return {
		"has_cleared_interview": is_cleared,
		"needs_confirmation": not is_cleared and has_interviews(job_applicant),
		"has_live_offer": bool(
			frappe.db.exists(
				"Job Offer",
				{
					"job_applicant": job_applicant,
					"docstatus": ["<", 2],
					"status": ["not in", ["Cancelled", "Rejected"]],
				},
			)
		),
		"has_accepted_offer": has_accepted_offer(job_applicant),
	}


@frappe.whitelist(methods=["GET"])
def get_reject_details(job_applicant: str) -> dict:
	"""What the reject dialog needs about an applicant."""
	frappe.has_permission("Job Applicant", "read", doc=job_applicant, throw=True)
	name, applicant_name, email_id, opening = frappe.db.get_value(
		"Job Applicant", job_applicant, ["name", "applicant_name", "email_id", "job_title"]
	)
	details = frappe.db.get_value("Job Opening", opening, ["job_title", "company"], as_dict=True) or {}
	return {
		"name": name,
		"applicant_name": applicant_name,
		"email_id": email_id,
		**details,
		**get_email_setup(),
	}


@frappe.whitelist(methods=["POST"])
def reject_applicant(
	job_applicant: str,
	send_email: int = 0,
	subject: str | None = None,
	message: str | None = None,
	reason: str | None = None,
	note: str | None = None,
) -> dict:
	"""Rejects an applicant with a reason and an optional note, optionally emailing them.
	The mail waits 30 seconds in the queue so Undo can cancel it."""
	frappe.has_permission("Job Applicant", "write", doc=job_applicant, throw=True)
	previous_status = frappe.db.get_value("Job Applicant", job_applicant, "status")
	applicant = set_applicant_status(job_applicant, "Rejected", reason, note)

	communication = None
	if cint(send_email):
		from frappe.core.doctype.communication.email import make

		result = make(
			doctype="Job Applicant",
			name=job_applicant,
			subject=subject,
			content=escape_html(message or "").replace("\n", "<br>"),
			recipients=frappe.db.get_value("Job Applicant", job_applicant, "email_id"),
			sender=get_email_setup()["email_sender"],
			send_email=1,
			send_after=add_to_date(now_datetime(), seconds=30),
		)
		communication = result.get("name")
	return {
		"previous_status": previous_status,
		"communication": communication,
		"closed_interviews": applicant.flags.closed_interviews or [],
	}


@frappe.whitelist(methods=["POST"])
def undo_reject_applicant(
	job_applicant: str,
	previous_status: str,
	communication: str | None = None,
	closed_interviews: str | list | None = None,
) -> dict:
	"""Restores the status and the interviews the reject closed, and cancels the rejection email
	if it hasn't gone out yet."""
	frappe.has_permission("Job Applicant", "write", doc=job_applicant, throw=True)
	set_applicant_status(job_applicant, previous_status)
	restore_interviews(job_applicant, frappe.parse_json(closed_interviews) or [])
	return {"email_cancelled": cancel_queued_email(job_applicant, communication)}


def set_applicant_status(
	job_applicant: str, status: str, reason: str | None = None, note: str | None = None
) -> Document:
	"""Saves the status. Turning Rejected closes open interviews; leaving it clears the reason and
	note, and reopens closed interviews."""
	doc = frappe.get_doc("Job Applicant", job_applicant)
	doc.status = status
	if status == "Rejected":
		doc.rejection_reason = reason or doc.rejection_reason
		doc.rejection_note = (note or "").strip() or doc.rejection_note
	doc.save()
	return doc


def cancel_queued_email(job_applicant: str, communication: str | None) -> bool:
	"""Drops the applicant's email if it is still waiting in the queue."""
	if not communication:
		return False
	reference = frappe.db.get_value(
		"Communication", communication, ["reference_doctype", "reference_name"], as_dict=True
	)
	if not reference or (reference.reference_doctype, reference.reference_name) != (
		"Job Applicant",
		job_applicant,
	):
		return False

	queued = frappe.get_all(
		"Email Queue", filters={"communication": communication}, fields=["name", "status"]
	)
	if not queued or any(row.status != "Not Sent" for row in queued):
		return False
	# Email Queue can only be deleted by Administrator; the row belongs to this applicant, so drop it directly
	names = [row.name for row in queued]
	frappe.db.delete("Email Queue Recipient", {"parent": ["in", names]})
	frappe.db.delete("Email Queue", {"name": ["in", names]})
	frappe.delete_doc("Communication", communication, ignore_permissions=True, force=True)
	return True


def get_email_setup() -> dict:
	"""The outgoing account hiring mail goes from, if any, and the templates HR Settings picks for it."""
	sender = frappe.db.get_value(
		"Email Account",
		{"enable_outgoing": 1},
		"email_id",
		order_by="default_outgoing desc",
	)
	if sender:
		sender = frappe.db.get_single_value("HR Settings", "hiring_sender_email") or sender
	return {
		"can_send_email": bool(sender),
		"email_sender": sender,
		"can_set_up_email": bool(frappe.has_permission("Email Account", "create")),
		"offer_email_template": frappe.db.get_single_value("HR Settings", "offer_email_template"),
		"rejection_email_template": frappe.db.get_single_value("HR Settings", "rejection_email_template"),
	}
