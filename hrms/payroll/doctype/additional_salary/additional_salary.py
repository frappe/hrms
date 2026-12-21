# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe import _, bold
from frappe.model.document import Document
from frappe.utils import comma_and, date_diff, flt, fmt_money, formatdate, get_link_to_form, getdate

from hrms.hr.doctype.employee_advance.employee_advance import get_advance_return_balance
from hrms.hr.utils import validate_active_employee


class AdditionalSalary(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amended_from: DF.Link | None
		amount: DF.Currency
		company: DF.Link
		currency: DF.Link
		deduct_full_tax_on_selected_payroll_date: DF.Check
		department: DF.Link | None
		disabled: DF.Check
		employee: DF.Link
		employee_name: DF.Data | None
		from_date: DF.Date | None
		is_recurring: DF.Check
		naming_series: DF.Literal["HR-ADS-.YY.-.MM.-"]
		overwrite_salary_structure_amount: DF.Check
		payroll_date: DF.Date | None
		ref_docname: DF.DynamicLink | None
		ref_doctype: DF.Link | None
		salary_component: DF.Link
		to_date: DF.Date | None
		type: DF.Data | None
	# end: auto-generated types

	def before_validate(self):
		if self.is_recurring:
			self.payroll_date = None
		else:
			self.from_date = None
			self.to_date = None

	def on_submit(self):
		self.update_employee_referral()

	def on_cancel(self):
		self.update_employee_referral(cancel=True)

	def validate(self):
		validate_active_employee(self.employee)
		self.validate_dates()
		self.validate_salary_structure()
		self.validate_recurring_additional_salary_overlap()
		self.validate_employee_referral()
		self.validate_duplicate_additional_salary()
		self.validate_tax_component_overwrite()
		self.validate_accrual_component()

		if self.amount < 0:
			frappe.throw(_("Amount should not be less than zero"))

		if self.ref_doctype == "Employee Advance":
			self.validate_employee_advance_return()

	def validate_salary_structure(self):
		salary_structure, currency = frappe.db.get_value(
			"Salary Structure Assignment",
			{
				"employee": self.employee,
				"docstatus": 1,
				"from_date": ["<=", self.payroll_date or self.from_date],
			},
			["salary_structure", "currency"],
			order_by="from_date desc",
		) or (None, None)

		if not salary_structure:
			frappe.throw(
				_("There is no Salary Structure assigned to {0}. First assign a Salary Structure.").format(
					self.employee
				)
			)

		if self.currency and currency and self.currency != currency:
			frappe.throw(
				_(
					"Currency {0} must be the same as the currency {1} of the employee's Salary Structure Assignment"
				).format(frappe.bold(self.currency), frappe.bold(currency)),
				title=_("Invalid Currency"),
			)

		self._payroll_frequency = frappe.db.get_value(
			"Salary Structure", salary_structure, "payroll_frequency"
		)

		if self.overwrite_salary_structure_amount:
			is_structure_component = frappe.db.get_value(
				"Salary Detail",
				{
					"parenttype": "Salary Structure",
					"parent": salary_structure,
					"salary_component": self.salary_component,
				},
			)

			if not is_structure_component:
				self.overwrite_salary_structure_amount = 0
				frappe.msgprint(
					_(
						"Overwrite Salary Structure Amount is disabled as the Salary Component: {0} not part of the Salary Structure: {1}"
					).format(self.salary_component, salary_structure)
				)

	def validate_recurring_additional_salary_overlap(self):
		if self.is_recurring:
			AdditionalSalary = frappe.qb.DocType("Additional Salary")

			overlapping = (
				frappe.qb.from_(AdditionalSalary)
				.select(
					AdditionalSalary.name,
					AdditionalSalary.ref_doctype,
					AdditionalSalary.ref_docname,
					AdditionalSalary.overwrite_salary_structure_amount,
				)
				.where(
					(AdditionalSalary.employee == self.employee)
					& (AdditionalSalary.name != self.name)
					& (AdditionalSalary.docstatus == 1)
					& (AdditionalSalary.is_recurring == 1)
					& (AdditionalSalary.salary_component == self.salary_component)
					& (AdditionalSalary.to_date >= self.from_date)
					& (AdditionalSalary.from_date <= self.to_date)
					& (AdditionalSalary.disabled == 0)
				)
			).run(as_dict=True)

			additional_salaries = [d.name for d in overlapping if not self.is_separate_advance_return(d)]

			if additional_salaries:
				frappe.throw(
					_(
						"Additional Salary: {0} already exist for Salary Component: {1} for period {2} and {3}"
					).format(
						bold(comma_and(additional_salaries)),
						bold(self.salary_component),
						bold(formatdate(self.from_date)),
						bold(formatdate(self.to_date)),
					)
				)

	def is_separate_advance_return(self, other: dict) -> bool:
		"""Returns against different employee advances are deducted in separate salary slip rows,
		each booked against its own advance, so they can be scheduled over the same period"""
		return bool(
			self.ref_doctype == other.ref_doctype == "Employee Advance"
			and self.ref_docname
			and other.ref_docname
			and self.ref_docname != other.ref_docname
			# two overwriting rows of the same component cannot coexist in a salary slip
			and not self.overwrite_salary_structure_amount
			and not other.overwrite_salary_structure_amount
		)

	def validate_dates(self):
		date_of_joining, relieving_date = frappe.db.get_value(
			"Employee", self.employee, ["date_of_joining", "relieving_date"]
		)

		self.validate_from_to_dates("from_date", "to_date")

		if self.is_recurring and not (self.from_date and self.to_date):
			frappe.throw(_("From and to dates are madatory for recurring type additional salaries."))
		elif (not self.is_recurring) and (not self.payroll_date):
			frappe.throw(_("Payroll date is mandatory for non-recurring type additional salaries."))

		if date_of_joining:
			if self.payroll_date and getdate(self.payroll_date) < getdate(date_of_joining):
				frappe.throw(_("Payroll date can not be less than employee's joining date."))
			elif self.from_date and getdate(self.from_date) < getdate(date_of_joining):
				frappe.throw(_("From date can not be less than employee's joining date."))

		if relieving_date:
			if self.to_date and getdate(self.to_date) > getdate(relieving_date):
				frappe.throw(_("To date can not be greater than employee's relieving date."))
			if self.payroll_date and getdate(self.payroll_date) > getdate(relieving_date):
				frappe.throw(_("Payroll date can not be greater than employee's relieving date."))

	def validate_employee_referral(self):
		if self.ref_doctype == "Employee Referral":
			referral_details = frappe.db.get_value(
				"Employee Referral",
				self.ref_docname,
				["is_applicable_for_referral_bonus", "status"],
				as_dict=1,
			)

			if not referral_details.is_applicable_for_referral_bonus:
				frappe.throw(
					_("Employee Referral {0} is not applicable for referral bonus.").format(self.ref_docname)
				)

			if self.type == "Deduction":
				frappe.throw(_("Earning Salary Component is required for Employee Referral Bonus."))

			if referral_details.status != "Accepted":
				frappe.throw(
					_(
						"Additional Salary for referral bonus can only be created against Employee Referral with status {0}"
					).format(frappe.bold(_("Accepted")))
				)

			if existing := frappe.db.exists(
				"Additional Salary",
				{
					"ref_doctype": self.ref_doctype,
					"ref_docname": self.ref_docname,
					"docstatus": 1,
					"name": ("!=", self.name),
				},
			):
				frappe.throw(
					_(
						"Referral bonus for Employee Referral {0} is already added in Additional Salary {1}"
					).format(self.ref_docname, get_link_to_form("Additional Salary", existing))
				)

	def validate_duplicate_additional_salary(self):
		if not self.overwrite_salary_structure_amount:
			return

		start_date, end_date = self.get_payroll_period_dates()
		AdditionalSalary = frappe.qb.DocType("Additional Salary")
		existing_additional_salary = (
			(
				frappe.qb.from_(AdditionalSalary)
				.select(AdditionalSalary.name)
				.where(
					(AdditionalSalary.name != self.name)
					& (AdditionalSalary.salary_component == self.salary_component)
					& (AdditionalSalary.employee == self.employee)
					& (AdditionalSalary.overwrite_salary_structure_amount == 1)
					& (AdditionalSalary.docstatus == 1)
					& (AdditionalSalary.disabled == 0)
					& (
						(
							(AdditionalSalary.is_recurring == 0)
							& (AdditionalSalary.payroll_date[start_date:end_date])
						)
						| (
							(AdditionalSalary.is_recurring == 1)
							& (AdditionalSalary.from_date <= end_date)
							& (AdditionalSalary.to_date >= start_date)
						)
					)
				)
			)
			.limit(1)
			.run(pluck=True)
		)

		if existing_additional_salary:
			msg = _(
				"Additional Salary for this salary component with {0} enabled already exists for this date"
			).format(frappe.bold(_("Overwrite Salary Structure Amount")))
			msg += "<br><br>"
			msg += _("Reference: {0}").format(
				get_link_to_form("Additional Salary", existing_additional_salary)
			)
			frappe.throw(msg, title=_("Duplicate Overwritten Salary"))

	def get_payroll_period_dates(self) -> tuple:
		from hrms.payroll.doctype.payroll_entry.payroll_entry import get_start_end_dates

		start_date = getdate(self.from_date if self.is_recurring else self.payroll_date)
		end_date = getdate(self.to_date if self.is_recurring else self.payroll_date)

		frequency = getattr(self, "_payroll_frequency", None)
		if frequency in ("Monthly", "Bimonthly"):
			start_date = getdate(get_start_end_dates(frequency, start_date, self.company).start_date)
			end_date = getdate(get_start_end_dates(frequency, end_date, self.company).end_date)

		return start_date, end_date

	def validate_tax_component_overwrite(self):
		if not frappe.db.get_value(
			"Salary Component", self.salary_component, "variable_based_on_taxable_salary"
		):
			return

		if self.overwrite_salary_structure_amount:
			frappe.msgprint(
				_(
					"This will overwrite the tax component {0} in the salary slip and tax won't be calculated based on the Income Tax Slabs"
				).format(frappe.bold(self.salary_component)),
				title=_("Warning"),
				indicator="orange",
			)
		else:
			msg = _("{0} has {1} enabled").format(
				get_link_to_form("Salary Component", self.salary_component),
				frappe.bold(_("Variable Based On Taxable Salary")),
			)
			msg += "<br><br>" + _(
				"To overwrite the salary component amount for a tax component, please enable {0}"
			).format(frappe.bold(_("Overwrite Salary Structure Amount")))
			frappe.throw(msg, title=_("Invalid Additional Salary"))

	def validate_accrual_component(self):
		if frappe.db.get_value("Salary Component", self.salary_component, "accrual_component"):
			frappe.msgprint(
				_(
					"{0} is an Accrual Component and this will be recorded as a payout in Employee Benefits Ledger"
				).format(frappe.bold(self.salary_component)),
				title=_("Warning"),
				indicator="orange",
			)

	def validate_employee_advance_return(self):
		if self.ref_doctype != "Employee Advance" or not self.ref_docname:
			return

		precision = self.precision("amount")
		advance = frappe.get_doc("Employee Advance", self.ref_docname)

		if advance.employee != self.employee:
			frappe.throw(
				_("Employee Advance {0} belongs to {1}, not {2}").format(
					get_link_to_form("Employee Advance", self.ref_docname),
					bold(advance.employee),
					bold(self.employee),
				),
				title=_("Invalid Employee Advance"),
			)

		balance = get_advance_return_balance(advance, exclude_additional_salary=self.name)
		scheduled_deductions = balance.scheduled_deductions
		remaining_return_amount = balance.remaining_return_amount

		if flt(self.amount, precision) <= remaining_return_amount:
			return

		pending_scheduled = balance.pending_scheduled_amount

		if pending_scheduled > 0:
			msg = _(
				"Employee Advance {0} has {1} available for return. {2} has already been scheduled for deduction in {3}."
			).format(
				get_link_to_form("Employee Advance", self.ref_docname),
				fmt_money(remaining_return_amount, currency=self.currency),
				fmt_money(pending_scheduled, currency=self.currency),
				comma_and([get_link_to_form("Additional Salary", d.name) for d in scheduled_deductions]),
			)
		else:
			msg = _(
				"The amount exceeds the available balance for Employee Advance {0}. Available amount for return: {1}."
			).format(
				get_link_to_form("Employee Advance", self.ref_docname),
				fmt_money(remaining_return_amount, currency=self.currency),
			)

		frappe.throw(msg, title=_("Amount Exceeds Available Balance"))

	def update_employee_referral(self, cancel=False):
		if self.ref_doctype == "Employee Referral":
			status = "Paid"
			if cancel and not frappe.db.exists(
				"Additional Salary",
				{
					"ref_doctype": self.ref_doctype,
					"ref_docname": self.ref_docname,
					"docstatus": 1,
					"name": ("!=", self.name),
				},
			):
				status = "Unpaid"
			frappe.db.set_value("Employee Referral", self.ref_docname, "referral_payment_status", status)

	def get_amount(self, sal_start_date, sal_end_date):
		start_date = getdate(sal_start_date)
		end_date = getdate(sal_end_date)
		total_days = date_diff(getdate(self.to_date), getdate(self.from_date)) + 1
		amount_per_day = self.amount / total_days
		if getdate(sal_start_date) <= getdate(self.from_date):
			start_date = getdate(self.from_date)
		if getdate(sal_end_date) > getdate(self.to_date):
			end_date = getdate(self.to_date)
		no_of_days = date_diff(getdate(end_date), getdate(start_date)) + 1
		return amount_per_day * no_of_days

	def before_update_after_submit(self):
		if not self.disabled:
			self.validate_recurring_additional_salary_overlap()


def get_additional_salaries(employee, start_date, end_date, component_type):
	from frappe.query_builder import Criterion

	comp_type = "Earning" if component_type == "earnings" else "Deduction"

	additional_sal = frappe.qb.DocType("Additional Salary")
	component_field = additional_sal.salary_component.as_("component")
	overwrite_field = additional_sal.overwrite_salary_structure_amount.as_("overwrite")

	additional_salary_list = (
		frappe.qb.from_(additional_sal)
		.select(
			additional_sal.name,
			component_field,
			additional_sal.type,
			additional_sal.amount,
			additional_sal.is_recurring,
			overwrite_field,
			additional_sal.deduct_full_tax_on_selected_payroll_date,
			additional_sal.ref_doctype,
		)
		.where(
			(additional_sal.employee == employee)
			& (additional_sal.docstatus == 1)
			& (additional_sal.type == comp_type)
			& (additional_sal.disabled == 0)
		)
		.where(
			Criterion.any(
				[
					Criterion.all(
						[  # is recurring and additional salary dates fall within the payroll period
							additional_sal.is_recurring == 1,
							additional_sal.from_date <= end_date,
							additional_sal.to_date >= start_date,
						]
					),
					Criterion.all(
						[  # is not recurring and additional salary's payroll date falls within the payroll period
							additional_sal.is_recurring == 0,
							additional_sal.payroll_date[start_date:end_date],
						]
					),
				]
			)
		)
		.run(as_dict=True)
	)

	additional_salaries = []
	components_to_overwrite = []

	for d in additional_salary_list:
		if d.overwrite:
			if d.component in components_to_overwrite:
				frappe.throw(
					_(
						"Multiple Additional Salaries with overwrite property exist for Salary Component {0} between {1} and {2}."
					).format(frappe.bold(d.component), start_date, end_date),
					title=_("Error"),
				)

			components_to_overwrite.append(d.component)

		additional_salaries.append(d)

	return additional_salaries
