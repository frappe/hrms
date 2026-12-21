# Copyright (c) 2021, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import datetime

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Avg, Coalesce, Timestamp
from frappe.utils import (
	cint,
	cstr,
	get_datetime,
	get_email_addresses,
	get_link_to_form,
	get_time,
	getdate,
	now_datetime,
)


class DuplicateInterviewRoundError(frappe.ValidationError):
	pass


INTERVIEW_MANAGER_ROLES = ("HR Manager", "HR User", "System Manager")


class Interview(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from hrms.hr.doctype.interview_detail.interview_detail import InterviewDetail

		amended_from: DF.Link | None
		average_rating: DF.Rating
		designation: DF.Link | None
		expected_average_rating: DF.Rating
		from_time: DF.Time
		interview_details: DF.Table[InterviewDetail]
		interview_summary: DF.Text | None
		interview_type: DF.Link
		job_applicant: DF.Link
		job_opening: DF.Link | None
		reminded: DF.Check
		resume_link: DF.Data | None
		scheduled_on: DF.Date
		status: DF.Literal["Pending", "Under Review", "Cleared", "Rejected", "Cancelled"]
		to_time: DF.Time
	# end: auto-generated types

	def validate(self):
		self.validate_duplicate_interview()
		self.validate_designation()
		if self.is_new() or self.has_value_changed("from_time") or self.has_value_changed("to_time"):
			validate_interview_time(self.from_time, self.to_time)
		if self.is_new() or any(
			self.has_value_changed(field) for field in ("scheduled_on", "from_time", "to_time")
		):
			self.show_overlap_warning(self.scheduled_on, self.from_time, self.to_time)

	def on_submit(self):
		if self.status not in ["Cleared", "Rejected"]:
			frappe.throw(
				_("Only Interviews with Cleared or Rejected status can be submitted."),
				title=_("Not Allowed"),
			)
		self.show_job_applicant_update_dialog()

	def on_cancel(self):
		self.db_set("status", "Cancelled")

	def validate_duplicate_interview(self):
		duplicate_interview = frappe.db.exists(
			"Interview",
			{"job_applicant": self.job_applicant, "interview_type": self.interview_type, "docstatus": 1},
		)

		if duplicate_interview:
			frappe.throw(
				_(
					"Job Applicants are not allowed to appear twice for the same Interview Type. Interview {0} already scheduled for Job Applicant {1}"
				).format(
					frappe.bold(get_link_to_form("Interview", duplicate_interview)),
					frappe.bold(self.job_applicant),
				)
			)

	def show_overlap_warning(self, scheduled_on, from_time, to_time):
		if not (scheduled_on and from_time and to_time):
			return

		Interview = frappe.qb.DocType("Interview")
		InterviewDetail = frappe.qb.DocType("Interview Detail")
		interviewers = [d.interviewer for d in self.interview_details if d.interviewer]

		panel_overlap = Interview.job_applicant == self.job_applicant
		if interviewers:
			panel_overlap |= Interview.name.isin(
				frappe.qb.from_(InterviewDetail)
				.select(InterviewDetail.parent)
				.where(
					(InterviewDetail.parenttype == "Interview")
					& (InterviewDetail.interviewer.isin(interviewers))
				)
			)

		overlap = (
			frappe.qb.from_(Interview)
			.select(Interview.name)
			.where(
				(Interview.name != (self.name or ""))
				& (Interview.docstatus != 2)
				& (Interview.status != "Cancelled")
				& (Interview.scheduled_on == getdate(scheduled_on))
				& (Interview.from_time < get_time(to_time))
				& (Interview.to_time > get_time(from_time))
				& panel_overlap
			)
			.limit(1)
		).run(pluck=True)

		if overlap:
			frappe.msgprint(
				_("This interview overlaps with {0} for the same applicant or interviewer.").format(
					get_link_to_form("Interview", overlap[0])
				),
				indicator="orange",
				title=_("Overlapping Interview"),
			)

	def validate_designation(self):
		applicant_designation = frappe.db.get_value("Job Applicant", self.job_applicant, "designation")
		if self.designation:
			if self.designation != applicant_designation:
				frappe.throw(
					_(
						"Interview Type {0} is only for Designation {1}. Job Applicant has applied for the role {2}"
					).format(self.interview_type, frappe.bold(self.designation), applicant_designation),
					exc=DuplicateInterviewRoundError,
				)
		else:
			self.designation = applicant_designation

	def show_job_applicant_update_dialog(self):
		job_applicant_status = self.get_job_applicant_status()
		if not job_applicant_status:
			return

		job_application_name = frappe.db.get_value("Job Applicant", self.job_applicant, "applicant_name")

		frappe.msgprint(
			_("Do you want to update the Job Applicant {0} as {1} based on this interview result?").format(
				frappe.bold(job_application_name), frappe.bold(job_applicant_status)
			),
			title=_("Update Job Applicant"),
			primary_action={
				"label": _("Mark as {0}").format(job_applicant_status),
				"server_action": "hrms.hr.doctype.interview.interview.update_job_applicant_status",
				"args": {"job_applicant": self.job_applicant, "status": job_applicant_status},
			},
		)

	def get_job_applicant_status(self) -> str | None:
		status_map = {"Cleared": "Accepted", "Rejected": "Rejected"}
		return status_map.get(self.status, None)

	@frappe.whitelist(methods=["POST"])
	def reschedule_interview(
		self, scheduled_on: datetime.date, from_time: datetime.time, to_time: datetime.time
	) -> None:
		self.check_permission("write")
		docstatus, status = frappe.db.get_value("Interview", self.name, ["docstatus", "status"])
		if docstatus != 0 or status != "Pending":
			frappe.throw(
				_("Only Interviews in draft with Pending status can be rescheduled."), title=_("Not Allowed")
			)

		validate_interview_time(from_time, to_time)
		self.show_overlap_warning(scheduled_on, from_time, to_time)

		if (
			getdate(scheduled_on) == getdate(self.scheduled_on)
			and get_time(from_time) == get_time(self.from_time)
			and get_time(to_time) == get_time(self.to_time)
		):
			frappe.msgprint(
				_("No changes found in timings."), indicator="orange", title=_("Interview Not Rescheduled")
			)
			return

		original_date = self.scheduled_on
		original_from_time = self.from_time
		original_to_time = self.to_time

		self.db_set({"scheduled_on": scheduled_on, "from_time": from_time, "to_time": to_time, "reminded": 0})
		self.notify_update()

		recipients = get_recipients(self.name)

		try:
			frappe.sendmail(
				recipients=recipients,
				subject=_("Interview: {0} Rescheduled").format(self.name),
				message=_("Your Interview session is rescheduled from {0} {1} - {2} to {3} {4} - {5}").format(
					original_date,
					original_from_time,
					original_to_time,
					self.scheduled_on,
					self.from_time,
					self.to_time,
				),
				reference_doctype=self.doctype,
				reference_name=self.name,
			)
		except Exception:
			frappe.msgprint(
				_(
					"Failed to send the Interview Reschedule notification. Please configure your email account."
				)
			)

		frappe.msgprint(_("Interview Rescheduled successfully"), indicator="green")

	def on_discard(self):
		self.db_set("status", "Cancelled")


def is_panel_restricted(user):
	roles = frappe.get_roles(user)
	return "Interviewer" in roles and not set(roles).intersection(INTERVIEW_MANAGER_ROLES)


def get_panel_interviews_condition(user, interview_field):
	return (
		f"{interview_field} in (select `parent` from `tabInterview Detail`"
		f" where `parenttype` = 'Interview' and `interviewer` = {frappe.db.escape(user)})"
	)


def get_permission_query_conditions(user: str | None = None) -> str:
	user = user or frappe.session.user
	if not is_panel_restricted(user):
		return ""
	return get_panel_interviews_condition(user, "`tabInterview`.`name`")


def has_permission(doc, ptype=None, user=None) -> bool:
	user = user or frappe.session.user
	if not is_panel_restricted(user):
		return True
	if doc.is_new():
		return any(d.interviewer == user for d in doc.get("interview_details", []))
	return bool(frappe.db.exists("Interview Detail", {"parent": doc.name, "interviewer": user}))


def get_feedback_permission_query_conditions(user: str | None = None) -> str:
	user = user or frappe.session.user
	if not is_panel_restricted(user):
		return ""
	return get_panel_interviews_condition(user, "`tabInterview Feedback`.`interview`")


def has_feedback_permission(doc, ptype=None, user=None) -> bool:
	user = user or frappe.session.user
	if not is_panel_restricted(user):
		return True
	return bool(frappe.db.exists("Interview Detail", {"parent": doc.interview, "interviewer": user}))


def validate_interview_time(from_time, to_time):
	if from_time and to_time and get_time(to_time) <= get_time(from_time):
		frappe.throw(_("To Time must be later than From Time."), title=_("Invalid Time"))


@frappe.whitelist()
def get_interviewers(interview_type: str) -> list[dict]:
	frappe.has_permission("Interview Type", "read", interview_type, throw=True)
	return frappe.get_all("Interviewer", filters={"parent": interview_type}, fields=["user as interviewer"])


def get_recipients(name, for_feedback=0):
	interview = frappe.get_doc("Interview", name)
	interviewers = [d.interviewer for d in interview.interview_details]

	if for_feedback:
		feedback_given_interviewers = frappe.get_all(
			"Interview Feedback", filters={"interview": name, "docstatus": 1}, pluck="interviewer"
		)
		recipients = list(
			get_email_addresses(d for d in interviewers if d not in feedback_given_interviewers)
		)
	else:
		recipients = list(get_email_addresses(interviewers))
		recipients.append(frappe.db.get_value("Job Applicant", interview.job_applicant, "email_id"))

	return recipients


@frappe.whitelist()
def get_feedback(interview: str) -> list[dict]:
	frappe.has_permission("Interview", "read", interview, throw=True)
	frappe.has_permission("Interview Feedback", "read", throw=True)
	frappe.has_permission("Interview", "read", interview, throw=True)

	interview_feedback = frappe.qb.DocType("Interview Feedback")
	employee = frappe.qb.DocType("Employee")
	user = frappe.qb.DocType("User")

	return (
		frappe.qb.from_(interview_feedback)
		.select(
			interview_feedback.name,
			interview_feedback.modified.as_("added_on"),
			interview_feedback.interviewer.as_("user"),
			interview_feedback.feedback,
			(interview_feedback.average_rating * 5).as_("total_score"),
			Coalesce(employee.employee_name, user.full_name).as_("reviewer_name"),
			employee.designation.as_("reviewer_designation"),
		)
		.left_join(employee)
		.on(interview_feedback.interviewer == employee.user_id)
		.left_join(user)
		.on(interview_feedback.interviewer == user.name)
		.where((interview_feedback.interview == interview) & (interview_feedback.docstatus == 1))
		.orderby(interview_feedback.creation)
	).run(as_dict=True)


@frappe.whitelist()
def get_skill_wise_average_rating(interview: str) -> list[dict]:
	frappe.has_permission("Interview", "read", interview, throw=True)
	skill_assessment = frappe.qb.DocType("Skill Assessment")
	interview_feedback = frappe.qb.DocType("Interview Feedback")
	return (
		frappe.qb.select(
			skill_assessment.skill,
			Avg(skill_assessment.rating).as_("rating"),
		)
		.from_(skill_assessment)
		.join(interview_feedback)
		.on(skill_assessment.parent == interview_feedback.name)
		.where((interview_feedback.interview == interview) & (interview_feedback.docstatus == 1))
		.groupby(skill_assessment.skill)
		.orderby(skill_assessment.idx)
	).run(as_dict=True)


@frappe.whitelist(methods=["POST"])
def update_job_applicant_status(status: str, job_applicant: str):
	try:
		if not job_applicant:
			frappe.throw(_("Please specify the job applicant to be updated."))

		doc = frappe.get_doc("Job Applicant", job_applicant)
		doc.status = status
		doc.save()

		frappe.msgprint(
			_("Updated the Job Applicant status to {0}").format(doc.status),
			alert=True,
			indicator="green",
		)
	except Exception:
		frappe.log_error("Failed to update Job Applicant status")
		frappe.msgprint(
			_("Failed to update the Job Applicant status"),
			alert=True,
			indicator="red",
		)


def send_interview_reminder():
	reminder_settings = frappe.db.get_value(
		"HR Settings",
		"HR Settings",
		["send_interview_reminder", "interview_reminder_template", "hiring_sender_email"],
		as_dict=True,
	)

	if not cint(reminder_settings.send_interview_reminder):
		return

	remind_before = cstr(frappe.db.get_single_value("HR Settings", "remind_before")) or "01:00:00"
	remind_before = datetime.datetime.strptime(remind_before, "%H:%M:%S")
	now = now_datetime()
	reminder_date_time = now + datetime.timedelta(
		hours=remind_before.hour, minutes=remind_before.minute, seconds=remind_before.second
	)

	Interview = frappe.qb.DocType("Interview")
	interviews = (
		frappe.qb.from_(Interview)
		.select(Interview.name)
		.where(
			(Timestamp(Interview.scheduled_on, Interview.from_time)[now:reminder_date_time])
			& (Interview.status == "Pending")
			& (Interview.reminded == 0)
			& (Interview.docstatus != 2)
		)
	).run(as_dict=True)

	interview_template = frappe.get_doc("Email Template", reminder_settings.interview_reminder_template)

	for d in interviews:
		doc = frappe.get_doc("Interview", d.name)
		context = doc.as_dict()
		message = frappe.render_template(interview_template.response, context)
		recipients = get_recipients(doc.name)

		frappe.sendmail(
			sender=reminder_settings.hiring_sender_email,
			recipients=recipients,
			subject=interview_template.subject,
			message=message,
			reference_doctype=doc.doctype,
			reference_name=doc.name,
		)

		doc.db_set("reminded", 1)


def send_daily_feedback_reminder():
	reminder_settings = frappe.db.get_value(
		"HR Settings",
		"HR Settings",
		[
			"send_interview_feedback_reminder",
			"feedback_reminder_notification_template",
			"hiring_sender_email",
		],
		as_dict=True,
	)

	if not cint(reminder_settings.send_interview_feedback_reminder):
		return

	interview_feedback_template = frappe.get_doc(
		"Email Template", reminder_settings.feedback_reminder_notification_template
	)

	Interview = frappe.qb.DocType("Interview")
	interviews = (
		frappe.qb.from_(Interview)
		.select(Interview.name)
		.where(
			(Interview.status.isin(["Pending", "Under Review"]))
			& (Interview.docstatus != 2)
			& (Timestamp(Interview.scheduled_on, Interview.to_time) <= now_datetime())
		)
	).run(pluck=True)

	for interview in interviews:
		recipients = get_recipients(interview, for_feedback=1)

		doc = frappe.get_doc("Interview", interview)
		context = doc.as_dict()

		message = frappe.render_template(interview_feedback_template.response, context)

		if len(recipients):
			frappe.sendmail(
				sender=reminder_settings.hiring_sender_email,
				recipients=recipients,
				subject=interview_feedback_template.subject,
				message=message,
				reference_doctype="Interview",
				reference_name=interview,
			)


@frappe.whitelist()
def get_expected_skill_set(interview_type: str):
	frappe.has_permission("Interview Type", "read", interview_type, throw=True)
	return frappe.get_all(
		"Expected Skill Set", filters={"parent": interview_type}, fields=["skill"], order_by="idx"
	)


@frappe.whitelist(methods=["POST"])
def create_interview_feedback(data: str | dict, interview_name: str, interviewer: str, job_applicant: str):
	import json

	data = frappe._dict(json.loads(data) if isinstance(data, str) else data)

	if frappe.session.user != interviewer:
		frappe.throw(_("Only Interviewer Are allowed to submit Interview Feedback"))

	interview_feedback = frappe.new_doc("Interview Feedback")
	interview_feedback.interview = interview_name
	interview_feedback.interviewer = interviewer
	interview_feedback.job_applicant = job_applicant

	for d in data.skill_set:
		d = frappe._dict(d)
		interview_feedback.append("skill_assessment", d)

	interview_feedback.feedback = data.feedback
	interview_feedback.result = data.result

	interview_feedback.save()
	interview_feedback.submit()

	frappe.msgprint(
		_("Interview Feedback {0} submitted successfully").format(
			get_link_to_form("Interview Feedback", interview_feedback.name)
		)
	)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_interviewer_list(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict
) -> list:
	frappe.has_permission("Interview", "read", throw=True)
	filters = [
		["Has Role", "parent", "like", f"%{txt}%"],
		["Has Role", "role", "=", "interviewer"],
		["Has Role", "parenttype", "=", "User"],
	]

	if filters and isinstance(filters, list):
		filters.extend(filters)

	return frappe.get_all(
		"Has Role",
		limit_start=start,
		limit_page_length=page_len,
		filters=filters,
		fields=["parent"],
		as_list=1,
	)


@frappe.whitelist()
def get_events(start: str, end: str, filters: str | None = None):
	"""Returns events for Gantt / Calendar view rendering.

	:param start: Start date-time.
	:param end: End date-time.
	:param filters: Filters (JSON).
	"""
	from frappe.desk.calendar import get_event_conditions

	events = []

	event_color = {
		"Pending": "#fff4f0",
		"Under Review": "#d3e8fc",
		"Cleared": "#eaf5ed",
		"Rejected": "#fce7e7",
	}

	conditions = get_event_conditions("Interview", filters)
	if panel_condition := get_permission_query_conditions():
		conditions += f" and {panel_condition}"

	# nosemgrep: frappe-semgrep-rules.rules.frappe-using-db-sql
	interviews = frappe.db.sql(
		f"""
			SELECT DISTINCT
				`tabInterview`.name, `tabInterview`.job_applicant, `tabInterview`.interview_type,
				`tabInterview`.scheduled_on, `tabInterview`.status, `tabInterview`.from_time as from_time,
				`tabInterview`.to_time as to_time
			from
				`tabInterview`
			where
				(`tabInterview`.scheduled_on between %(start)s and %(end)s)
				and docstatus != 2
				{conditions}
			""",
		{"start": start, "end": end},
		as_dict=True,
		update={"allDay": 0},
	)

	for d in interviews:
		subject_data = []
		for field in ["name", "job_applicant", "interview_type"]:
			if not d.get(field):
				continue
			subject_data.append(d.get(field))

		color = event_color.get(d.status)
		interview_data = {
			"from": get_datetime(
				"{scheduled_on} {from_time}".format(
					scheduled_on=d.scheduled_on, from_time=d.from_time or "00:00:00"
				)
			),
			"to": get_datetime(
				"{scheduled_on} {to_time}".format(
					scheduled_on=d.scheduled_on, to_time=d.to_time or "00:00:00"
				)
			),
			"name": d.name,
			"subject": "\n".join(subject_data),
			"color": color if color else "#89bcde",
		}

		events.append(interview_data)

	return events
