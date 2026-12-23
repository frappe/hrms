# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


from typing import Literal

import frappe
from frappe import _
from frappe.core.doctype.user.user import get_all_roles
from frappe.model.document import Document
from frappe.model.mapper import get_mapped_doc
from frappe.utils import formatdate, get_link_to_form, get_url, now_datetime, validate_email_address
from frappe.utils.modules import get_blockable_module_names

from hrms.hr.doctype.appointment_letter_template.appointment_letter_template import get_default_template
from hrms.hr.doctype.employee_onboarding.onboarding_activities import (
	EMPLOYEE_SELF_SERVICE_ROLE,
	OnboardingActivities,
	get_extra_roles,
	get_role_profiles,
	is_finished,
	validate_nda_print_format,
	validate_required_for_employee_creation,
)
from hrms.hr.doctype.employee_request.employee_request import (
	PREBOARDING_CANDIDATE_ROLE,
	PREBOARDING_INVITE_TEMPLATE,
	PREBOARDING_ROUTE,
	get_review_fields,
)

OFFER_EMPLOYEE_FIELDS = ("branch", "employment_type", "reports_to")
USER_EMAIL_FIELDS = {"Company Email": "company_email", "Personal Email": "personal_email"}


def split_full_name(full_name: str) -> tuple[str, str, str]:
	parts = (full_name or "").split()
	if not parts:
		return "", "", ""
	if len(parts) == 1:
		return parts[0], "", ""
	if len(parts) == 2:
		return parts[0], "", parts[1]
	return parts[0], parts[1], " ".join(parts[2:])


class EmployeeOnboarding(OnboardingActivities, Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from hrms.hr.doctype.employee_boarding_activity.employee_boarding_activity import (
			EmployeeBoardingActivity,
		)

		activities: DF.Table[EmployeeBoardingActivity]
		amended_from: DF.Link | None
		appointment_letter_sent_on: DF.Datetime | None
		boarding_begins_on: DF.Date
		boarding_status: DF.Literal[
			"Pending", "Awaiting Employee Details", "Details Submitted", "In Process", "Completed"
		]
		company: DF.Link
		company_email: DF.Data | None
		date_of_joining: DF.Date
		department: DF.Link | None
		designation: DF.Link | None
		employee: DF.Link | None
		employee_boarding_template: DF.Link | None
		employee_grade: DF.Link | None
		employee_name: DF.Data
		job_applicant: DF.Link | None
		job_offer: DF.Link
		nda_sent_on: DF.Datetime | None
		notify_users_by_email: DF.Check
		personal_email: DF.Data | None
		roles_set_on: DF.Datetime | None
		user: DF.Data | None
	# end: auto-generated types

	def onload(self):
		self.set_onload("offer_defaults", self.get_offer_defaults())
		self.set_onload("appointment_letter", self.get_appointment_letter())
		self.set_onload("nda_print_format", self.get_nda_print_format())
		self.set_onload("draft_assignments", self.get_draft_assignments())
		self.set_onload("user_info", self.get_assignee_info())
		self.set_onload("user_access", self.get_user_access())
		self.set_onload("needs_sync", self.docstatus == 1 and bool(self.reconcile_activities()))
		self.set_onload("lock_reasons", self.get_lock_reasons())
		self.set_onload("can_send_email", can_send_email())

	def before_insert(self):
		self.set_template()
		if self.amended_from:
			self.clear_todos()

	def after_insert(self):
		if self.amended_from:
			self.relink_amended_records()

	def validate(self):
		self.set_employee()
		self.validate_job_offer()
		self.validate_duplicate_employee_onboarding()
		self.set_activities()
		self.validate_unique_activities()
		validate_required_for_employee_creation(self.activities)
		self.reconcile_activities()
		self.set_boarding_status()

	def on_update(self):
		self.sync_todos()

	def on_cancel(self):
		self.close_todos()

	def set_employee(self):
		if not self.employee:
			self.employee = frappe.db.get_value("Employee", {"job_offer": self.job_offer}, "name")

	def validate_job_offer(self):
		if not self.has_value_changed("job_offer"):
			return

		docstatus, status = frappe.db.get_value("Job Offer", self.job_offer, ["docstatus", "status"]) or (
			None,
			None,
		)
		if docstatus != 1 or status != "Accepted":
			frappe.throw(
				_("Job Offer {0} must be submitted and Accepted to start onboarding").format(
					frappe.bold(self.job_offer)
				)
			)

	def validate_duplicate_employee_onboarding(self):
		emp_onboarding = frappe.db.exists(
			"Employee Onboarding", {"job_offer": self.job_offer, "docstatus": ("!=", 2)}
		)
		if emp_onboarding and emp_onboarding != self.name:
			frappe.throw(
				_("Employee Onboarding: {0} already exists for Job Offer: {1}").format(
					frappe.bold(emp_onboarding), frappe.bold(self.job_offer)
				)
			)

	@frappe.whitelist(methods=["POST"])
	def create_user(
		self,
		create_user_for: str = "Company Email",
		personal_email: str | None = None,
		company_email: str | None = None,
	) -> Literal["adopted", "welcome", "preboarding"]:
		self.check_permission("write")
		self.validate_started()
		self.set_user_emails(personal_email=personal_email, company_email=company_email)

		if self.user:
			frappe.throw(_("User {0} is already linked").format(get_link_to_form("User", self.user)))

		if employee_user := self.employee and frappe.db.get_value("Employee", self.employee, "user_id"):
			self.db_set("user", employee_user)
			self.grant_employee_self_service()
			self.save_activity_states()
			return "adopted"

		fieldname = USER_EMAIL_FIELDS.get(create_user_for)
		email = fieldname and self.get(fieldname)
		if not email:
			frappe.throw(_("Set the {0} to create a user").format(frappe.bold(_(create_user_for))))

		existing = frappe.db.exists("User", email)
		user = email if existing else self.insert_user(email)
		self.db_set("user", user)
		if self.employee:
			self.link_user_to_employee()
			outcome = "welcome"
		else:
			self.start_employee_request(new_user=not existing)
			outcome = "preboarding"
		self.save_activity_states()
		return outcome

	@frappe.whitelist(methods=["POST"])
	def set_user_roles(
		self,
		assign_by: str | None = None,
		roles: list[str] | str | None = None,
		role_profiles: list[str] | str | None = None,
		module_profile: str | None = None,
		modules: list[str] | str | None = None,
	) -> None:
		self.check_permission("write")
		self.validate_started()
		if not (self.user and self.employee):
			frappe.throw(_("Create the user and the employee before setting roles"))

		if assign_by or module_profile or modules is not None:
			user = frappe.get_doc("User", self.user)
			if assign_by == "Roles":
				set_roles(user, frappe.parse_json(roles) or [])
			elif assign_by == "Role Profiles":
				set_role_profiles(user, frappe.parse_json(role_profiles) or [])
			if module_profile:
				user.module_profile = module_profile
			elif modules is not None:
				set_allowed_modules(user, frappe.parse_json(modules) or [])
			user.save()
		self.db_set("roles_set_on", now_datetime())
		self.save_activity_states()

	@frappe.whitelist(methods=["POST"])
	def send_nda(self, print_format: str, recipient: str, subject: str, message: str) -> None:
		activity = self.get_nda_activity()
		self.check_activity_permission(activity)
		self.validate_started()
		if is_finished(activity):
			frappe.throw(_("{0} is already finished").format(activity.activity_name))
		validate_email_address(recipient, throw=True)
		validate_nda_print_format(print_format)

		frappe.sendmail(
			recipients=[recipient],
			subject=subject,
			message=message,
			attachments=[
				frappe.attach_print(
					self.doctype,
					self.name,
					file_name=_("Non-Disclosure Agreement - {0}").format(self.employee_name),
					print_format=print_format,
					doc=self,
				)
			],
			reference_doctype=self.doctype,
			reference_name=self.name,
		)
		self.add_comment("Info", _("Sent the NDA to {0}").format(recipient))
		self.db_set("nda_sent_on", now_datetime())
		self.save_activity_states()

	def get_nda_activity(self):
		activity = next((row for row in self.activities if row.action == "NDA"), None)
		if not activity:
			frappe.throw(_("Add the Send NDA activity to this onboarding to send an NDA"))
		return activity

	def get_nda_print_format(self) -> str | None:
		if not self.employee_boarding_template:
			return None
		return frappe.db.get_value(
			"Employee Boarding Template", self.employee_boarding_template, "nda_print_format"
		)

	def get_user_access(self) -> dict:
		if not self.user:
			return {}
		access = {
			"roles": frappe.get_all(
				"Has Role", {"parent": self.user, "parenttype": "User"}, pluck="role", order_by="role"
			),
			"extra_roles": get_extra_roles(self.user),
			"role_profiles": get_role_profiles(self.user),
		}
		if frappe.has_permission("User", "write"):
			blocked = frappe.get_all(
				"Block Module", {"parent": self.user, "parenttype": "User"}, pluck="module"
			)
			access["modules"] = get_blockable_module_names(blocked)
			access["blocked_modules"] = blocked
			access["module_profile"] = frappe.db.get_value("User", self.user, "module_profile")
		return access

	def insert_user(self, email: str) -> str:
		first_name, middle_name, last_name = split_full_name(self.employee_name)
		user = frappe.new_doc("User")
		user.update(
			{
				"email": email,
				"first_name": first_name,
				"middle_name": middle_name,
				"last_name": last_name,
				"enabled": 1,
				"user_type": "Website User",
			}
		)
		user.flags.no_welcome_mail = True
		user.insert(ignore_permissions=True)
		return user.name

	def link_user_to_employee(self) -> None:
		employee = frappe.get_doc("Employee", self.employee)
		employee.user_id = self.user
		employee.save(ignore_permissions=True)
		self.grant_employee_self_service()
		frappe.get_doc("User", self.user).send_welcome_mail_to_user()

	def start_employee_request(self, new_user: bool) -> None:
		user = frappe.get_doc("User", self.user)
		user.append_roles(PREBOARDING_CANDIDATE_ROLE)
		user.save(ignore_permissions=True)
		if request := frappe.db.get_value("Employee Request", {"employee_onboarding": self.name}):
			frappe.db.set_value("Employee Request", request, "user", self.user)
		else:
			self.make_employee_request().insert()
		self.send_preboarding_invite(user._reset_password() if new_user else None)

	def make_employee_request(self) -> Document:
		first_name, middle_name, last_name = split_full_name(self.employee_name)
		request = frappe.new_doc("Employee Request")
		request.update(
			{
				"employee_onboarding": self.name,
				"user": self.user,
				"first_name": first_name,
				"middle_name": middle_name,
				"last_name": last_name,
				"personal_email": self.personal_email,
			}
		)
		for row in get_required_documents(self.employee_boarding_template):
			request.append("documents", row)
		return request

	def send_preboarding_invite(self, set_password_url: str | None) -> None:
		template = frappe.get_doc("Email Template", PREBOARDING_INVITE_TEMPLATE)
		email = template.get_formatted_email(
			{
				"employee_name": self.employee_name,
				"company": self.company,
				"date_of_joining": formatdate(self.date_of_joining),
				"preboarding_url": get_url(PREBOARDING_ROUTE),
			}
		)
		if set_password_url:
			email["message"] += "<p>{0}</p><p><a href='{1}'>{1}</a></p>".format(
				_("Set your password before you log in:"), set_password_url
			)
		frappe.sendmail(
			recipients=[self.user],
			subject=email["subject"],
			message=email["message"],
			reference_doctype=self.doctype,
			reference_name=self.name,
		)

	def set_user_emails(self, **emails) -> None:
		changed = {
			fieldname: email.strip()
			for fieldname, email in emails.items()
			if email and email.strip() != self.get(fieldname)
		}
		for email in changed.values():
			validate_email_address(email, throw=True)
		if changed:
			self.db_set(changed)

	def grant_employee_self_service(self) -> None:
		if not self.user:
			return

		user = frappe.get_doc("User", self.user)
		user.append_roles(EMPLOYEE_SELF_SERVICE_ROLE)
		user.save(ignore_permissions=True)

	def get_appointment_letter(self) -> str | None:
		return frappe.db.get_value("Appointment Letter", {"employee_onboarding": self.name}, "name")

	def attach_employee(self, employee: Document) -> None:
		self.db_set("employee", employee.name)
		if letter := self.get_appointment_letter():
			frappe.db.set_value("Appointment Letter", letter, "employee", employee.name)
		self.grant_employee_self_service()
		if request := self.get_employee_request():
			request.apply_to(employee.name)
		self.save_activity_states()

	def relink_amended_records(self) -> None:
		for doctype in ("Employee Request", "Appointment Letter"):
			frappe.db.set_value(
				doctype, {"employee_onboarding": self.amended_from}, "employee_onboarding", self.name
			)

	def get_employee_request(self) -> Document | None:
		name = frappe.db.get_value("Employee Request", {"employee_onboarding": self.name})
		return name and frappe.get_doc("Employee Request", name)


def set_roles(user: Document, roles: list[str]) -> None:
	listed = set(get_all_roles())
	user.role_profile_name = None
	user.set("role_profiles", [])
	user.set("roles", [row for row in user.roles if row.role not in listed])
	user.append_roles(*(role for role in roles if role in listed))


def set_allowed_modules(user: Document, allowed: list[str]) -> None:
	blocked = [module.module for module in user.block_modules]
	user.module_profile = None
	user.set(
		"block_modules",
		[{"module": module} for module in get_blockable_module_names(blocked) if module not in allowed],
	)


def set_role_profiles(user: Document, role_profiles: list[str]) -> None:
	if not role_profiles:
		frappe.throw(_("Select at least one role profile"))
	user.set("role_profiles", [{"role_profile": profile} for profile in role_profiles])


def get_required_documents(template: str | None) -> list[dict]:
	required_everywhere = frappe.get_all("Employee Document Type", {"is_required": 1}, pluck="name")
	rows = get_template_documents(template)
	for row in rows:
		row.required = row.required or row.document_type in required_everywhere
	listed = {row.document_type for row in rows}
	return rows + [
		frappe._dict(document_type=name, required=1) for name in required_everywhere if name not in listed
	]


def get_template_documents(template: str | None) -> list[dict]:
	if not template:
		return []
	return frappe.get_all(
		"Employee Boarding Document",
		fields=["document_type", "required", "description"],
		filters={"parent": template, "parenttype": "Employee Boarding Template"},
		order_by="idx",
	)


@frappe.whitelist()
def make_employee(source_name: str, target_doc: str | Document | None = None) -> Document:
	doc = frappe.get_doc("Employee Onboarding", source_name)
	doc.validate_started()
	if employee := frappe.db.exists("Employee", {"job_offer": doc.job_offer}):
		frappe.throw(
			_("Employee {0} already exists for Job Offer {1}").format(
				get_link_to_form("Employee", employee), frappe.bold(doc.job_offer)
			)
		)

	def set_missing_values(source, target):
		first_name, middle_name, last_name = split_full_name(source.employee_name)
		target.first_name = first_name
		target.middle_name = middle_name
		target.last_name = last_name
		target.personal_email = source.personal_email
		target.company_email = source.company_email
		target.user_id = source.user
		target.job_offer = source.job_offer
		target.status = "Active"
		if source.job_offer:
			target.update(
				frappe.db.get_value("Job Offer", source.job_offer, OFFER_EMPLOYEE_FIELDS, as_dict=True) or {}
			)
		request = source.get_employee_request()
		if request:
			target.update(request.get_employee_values())
		target.set_onload(
			"employee_details",
			{"fields": get_review_fields(), **(request.get_review() if request else {"documents": []})},
		)

	return get_mapped_doc(
		"Employee Onboarding",
		source_name,
		{
			"Employee Onboarding": {
				"doctype": "Employee",
				"field_map": {"employee_grade": "grade"},
				"field_no_map": ["employee_name", "amended_from", "naming_series"],
			}
		},
		target_doc,
		set_missing_values,
	)


@frappe.whitelist()
def make_appointment_letter(source_name: str, target_doc: str | Document | None = None) -> Document:
	def set_missing_values(source, target):
		target.appointment_date = source.date_of_joining
		target.applicant_email = source.company_email or source.personal_email
		target.letter_head = frappe.db.get_value("Job Offer", source.job_offer, "letter_head")
		if source.employee:
			target.address = frappe.db.get_value("Employee", source.employee, "current_address")
			target.set_shift_from_employee()
		target.appointment_letter_template = get_default_template()
		target.letter_body = target.get_template_body()

	return get_mapped_doc(
		"Employee Onboarding",
		source_name,
		{
			"Employee Onboarding": {
				"doctype": "Appointment Letter",
				"field_map": {"name": "employee_onboarding", "employee_name": "applicant_name"},
				"field_no_map": ["naming_series", "amended_from"],
			}
		},
		target_doc,
		set_missing_values,
	)


def unlink_deleted_user(user: Document, method: str | None = None) -> None:
	for name in frappe.get_all("Employee Onboarding", filters={"user": user.name}, pluck="name"):
		onboarding = frappe.get_doc("Employee Onboarding", name)
		onboarding.db_set("user", None)
		onboarding.save_activity_states()
	frappe.db.set_value("Employee Request", {"user": user.name}, "user", None)


def mark_appointment_letter_sent(onboarding: str) -> None:
	doc = frappe.get_doc("Employee Onboarding", onboarding)
	doc.db_set("appointment_letter_sent_on", now_datetime())
	doc.save_activity_states()


def reopen_appointment_letter(onboarding: str) -> None:
	doc = frappe.get_doc("Employee Onboarding", onboarding)
	doc.db_set("appointment_letter_sent_on", None)
	doc.save_activity_states()


def rename_onboarding_user(
	user: Document, method: str | None, old_name: str, new_name: str, merge: bool = False
) -> None:
	for doctype in ("Employee Onboarding", "Employee Request"):
		frappe.db.set_value(doctype, {"user": old_name}, "user", new_name, update_modified=False)


def can_send_email() -> bool:
	"""Whether invites can go out, so the Create login dialog can say so before it fails."""
	from frappe.email.doctype.email_account.email_account import EmailAccount

	return bool(EmailAccount.find_outgoing())
