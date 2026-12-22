# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors and contributors
# For license information, please see license.txt


from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.core.doctype.communication.communication import update_parent_document_on_communication
from frappe.core.doctype.document_share_key.document_share_key import is_expired
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
from frappe.model.document import Document
from frappe.model.mapper import get_mapped_doc
from frappe.query_builder.functions import Sum
from frappe.rate_limiter import rate_limit
from frappe.utils import (
	cint,
	escape_html,
	flt,
	get_link_to_form,
	get_url,
	get_weekday,
	get_weekdays,
	getdate,
	nowdate,
	parse_addr,
	split_emails,
	to_timedelta,
)

import hrms
from hrms.hr.doctype.appointment_letter.appointment_letter import get_working_hours
from hrms.hr.doctype.interview.interview import close_open_interviews, restore_interviews
from hrms.hr.doctype.job_applicant.job_applicant import (
	get_email_setup,
	set_applicant_status,
	update_linked_statuses,
)


class JobOffer(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from hrms.hr.doctype.job_offer_component.job_offer_component import JobOfferComponent
		from hrms.hr.doctype.job_offer_term.job_offer_term import JobOfferTerm
		from hrms.hr.doctype.leave_policy_detail.leave_policy_detail import LeavePolicyDetail

		amended_from: DF.Link | None
		applicant_email: DF.Data
		accepted_on: DF.Date | None
		applicant_name: DF.Data
		base: DF.Currency
		branch: DF.Link | None
		calculate_component_amount_from: DF.Literal["", "Base and Variable", "CTC"]
		company: DF.Link
		ctc: DF.Currency
		ctc_breakup: DF.Table[JobOfferComponent]
		currency: DF.Link | None
		date_of_joining: DF.Date | None
		department: DF.Link | None
		designation: DF.Link
		employment_type: DF.Link | None
		end_time: DF.Time | None
		grade: DF.Link | None
		gross: DF.Currency
		holiday_list: DF.Link | None
		job_applicant: DF.Link | None
		job_offer_term_template: DF.Link | None
		leave_allocations: DF.Table[LeavePolicyDetail]
		leave_policy: DF.Link | None
		letter_head: DF.Link | None
		notice_number_of_days: DF.Int
		notice_period_during_probation: DF.Int
		offer_date: DF.Date
		offer_letter_print_format: DF.Link | None
		offer_terms: DF.Table[JobOfferTerm]
		offer_valid_till: DF.Date | None
		probation_period_days: DF.Int
		reports_to: DF.Link | None
		salary_structure: DF.Link | None
		select_terms: DF.Link | None
		shift_type: DF.Link | None
		signature: DF.AttachImage | None
		start_time: DF.Time | None
		status: DF.Literal["Draft", "Ready to Send", "Awaiting Response", "Accepted", "Rejected", "Cancelled"]
		terms: DF.TextEditor | None
		total_public_holidays: DF.Int
		variable: DF.Currency
		weekly_off_days: DF.Data | None
		working_hours: DF.Float
	# end: auto-generated types

	def onload(self):
		employee = frappe.db.get_value("Employee", {"job_offer": self.name}, "name") or ""
		self.set_onload("employee", employee)

		onboarding = (
			frappe.db.get_value(
				"Employee Onboarding", {"job_offer": self.name, "docstatus": ("!=", 2)}, "name"
			)
			or ""
		)
		self.set_onload("employee_onboarding", onboarding)
		self.set_onload(
			"offer_letter_sent",
			bool(
				frappe.db.exists(
					"Communication",
					{
						"reference_doctype": "Job Offer",
						"reference_name": self.name,
						"sent_or_received": "Sent",
					},
				)
			),
		)

	def validate(self):
		self.set_status()
		self.set_accepted_on()
		self.validate_vacancies()
		self.validate_duplicate_job_offer()
		self.set_compensation()
		self.set_leave_details()
		self.set_working_hours()

	def set_accepted_on(self):
		"""The day the offer turned Accepted, which time to hire counts to. A move back clears it."""
		if self.status != "Accepted":
			self.accepted_on = None
		elif not self.accepted_on:
			self.accepted_on = getdate()

	def set_status(self):
		if self.docstatus == 0 and self.status in (None, "", "Ready to Send", "Awaiting Response"):
			self.status = "Draft"
		elif self.docstatus == 1 and self.status in (None, "", "Draft"):
			self.status = "Ready to Send"

	def on_communication_update(self, communication):
		if (
			self.docstatus == 1
			and self.status == "Ready to Send"
			and communication.communication_type == "Communication"
			and communication.sent_or_received == "Sent"
			and self.is_addressed_to_applicant(communication)
			and self.has_permission("email")
		):
			self.db_set("status", "Awaiting Response")

		update_parent_document_on_communication(communication)

	def is_addressed_to_applicant(self, communication) -> bool:
		recipients = {parse_addr(email)[1].lower() for email in split_emails(communication.recipients or "")}
		return (self.applicant_email or "").lower() in recipients

	def set_leave_details(self):
		self.set("leave_allocations", get_leave_allocations(self.leave_policy))

		if not self.holiday_list_changed():
			return

		summary = get_holiday_summary(self.holiday_list)
		self.weekly_off_days = summary["weekly_off_days"]
		self.total_public_holidays = summary["total_public_holidays"]

	def set_working_hours(self):
		if (
			self.start_time not in (None, "")
			and self.end_time not in (None, "")
			and (not self.working_hours or self.shift_times_changed())
		):
			self.working_hours = get_working_hours(self.start_time, self.end_time)

	def shift_times_changed(self) -> bool:
		previous = self.doc_before_save()
		if not previous:
			return False

		return any(
			to_timedelta(self.get(field)) != to_timedelta(previous.get(field))
			for field in ("start_time", "end_time")
		)

	def holiday_list_changed(self) -> bool:
		previous = self.doc_before_save()

		return not previous or previous.holiday_list != self.holiday_list

	def validate_duplicate_job_offer(self):
		duplicate = frappe.db.exists(
			"Job Offer",
			{
				"applicant_email": self.applicant_email,
				"docstatus": ["!=", 2],
				"status": ["not in", ["Rejected", "Cancelled"]],
				"name": ["!=", self.name],
			},
		)
		if duplicate:
			frappe.throw(
				_("Job Offer {0} already exists for {1}").format(
					get_link_to_form("Job Offer", duplicate), frappe.bold(self.applicant_email)
				)
			)

	def set_compensation(self):
		if not self.salary_structure or not self.calculate_component_amount_from:
			if self.salary_structure:
				self.ctc = 0
			self.gross = 0
			self.set("ctc_breakup", [])
			return

		if not self.compensation_inputs_changed():
			return

		details = compute_compensation(self)

		self.base = details["base"]
		self.ctc = details["ctc"]
		self.gross = details["gross"]
		self.set("ctc_breakup", details["components"])

	def compensation_inputs_changed(self) -> bool:
		if not self.ctc_breakup:
			return True

		previous = self.doc_before_save()
		if not previous:
			return True

		driver = "ctc" if self.calculate_component_amount_from == "CTC" else "base"
		fieldnames = (*COMPENSATION_INPUTS, driver, *shared_regional_fieldnames(self))

		return any(not _same_input(self.get(f), previous.get(f)) for f in fieldnames)

	def doc_before_save(self):
		previous = self.get_doc_before_save()
		if not previous:
			self.load_doc_before_save()
			previous = self.get_doc_before_save()

		return previous

	def validate_vacancies(self):
		staffing_plan = get_staffing_plan_detail(self.designation, self.company, self.offer_date)
		check_vacancies = frappe.get_single("HR Settings").check_vacancies
		if staffing_plan and check_vacancies:
			job_offers = self.get_job_offer(staffing_plan.from_date, staffing_plan.to_date)
			if not staffing_plan.get("vacancies") or cint(staffing_plan.vacancies) - len(job_offers) <= 0:
				error_variable = "for " + frappe.bold(self.designation)
				if staffing_plan.get("parent"):
					error_variable = frappe.bold(get_link_to_form("Staffing Plan", staffing_plan.parent))

				frappe.throw(_("There are no vacancies under staffing plan {0}").format(error_variable))

	def on_change(self):
		if self.docstatus == 1:
			# an answered offer ends the interviews; the closed ones are kept for an Undo. Closed before
			# a decline rejects the applicant, which would otherwise close them without this list
			reviewed_status = {"Accepted": "Cleared", "Rejected": "Rejected"}.get(self.status)
			if reviewed_status and self.job_applicant:
				self.flags.closed_interviews = close_open_interviews(self.job_applicant, reviewed_status)
			update_job_applicant(self.status, self.job_applicant)

		update_linked_statuses(self)

	def after_delete(self):
		update_linked_statuses(self)

	def before_update_after_submit(self):
		if self.status not in OFFER_STATUSES:
			frappe.throw(
				_("Offer status must be Ready to Send, Awaiting Response, Accepted or Rejected."),
				title=_("Not Allowed"),
			)
		self.set_accepted_on()

	def on_cancel(self):
		"""A cancelled decline no longer rejects the applicant. A cancelled acceptance needs nothing
		here: the status rules move them out of Hired."""
		if not self.job_applicant or self.status != "Rejected":
			return

		if frappe.db.get_value("Job Applicant", self.job_applicant, "status") == "Rejected":
			frappe.set_value("Job Applicant", self.job_applicant, "status", "Shortlisted")

	def get_job_offer(self, from_date, to_date):
		"""Returns job offer created during a time period"""
		return frappe.get_all(
			"Job Offer",
			filters={
				"offer_date": ["between", (from_date, to_date)],
				"designation": self.designation,
				"company": self.company,
				"docstatus": 1,
			},
			fields=["name"],
		)

	def on_discard(self):
		self.db_set("status", "Cancelled")


OFFER_ANSWERS = ("Accepted", "Rejected")
# the answer a button in the offer email opens its response page on
OFFER_LINK_ANSWERS = {"accept": "Accepted", "decline": "Rejected"}
OFFER_RESPONSE_ROUTE = "job_offer_response"
DEFAULT_OFFER_PRINT_FORMAT = "Job Offer Classic"
DECLINED_OFFER = "Declined offer"
OFFER_STATUSES = ("Ready to Send", "Awaiting Response", *OFFER_ANSWERS)
# where each submitted offer status may go; the reverse moves are the Undo of a change
OFFER_TRANSITIONS = {
	"Ready to Send": ("Awaiting Response", *OFFER_ANSWERS),
	"Awaiting Response": ("Ready to Send", *OFFER_ANSWERS),
	"Accepted": ("Ready to Send", "Awaiting Response"),
	"Rejected": ("Ready to Send", "Awaiting Response"),
}


@frappe.whitelist(methods=["POST"])
def set_offer_answer(
	job_offer: str,
	status: str,
	applicant_status: str | None = None,
	closed_interviews: str | list | None = None,
) -> dict:
	"""Moves a submitted offer to Awaiting Response (sent), Accepted or Rejected (declined).

	Saving runs the offer's own hooks, which also set the applicant's status and close their open
	interviews. For an undo, pass the `previous_applicant_status` and `closed_interviews` the answer
	returned so the applicant and the interviews go back as well."""
	frappe.has_permission("Job Offer", "write", doc=job_offer, throw=True)
	return apply_offer_answer(
		frappe.get_doc("Job Offer", job_offer), status, applicant_status, closed_interviews
	)


def apply_offer_answer(doc, status, applicant_status=None, closed_interviews=None) -> dict:
	validate_offer_move(doc, status)

	previous_status = doc.status
	previous_applicant_status = (
		frappe.db.get_value("Job Applicant", doc.job_applicant, "status") if doc.job_applicant else None
	)
	doc.status = status
	doc.save()
	if applicant_status and doc.job_applicant and previous_applicant_status != applicant_status:
		set_applicant_status(doc.job_applicant, applicant_status)
	if doc.job_applicant:
		restore_interviews(doc.job_applicant, frappe.parse_json(closed_interviews) or [])
	return {
		"previous_status": previous_status,
		"previous_applicant_status": previous_applicant_status,
		"closed_interviews": doc.flags.closed_interviews or [],
	}


def validate_offer_move(offer, status):
	if status not in OFFER_STATUSES:
		frappe.throw(
			_("Offer status must be Ready to Send, Awaiting Response, Accepted or Rejected."),
			frappe.ValidationError,
		)
	if offer.docstatus != 1:
		frappe.throw(_("Only a submitted offer can be answered."), frappe.ValidationError)
	if status not in OFFER_TRANSITIONS.get(offer.status, ()):
		frappe.throw(
			_("The offer is {0}, so it can't be set to {1}.").format(offer.status, status),
			frappe.ValidationError,
		)


@frappe.whitelist(methods=["GET"])
def get_sender_account() -> dict:
	"""The outgoing account hiring mail goes from (the one the reject email uses), if any."""
	frappe.has_permission("Job Applicant", throw=True)
	return get_email_setup()


def get_offer_response_url(job_offer: str, answer: str | None = None) -> str:
	"""The page where the candidate confirms their answer, for the Accept and Decline buttons of offer
	email templates. Opening it changes nothing, so a mail scanner that opens links can't answer."""
	if not job_offer or not frappe.db.exists("Job Offer", job_offer):
		return ""
	offer = frappe.get_doc("Job Offer", job_offer)
	offer.check_permission("write")
	params = {"offer": offer.name, "key": get_offer_response_key(offer)}
	if answer in OFFER_LINK_ANSWERS:
		params["answer"] = answer
	return get_url(f"/{OFFER_RESPONSE_ROUTE}?" + urlencode(params))


def get_offer_response_key(offer: "JobOffer") -> str:
	"""A share key that lasts until the offer's Valid Till date, or the system's share link expiry
	when it has none. Reused while it lasts long enough, so every email of the offer has the same link."""
	valid_till = offer.offer_valid_till and getdate(offer.offer_valid_till)
	if not valid_till or valid_till < getdate():
		valid_till = None
	key = frappe.db.get_value(
		"Document Share Key",
		{
			"reference_doctype": "Job Offer",
			"reference_docname": offer.name,
			"expires_on": [">=", valid_till or getdate()],
		},
		"key",
		order_by="expires_on desc",
	)
	return key or offer.get_document_share_key(expires_on=valid_till)


def get_offer_for_response(job_offer: str | None, key: str | None) -> "JobOffer | None":
	"""The offer a response link opens, or None when the link is wrong or has expired."""
	# the page reads them from the request as sent, where a list would match any key as a filter
	if not (isinstance(job_offer, str) and isinstance(key, str) and job_offer and key):
		return None
	share_key = frappe.db.get_value(
		"Document Share Key",
		{"reference_doctype": "Job Offer", "reference_docname": job_offer, "key": key},
		["name", "expires_on"],
		as_dict=True,
	)
	if not share_key or is_expired(share_key.expires_on):
		return None
	return frappe.get_doc("Job Offer", job_offer)


def get_offer_response_state(offer: "JobOffer") -> str:
	"""open: the candidate can answer. answered, expired (past Valid Till) or closed (draft or cancelled)."""
	if offer.docstatus != 1 or offer.status not in OFFER_STATUSES:
		return "closed"
	if offer.status in OFFER_ANSWERS:
		return "answered"
	if offer.offer_valid_till and getdate(offer.offer_valid_till) < getdate():
		return "expired"
	return "open"


def get_offer_letter_url(offer: "JobOffer", key: str) -> str:
	return "/printview?" + urlencode(
		{
			"doctype": "Job Offer",
			"name": offer.name,
			"format": offer.offer_letter_print_format or DEFAULT_OFFER_PRINT_FORMAT,
			"key": key,
		}
	)


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=10, seconds=60 * 60)
def respond_to_offer(job_offer: str, key: str, answer: str) -> str:
	"""The candidate's answer from the response page. The link's key stands in for a login, so the
	offer and what it moves on (the applicant, open interviews) are saved as Administrator."""
	offer = get_offer_for_response(job_offer, key)
	if not offer:
		frappe.throw(_("This link is invalid or has expired."), title=_("Link Expired"))
	if answer not in OFFER_ANSWERS:
		frappe.throw(_("Choose to accept or decline the offer."), title=_("Invalid Answer"))
	if get_offer_response_state(offer) != "open":
		frappe.throw(
			_("This offer can no longer be answered here. Please contact {0}.").format(offer.company),
			title=_("Offer Closed"),
		)

	previous_session, previous_form_dict = frappe._dict(frappe.session), frappe.local.form_dict
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser -- the share key checked above stands in for a login, restored in finally
	frappe.set_user("Administrator")
	try:
		offer.flags.updater_reference = {"label": _("via offer email response")}
		apply_offer_answer(offer, answer)
		message = (
			_("{0} accepted the offer from the offer email.")
			if answer == "Accepted"
			else _("{0} declined the offer from the offer email.")
		).format(escape_html(offer.applicant_name))
		enqueue_create_notification(
			offer.owner,
			{
				"type": "Alert",
				"document_type": "Job Offer",
				"document_name": offer.name,
				"subject": message,
				"from_user": "Administrator",
			},
		)
		email_offer_owner(offer, answer)
	finally:
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser -- the share key checked above stands in for a login, restored in finally
		frappe.set_user(previous_session.user)
		frappe.local.session.update(previous_session)
		frappe.local.form_dict = previous_form_dict
	return answer


def email_offer_owner(offer, answer):
	"""Emails the person who made the offer: the candidate answered from the offer email, so the next
	step is theirs, and the link opens the applicant on the Hiring Pipeline page."""
	if offer.owner in ("Administrator", "Guest"):
		return
	recipient = frappe.db.get_value("User", {"name": offer.owner, "enabled": 1}, "email")
	if not recipient:
		return

	name = escape_html(offer.applicant_name)
	opening = frappe.db.get_value("Job Applicant", offer.job_applicant, "job_title")
	status = "hired" if answer == "Accepted" else "rejected"
	route = (
		f"/desk/hiring/{opening}/{status}/{offer.job_applicant}"
		if opening
		else f"/desk/job-offer/{offer.name}"
	)
	if answer == "Accepted":
		subject = _("{0} accepted the job offer").format(offer.applicant_name)
		next_step = _("{0} is now hired. Start their onboarding when you are ready.").format(name)
	else:
		subject = _("{0} declined the job offer").format(offer.applicant_name)
		next_step = _("{0} is now rejected with the reason Declined offer.").format(name)
	answered = escape_html(_("{0} answered the offer from the offer email.").format(offer.applicant_name))
	link = escape_html(get_url(route))
	label = escape_html(_("Open in Hiring Pipeline"))
	message = f"<p>{answered}</p><p>{next_step}</p><p><a href='{link}'>{label}</a></p>"
	frappe.sendmail(
		recipients=[recipient],
		subject=subject,
		message=message,
		reference_doctype="Job Offer",
		reference_name=offer.name,
	)


def update_job_applicant(status, job_applicant):
	"""An accepted offer hires the applicant, a declined one rejects them."""
	applicant_status = {"Accepted": "Hired", "Rejected": "Rejected"}.get(status)
	if not (job_applicant and applicant_status):
		return

	values = {"status": applicant_status}
	if status == "Rejected":
		# the candidate said no; keep a reason someone gave before
		has_reason = frappe.db.get_value("Job Applicant", job_applicant, "rejection_reason")
		reasons = (frappe.get_meta("Job Applicant").get_options("rejection_reason") or "").split("\n")
		if not has_reason and DECLINED_OFFER in reasons:
			values["rejection_reason"] = DECLINED_OFFER
	frappe.set_value("Job Applicant", job_applicant, values)


def get_staffing_plan_detail(designation, company, offer_date):
	spd = frappe.qb.DocType("Staffing Plan Detail")
	sp = frappe.qb.DocType("Staffing Plan")

	detail = (
		frappe.qb.from_(spd)
		.inner_join(sp)
		.on(spd.parent == sp.name)
		.select(
			spd.parent,
			sp.from_date.as_("from_date"),
			sp.to_date.as_("to_date"),
			sp.name,
			Sum(spd.vacancies).as_("vacancies"),
			spd.designation,
		)
		.distinct()
		.where(
			(sp.docstatus == 1)
			& (spd.designation == designation)
			& (sp.company == company)
			& (sp.from_date <= offer_date)
			& (offer_date <= sp.to_date)
		)
		.groupby(spd.parent, sp.from_date, sp.to_date, sp.name, spd.designation)
	).run(as_dict=1)

	return frappe._dict(detail[0]) if (detail and detail[0].parent) else None


@frappe.whitelist()
def make_employee(source_name: str, target_doc: str | Document | None = None):
	def set_missing_values(source, target):
		target.personal_email = source.applicant_email
		target.first_name = source.applicant_name
		target.job_offer = source.name

	doc = get_mapped_doc(
		"Job Offer",
		source_name,
		{
			"Job Offer": {
				"doctype": "Employee",
				"field_map": {"applicant_name": "employee_name", "offer_date": "scheduled_confirmation_date"},
			}
		},
		target_doc,
		set_missing_values,
	)
	return doc


def build_prospective_assignment(offer):
	structure_currency = frappe.get_cached_value("Salary Structure", offer.salary_structure, "currency")
	from_date = offer.date_of_joining or offer.offer_date or nowdate()

	prospective_employee = frappe.new_doc("Employee")
	prospective_employee.company = offer.company
	prospective_employee.department = offer.department
	prospective_employee.designation = offer.designation
	prospective_employee.grade = offer.grade
	prospective_employee.branch = offer.branch
	prospective_employee.employment_type = offer.employment_type
	prospective_employee.date_of_joining = from_date

	assignment = frappe.new_doc("Salary Structure Assignment")
	assignment.employee = prospective_employee
	assignment.salary_structure = offer.salary_structure
	assignment.company = offer.company
	assignment.currency = offer.currency or structure_currency
	assignment.variable = flt(offer.variable)
	assignment.from_date = from_date
	assignment.department = offer.department
	assignment.designation = offer.designation
	assignment.grade = offer.grade

	copy_regional_config(offer, assignment)

	return assignment


def _same_input(current, previous) -> bool:
	if isinstance(current, int | float) or isinstance(previous, int | float):
		return flt(current) == flt(previous)

	return str(current or "") == str(previous or "")


COMPENSATION_INPUTS = (
	"salary_structure",
	"calculate_component_amount_from",
	"variable",
	"company",
	"grade",
	"branch",
	"employment_type",
	"department",
	"designation",
	"date_of_joining",
	"offer_date",
)


def shared_regional_fieldnames(offer) -> list[str]:
	offer_fieldnames = {df.fieldname for df in offer.meta.fields}

	return [
		df.fieldname
		for df in frappe.get_meta("Salary Structure Assignment").get("fields", {"is_custom_field": 1})
		if df.fieldtype not in frappe.model.no_value_fields and df.fieldname in offer_fieldnames
	]


def copy_regional_config(offer, assignment) -> None:
	for fieldname in shared_regional_fieldnames(offer):
		assignment.set(fieldname, offer.get(fieldname))


@hrms.allow_regional
def get_components_left_out_of_offer() -> tuple[str, ...]:
	return ()


def get_breakup_rows(assignment, periods: int, total_ctc: float) -> list[dict]:
	rows_by_type = assignment.get_evaluated_components()

	def row(label, per_cycle: float, is_summary: int) -> dict:
		return {
			"fixed_components": label,
			"per_cycle": flt(per_cycle),
			"yearly": flt(per_cycle * periods),
			"currency": assignment.currency,
			"is_summary": is_summary,
		}

	def payable(component_type) -> list:
		return [
			r for r in rows_by_type[component_type] if not r.statistical_component and flt(r.default_amount)
		]

	earnings = payable("earnings")
	left_out = set(get_components_left_out_of_offer())
	employer_contributions = payable("employer_contributions")
	shown_contributions = [r for r in employer_contributions if r.salary_component not in left_out]

	if not earnings and not employer_contributions:
		return []

	gross = flt(assignment.annual_gross_earning) / periods
	deductions = sum(flt(r.default_amount) for r in payable("deductions") if not r.do_not_include_in_total)

	breakup = [row(r.salary_component, flt(r.default_amount), 0) for r in earnings]
	breakup.append(row(_("Gross Pay"), gross, 1))
	breakup += [row(r.salary_component, flt(r.default_amount), 0) for r in shown_contributions]
	ctc_label = (
		_("Total Cost to Company (CTC)* (Includes Statutory Contributions)")
		if len(shown_contributions) < len(employer_contributions)
		else _("Total Cost to Company (CTC)")
	)
	breakup.append(row(ctc_label, flt(total_ctc) / periods, 1))
	breakup.append(row(_("Take Home* (Income Tax applicable as per IT Act)"), gross - deductions, 1))

	return breakup


def compute_compensation(offer) -> dict:
	from hrms.payroll.doctype.salary_structure_assignment.salary_structure_assignment import (
		PERIODS_PER_YEAR,
	)
	from hrms.payroll.utils import CTC_SOLVER_TOLERANCE

	empty = {
		"base": flt(offer.base),
		"ctc": 0.0,
		"gross": 0.0,
		"components": [],
		"ctc_adjusted": False,
	}
	if not offer.salary_structure or not offer.calculate_component_amount_from:
		return empty

	assignment = build_prospective_assignment(offer)

	ctc_adjusted = False

	if offer.calculate_component_amount_from == "CTC":
		target_ctc = flt(offer.ctc)
		if target_ctc <= 0:
			return empty

		base, total_ctc = _resolve_base_for_target(assignment, flt(offer.base), target_ctc)
		ctc_adjusted = abs(total_ctc - target_ctc) > CTC_SOLVER_TOLERANCE
	else:
		base = flt(offer.base)
		if not base:
			return empty

		assignment.base = base
		assignment.calculate_ctc_and_gross()
		total_ctc = flt(assignment.ctc)

	assignment.base = base
	frequency = frappe.get_cached_value("Salary Structure", offer.salary_structure, "payroll_frequency")
	periods = PERIODS_PER_YEAR.get(frequency, 12)

	return {
		"base": base,
		"ctc": total_ctc,
		"gross": flt(assignment.annual_gross_earning) / periods,
		"components": get_breakup_rows(assignment, periods, total_ctc),
		"ctc_adjusted": ctc_adjusted,
	}


def _resolve_base_for_target(assignment, base: float, target_ctc: float) -> tuple[float, float]:
	from hrms.payroll.utils import CTC_SOLVER_TOLERANCE, solve_base_for_ctc

	if base:
		assignment.base = base
		assignment.calculate_ctc_and_gross()
		if abs(flt(assignment.ctc) - target_ctc) <= CTC_SOLVER_TOLERANCE:
			return base, flt(assignment.ctc)

	return solve_base_for_ctc(assignment, target_ctc)


@frappe.whitelist()
def get_compensation_details(offer: str | dict) -> dict:
	frappe.has_permission("Job Offer", throw=True)

	offer = frappe.parse_json(offer)
	offer["doctype"] = "Job Offer"

	if offer.get("salary_structure"):
		frappe.has_permission("Salary Structure", doc=offer["salary_structure"], throw=True)

	return compute_compensation(frappe.get_doc(offer))


@frappe.whitelist()
def get_offer_acceptance_rate(company: str | None = None, department: str | None = None):
	frappe.has_permission("Job Offer", throw=True)

	filters = {"docstatus": 1}
	if company:
		filters["company"] = company
	if department:
		filters["department"] = department

	total_offers = len(frappe.get_list("Job Offer", filters=filters, pluck="name"))

	filters["status"] = "Accepted"
	total_accepted = len(frappe.get_list("Job Offer", filters=filters, pluck="name"))

	return {
		"value": flt(total_accepted) / flt(total_offers) * 100 if total_offers else 0,
		"fieldtype": "Percent",
	}


@frappe.whitelist()
def get_leave_allocations(leave_policy: str | None = None) -> list[dict]:
	frappe.has_permission("Job Offer", throw=True)

	if not leave_policy:
		return []

	LeavePolicyDetail = frappe.qb.DocType("Leave Policy Detail")
	LeaveType = frappe.qb.DocType("Leave Type")

	return (
		frappe.qb.from_(LeavePolicyDetail)
		.join(LeaveType)
		.on(LeavePolicyDetail.leave_type == LeaveType.name)
		.select(LeavePolicyDetail.leave_type, LeavePolicyDetail.annual_allocation)
		.where(
			(LeavePolicyDetail.parent == leave_policy)
			& (LeavePolicyDetail.parenttype == "Leave Policy")
			& (LeaveType.is_lwp == 0)
		)
		.orderby(LeavePolicyDetail.idx)
	).run(as_dict=True)


@frappe.whitelist()
def get_holiday_summary(holiday_list: str | None = None) -> dict:
	frappe.has_permission("Job Offer", throw=True)

	if not holiday_list:
		return {"weekly_off_days": "", "total_public_holidays": 0}

	holidays = frappe.get_all(
		"Holiday",
		filters={"parent": holiday_list, "parenttype": "Holiday List"},
		fields=["holiday_date", "weekly_off"],
	)
	weekdays = get_weekdays()
	off_days = {get_weekday(holiday.holiday_date) for holiday in holidays if holiday.weekly_off}

	return {
		"weekly_off_days": ", ".join(_(day) for day in sorted(off_days, key=weekdays.index)),
		"total_public_holidays": sum(1 for holiday in holidays if not holiday.weekly_off),
	}


@frappe.whitelist()
def make_employee_onboarding(source_name: str, target_doc: str | Document | None = None):
	def set_missing_values(source, target):
		target.personal_email = source.applicant_email
		target.boarding_begins_on = source.date_of_joining

	return get_mapped_doc(
		"Job Offer",
		source_name,
		{
			"Job Offer": {
				"doctype": "Employee Onboarding",
				"field_map": {
					"name": "job_offer",
					"applicant_name": "employee_name",
					"grade": "employee_grade",
				},
			}
		},
		target_doc,
		set_missing_values,
	)


@frappe.whitelist(methods=["POST"])
def create_employee_onboarding(
	job_offer: str, boarding_begins_on: str, date_of_joining: str | None = None
) -> str:
	onboarding = make_employee_onboarding(job_offer)
	onboarding.date_of_joining = onboarding.date_of_joining or date_of_joining
	onboarding.boarding_begins_on = boarding_begins_on
	onboarding.insert()
	return onboarding.name
