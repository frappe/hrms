# Copyright (c) 2021, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_link_to_form

from hrms.hr.utils import validate_active_employee


class EmployeeReferral(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amended_from: DF.Link | None
		contact_no: DF.Data | None
		current_employer: DF.Data | None
		current_job_title: DF.Data | None
		date: DF.Date
		department: DF.Link | None
		email: DF.Data
		first_name: DF.Data
		for_designation: DF.Link
		full_name: DF.Data | None
		is_applicable_for_referral_bonus: DF.Check
		last_name: DF.Data
		qualification_reason: DF.TextEditor | None
		referral_payment_status: DF.Literal["", "Unpaid", "Paid"]
		referrer: DF.Link
		referrer_name: DF.Data | None
		resume: DF.Attach | None
		resume_link: DF.Data | None
		status: DF.Literal["Pending", "In Process", "Accepted", "Rejected", "Cancelled"]
		work_references: DF.TextEditor | None
	# end: auto-generated types

	def validate(self):
		validate_active_employee(self.referrer)
		self.validate_unique_referral()
		self.set_full_name()
		self.set_status()
		self.set_referral_bonus_payment_status()

	def validate_unique_referral(self):
		if referral := frappe.db.exists(
			"Employee Referral", {"name": ("!=", self.name), "email": self.email, "docstatus": ("!=", 2)}
		):
			frappe.throw(
				_("Employee Referral {0} already exists for email: {1}").format(
					get_link_to_form("Employee Referral", referral), frappe.bold(self.email)
				),
				frappe.DuplicateEntryError,
			)

	def set_full_name(self):
		self.full_name = " ".join(filter(None, [self.first_name, self.last_name]))

	def set_status(self):
		if self.is_new() or not self.status:
			self.status = "Pending"

	def set_referral_bonus_payment_status(self):
		if not self.is_applicable_for_referral_bonus:
			self.referral_payment_status = ""
		else:
			if not self.referral_payment_status:
				self.referral_payment_status = "Unpaid"

	def on_discard(self):
		self.db_set("status", "Cancelled")


@frappe.whitelist(methods=["POST"])
def create_job_applicant(source_name: str, target_doc: str | Document | None = None) -> Document:
	emp_ref = frappe.get_doc("Employee Referral", source_name)
	emp_ref.check_permission("write")

	if emp_ref.docstatus != 1 or emp_ref.status != "Pending":
		frappe.throw(
			_("Job Applicant can only be created from a submitted Employee Referral with Pending status")
		)

	if existing := frappe.db.exists("Job Applicant", {"employee_referral": emp_ref.name}):
		frappe.throw(
			_("Job Applicant {0} already exists for this Employee Referral").format(
				get_link_to_form("Job Applicant", existing)
			),
			frappe.DuplicateEntryError,
		)

	job_applicant = frappe.new_doc("Job Applicant")
	job_applicant.source = "Employee Referral"
	job_applicant.employee_referral = emp_ref.name
	job_applicant.status = "Applied"
	job_applicant.designation = emp_ref.for_designation
	open_openings = frappe.get_all(
		"Job Opening",
		filters={"designation": emp_ref.for_designation, "status": "Open"},
		pluck="name",
		limit=2,
	)
	if len(open_openings) == 1:
		job_applicant.job_title = open_openings[0]
	job_applicant.applicant_name = emp_ref.full_name
	job_applicant.email_id = emp_ref.email
	job_applicant.phone_number = emp_ref.contact_no
	job_applicant.resume_attachment = emp_ref.resume
	job_applicant.resume_link = emp_ref.resume_link
	job_applicant.save()

	frappe.msgprint(
		_("Job Applicant {0} created successfully.").format(
			get_link_to_form("Job Applicant", job_applicant.name)
		),
		title=_("Success"),
		indicator="green",
	)

	emp_ref.db_set("status", "In Process")

	return job_applicant


@frappe.whitelist(methods=["POST"])
def reject_referral(source_name: str) -> Document:
	emp_ref = frappe.get_doc("Employee Referral", source_name)
	emp_ref.check_permission("write")

	if emp_ref.docstatus != 1:
		frappe.throw(_("Submit the Employee Referral before rejecting it."))
	if emp_ref.status != "Pending":
		frappe.throw(_("Only a Pending Employee Referral can be rejected."))

	emp_ref.db_set("status", "Rejected")

	return emp_ref


@frappe.whitelist()
def create_additional_salary(employee_referral: str) -> Document:
	doc = frappe.get_doc("Employee Referral", employee_referral)
	doc.check_permission("read")

	if existing := frappe.db.exists(
		"Additional Salary",
		{"ref_doctype": doc.doctype, "ref_docname": doc.name, "docstatus": ("!=", 2)},
	):
		frappe.throw(
			_("Additional Salary {0} already exists for this Employee Referral").format(
				get_link_to_form("Additional Salary", existing)
			),
			frappe.DuplicateEntryError,
		)

	frappe.has_permission("Additional Salary", "create", throw=True)
	additional_salary = frappe.new_doc("Additional Salary")
	additional_salary.employee = doc.referrer
	additional_salary.company = frappe.db.get_value("Employee", doc.referrer, "company")
	additional_salary.overwrite_salary_structure_amount = 0
	additional_salary.ref_doctype = doc.doctype
	additional_salary.ref_docname = doc.name
	return additional_salary
