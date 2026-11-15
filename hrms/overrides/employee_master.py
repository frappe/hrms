# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

import frappe
from frappe import _
from frappe.model.naming import set_name_by_naming_series
from frappe.query_builder import Interval
from frappe.query_builder.functions import Count, CurDate, UnixTimestamp
from frappe.utils import add_years, cint, get_link_to_form, getdate

from erpnext.setup.doctype.employee.employee import Employee

from hrms.hr.doctype.job_applicant.job_applicant import update_stage

SELF_SERVICE_ROLES = {"Employee", "Employee Self Service"}
HR_MANAGED_FIELDS = (
	"user_id",
	"create_user_permission",
	"company",
	"leave_approver",
	"expense_approver",
	"shift_request_approver",
)


class EmployeeMaster(Employee):
	def autoname(self):
		naming_method = frappe.db.get_single_value("HR Settings", "emp_created_by")
		if not naming_method:
			frappe.throw(_("Please setup Employee Naming System in Human Resource > HR Settings"))
		else:
			if naming_method == "Naming Series":
				set_name_by_naming_series(self)
			elif naming_method == "Employee Number":
				self.name = self.employee_number
			elif naming_method == "Full Name":
				self.set_employee_name()
				self.name = self.employee_name

		self.employee = self.name

	def validate(self):
		super().validate()
		self.validate_hr_managed_fields()

	def validate_hr_managed_fields(self):
		previous = self.get_doc_before_save()
		if (
			not previous
			or self.flags.ignore_permissions
			or previous.user_id != frappe.session.user
			or self.can_manage_employees()
		):
			return

		meta = frappe.get_meta(self.doctype)
		changed = [_(meta.get_label(field)) for field in HR_MANAGED_FIELDS if self.has_value_changed(field)]
		if changed:
			frappe.throw(
				_("You cannot change {0} in your own employee record").format(", ".join(changed)),
				frappe.PermissionError,
			)

	def can_manage_employees(self):
		roles_with_write = {
			perm.role
			for perm in frappe.get_meta(self.doctype).permissions
			if perm.write and not perm.permlevel
		}
		return bool((roles_with_write - SELF_SERVICE_ROLES) & set(frappe.get_roles()))


def validate_onboarding_allows_creation(doc, method=None):
	if not (doc.is_new() and doc.get("job_offer")):
		return

	if onboarding := frappe.db.get_value(
		"Employee Onboarding", {"job_offer": doc.job_offer, "docstatus": ("!=", 2)}
	):
		frappe.get_doc("Employee Onboarding", onboarding).validate_employee_creation()


def set_onboarding_user(doc, method=None):
	if not doc.user_id and (filters := get_open_onboarding_filters(doc)):
		doc.user_id = frappe.db.get_value("Employee Onboarding", filters, "user")


def link_onboarding(doc, method=None):
	filters = get_open_onboarding_filters(doc)
	if filters and (onboarding := frappe.db.get_value("Employee Onboarding", filters)):
		frappe.get_doc("Employee Onboarding", onboarding).attach_employee(doc)


def get_open_onboarding_filters(doc) -> dict | None:
	filters = {"docstatus": ("!=", 2), "employee": ("is", "not set")}
	if doc.get("job_offer"):
		return {**filters, "job_offer": doc.job_offer}
	if doc.get("job_applicant"):
		return {**filters, "job_applicant": doc.job_applicant}
	return None


def publish_update(doc, method=None):
	import hrms

	hrms.refetch_resource("hrms:employee", doc.user_id)


def update_job_applicant_and_offer(doc, method=None):
	"""Updates Job Applicant and Job Offer status as 'Accepted' and submits them"""
	job_applicant = doc.get("job_applicant")
	job_offer = get_linked_job_offer(doc, job_applicant)

	if job_offer and job_offer.status in ("Rejected", "Cancelled"):
		frappe.msgprint(
			_(
				"Linked Job Offer {0} was {1}. Please update the Job Offer status if this hire was intended."
			).format(get_link_to_form("Job Offer", job_offer.name), frappe.bold(_(job_offer.status))),
			title=_("Job Offer Status Not Updated"),
			indicator="orange",
		)
		return

	if job_applicant:
		applicant_status_before_change = frappe.db.get_value("Job Applicant", job_applicant, "status")
		if applicant_status_before_change != "Accepted":
			frappe.db.set_value("Job Applicant", job_applicant, "status", "Accepted")
			frappe.msgprint(
				_("Updated the status of linked Job Applicant {0} to {1}").format(
					get_link_to_form("Job Applicant", job_applicant), frappe.bold(_("Accepted"))
				)
			)

	if not job_offer or job_offer.status == "Accepted":
		return

	job_offer.status = "Accepted"
	job_offer.flags.ignore_mandatory = True
	job_offer.flags.ignore_permissions = True
	job_offer.save()

	msg = _("Updated the status of Job Offer {0} for {1} to {2}").format(
		get_link_to_form("Job Offer", job_offer.name),
		frappe.bold(job_offer.applicant_name),
		frappe.bold(_("Accepted")),
	)
	if job_offer.docstatus == 0:
		msg += "<br>" + _("You may add additional details, if any, and submit the offer.")

	frappe.msgprint(msg)


def get_linked_job_offer(doc, job_applicant: str | None):
	offer_name = doc.get("job_offer")
	if not offer_name and job_applicant:
		offer_name = frappe.db.get_value(
			"Job Offer",
			{"job_applicant": job_applicant, "docstatus": ["!=", 2]},
			"name",
			order_by="creation desc",
		)
	if not offer_name:
		return None

	job_offer = frappe.get_doc("Job Offer", offer_name)
	return None if job_offer.docstatus == 2 else job_offer


def update_job_applicant_stage(doc, method=None):
	"""An employee created from (or unlinked from) a job applicant moves them to or from Hired"""
	before = doc.get_doc_before_save()
	for job_applicant in {doc.get("job_applicant"), before and before.get("job_applicant")}:
		update_stage(job_applicant)


def update_approver_role(doc, method=None):
	"""Adds relevant approver role for the user linked to Employee"""
	if doc.leave_approver:
		user = frappe.get_doc("User", doc.leave_approver)
		user.flags.ignore_permissions = True
		user.add_roles("Leave Approver")

	if doc.expense_approver:
		user = frappe.get_doc("User", doc.expense_approver)
		user.flags.ignore_permissions = True
		user.add_roles("Expense Approver")


def update_approver_user_roles(doc, method=None):
	approver_roles = set()
	if frappe.db.exists("Employee", {"leave_approver": doc.name}):
		approver_roles.add("Leave Approver")

	if frappe.db.exists("Employee", {"expense_approver": doc.name}):
		approver_roles.add("Expense Approver")

	if approver_roles:
		doc.append_roles(*approver_roles)


def update_employee_transfer(doc, method=None):
	"""Unsets Employee ID in Employee Transfer if doc is deleted"""
	if frappe.db.exists("Employee Transfer", {"new_employee_id": doc.name, "docstatus": 1}):
		emp_transfer = frappe.get_doc("Employee Transfer", {"new_employee_id": doc.name, "docstatus": 1})
		emp_transfer.db_set("new_employee_id", "")


@frappe.whitelist()
def get_timeline_data(doctype: str, name: str) -> dict:
	"""Return timeline for attendance"""
	from frappe.desk.notifications import get_open_count

	if doctype != "Employee":
		frappe.throw(_("Timeline data is only available for Employee"))

	out = {}

	frappe.has_permission("Employee", "read", name, throw=True)
	frappe.has_permission("Attendance", "read", throw=True)

	open_count = get_open_count(doctype, name)
	out["count"] = open_count["count"]

	Attendance = frappe.qb.DocType("Attendance")

	timeline_data = dict(
		(
			frappe.qb.from_(Attendance)
			.select(
				UnixTimestamp(Attendance.attendance_date),
				Count("*"),
			)
			.where(
				(Attendance.employee == name)
				& (Attendance.docstatus == 1)
				& (Attendance.attendance_date > (CurDate() - Interval(years=1)))
				& (Attendance.status.isin(["Present", "Half Day"]))
			)
			.groupby(Attendance.attendance_date)
		).run()
	)

	out["timeline_data"] = timeline_data
	return out


@frappe.whitelist()
def get_assignable_masters(company: str) -> dict[str, bool]:
	"""Return whether a submitted master exists for each gated Employee assignment action"""
	masters = {
		"Leave Policy": {"docstatus": 1},
		"Salary Structure": {"docstatus": 1, "is_active": "Yes", "company": company},
		"Shift Schedule": {"docstatus": 1},
	}

	return {
		doctype: frappe.has_permission(doctype, "select")
		and bool(frappe.get_list(doctype, filters=filters, limit=1, pluck="name"))
		for doctype, filters in masters.items()
	}


@frappe.whitelist()
def get_retirement_date(date_of_birth: str | None = None):
	if date_of_birth:
		try:
			retirement_age = cint(frappe.db.get_single_value("HR Settings", "retirement_age") or 60)
			dt = add_years(getdate(date_of_birth), retirement_age)
			return dt.strftime("%Y-%m-%d")
		except ValueError:
			# invalid date
			return
