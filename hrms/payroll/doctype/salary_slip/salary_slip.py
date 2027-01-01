# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt


import datetime
import re

import frappe
from frappe import _, msgprint
from frappe.model.document import Document
from frappe.model.naming import make_autoname
from frappe.query_builder import Order
from frappe.query_builder.functions import Count, Sum
from frappe.utils import (
	add_days,
	ceil,
	cint,
	cstr,
	date_diff,
	floor,
	flt,
	format_datetime,
	formatdate,
	get_first_day,
	get_last_day,
	get_link_to_form,
	getdate,
	money_in_words,
	rounded,
)
from frappe.utils.background_jobs import enqueue

import erpnext
from erpnext.accounts.utils import get_fiscal_year
from erpnext.utilities.transaction_base import TransactionBase

import hrms
from hrms.hr.utils import validate_active_employee
from hrms.payroll.doctype.additional_salary.additional_salary import get_additional_salaries
from hrms.payroll.doctype.employee_benefit_ledger.employee_benefit_ledger import (
	create_employee_benefit_ledger_entry,
	delete_employee_benefit_ledger_entry,
)
from hrms.payroll.doctype.income_tax_slab.income_tax_slab import calculate_tax_by_tax_slab
from hrms.payroll.doctype.payroll_entry.payroll_entry import get_salary_withholdings, get_start_end_dates
from hrms.payroll.doctype.payroll_period.payroll_period import (
	get_payroll_period,
	get_period_factor,
)
from hrms.payroll.doctype.salary_slip.salary_slip_loan_utils import (
	cancel_loan_repayment_entry,
	make_loan_repayment_entry,
	process_loan_interest_accrual_and_demand,
	set_loan_repayment,
)
from hrms.payroll.utils import (
	COMPONENT_EVAL_GLOBALS,
	COMPONENT_PARENTFIELDS,
	SALARY_COMPONENT_VALUES,
	_safe_eval,
	get_component_eval_context,
	throw_error_message,
)
from hrms.utils.holiday_list import (
	get_holiday_dates_between,
	get_holiday_list_ranges_for_employee,
	get_holidays_in_ranges_map,
)

# cache keys
HOLIDAYS_BETWEEN_DATES = "holidays_between_dates"
LEAVE_TYPE_MAP = "leave_type_map"
TAX_COMPONENTS_BY_COMPANY = "tax_components_by_company"

# fraction of a working day contributed by a holiday marked as half day
HALF_DAY_HOLIDAY_FRACTION = 0.5

# copied from the salary structure to a new component row on the slip
COMPONENT_ROW_FLAGS = (
	"depends_on_payment_days",
	"salary_component",
	"abbr",
	"do_not_include_in_total",
	"do_not_include_in_accounts",
	"accrual_component",
	"is_tax_applicable",
	"is_flexible_benefit",
	"variable_based_on_taxable_salary",
	"exempted_from_income_tax",
)


class SalarySlip(TransactionBase):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from hrms.payroll.doctype.employee_benefit_detail.employee_benefit_detail import EmployeeBenefitDetail
		from hrms.payroll.doctype.salary_detail.salary_detail import SalaryDetail
		from hrms.payroll.doctype.salary_slip_leave.salary_slip_leave import SalarySlipLeave
		from hrms.payroll.doctype.salary_slip_timesheet.salary_slip_timesheet import SalarySlipTimesheet

		absent_days: DF.Float
		accrued_benefits: DF.Table[EmployeeBenefitDetail]
		amended_from: DF.Link | None
		annual_taxable_amount: DF.Currency
		bank_account_no: DF.Data | None
		bank_name: DF.Data | None
		base_gross_pay: DF.Currency
		base_gross_year_to_date: DF.Currency
		base_hour_rate: DF.Currency
		base_month_to_date: DF.Currency
		base_net_pay: DF.Currency
		base_rounded_total: DF.Currency
		base_total_deduction: DF.Currency
		base_total_in_words: DF.Data | None
		base_year_to_date: DF.Currency
		branch: DF.Link | None
		company: DF.Link
		ctc: DF.Currency
		currency: DF.Link
		current_month_income_tax: DF.Currency
		current_payroll_period: DF.Link | None
		deduct_tax_for_unsubmitted_tax_exemption_proof: DF.Check
		deductions: DF.Table[SalaryDetail]
		deductions_before_tax_calculation: DF.Currency
		department: DF.Link | None
		designation: DF.Link | None
		earnings: DF.Table[SalaryDetail]
		employee: DF.Link
		employee_name: DF.ReadOnly
		employer_contributions: DF.Table[SalaryDetail]
		end_date: DF.Date | None
		exchange_rate: DF.Float
		future_income_tax_deductions: DF.Currency
		gross_pay: DF.Currency
		gross_year_to_date: DF.Currency
		hour_rate: DF.Currency
		income_from_other_sources: DF.Currency
		income_tax_deducted_till_date: DF.Currency
		journal_entry: DF.Link | None
		leave_details: DF.Table[SalarySlipLeave]
		leave_without_pay: DF.Float
		letter_head: DF.Link | None
		mode_of_payment: DF.Literal[None]
		month_to_date: DF.Currency
		net_pay: DF.Currency
		non_taxable_earnings: DF.Currency
		payment_days: DF.Float
		payroll_entry: DF.Link | None
		payroll_frequency: DF.Literal["", "Monthly", "Fortnightly", "Bimonthly", "Weekly", "Daily"]
		posting_date: DF.Date
		rounded_total: DF.Currency
		salary_slip_based_on_timesheet: DF.Check
		salary_structure: DF.Link
		salary_withholding: DF.Link | None
		salary_withholding_cycle: DF.Data | None
		standard_tax_exemption_amount: DF.Currency
		start_date: DF.Date | None
		status: DF.Literal["Draft", "Submitted", "Cancelled", "Withheld"]
		tax_exemption_declaration: DF.Currency
		timesheets: DF.Table[SalarySlipTimesheet]
		total_deduction: DF.Currency
		total_earnings: DF.Currency
		total_in_words: DF.Data | None
		total_income_tax: DF.Currency
		total_working_days: DF.Float
		total_working_hours: DF.Float
		unmarked_days: DF.Float
		year_to_date: DF.Currency
	# end: auto-generated types

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.whitelisted_globals = COMPONENT_EVAL_GLOBALS.copy()

	@property
	def default_series(self):
		return f"Sal Slip/{self.employee}/.#####"

	def autoname(self):
		if not self.has_custom_naming_series:
			self.name = make_autoname(self.default_series)

	@property
	def has_custom_naming_series(self):
		return frappe.db.exists(
			"Property Setter",
			{
				"doc_type": "Salary Slip",
				"property": "autoname",
			},
		)

	@property
	def joining_date(self):
		return frappe.get_cached_value(
			"Employee",
			self.employee,
			"date_of_joining",
		)

	@property
	def relieving_date(self):
		return frappe.get_cached_value(
			"Employee",
			self.employee,
			"relieving_date",
		)

	@property
	def payroll_period(self):
		return get_payroll_period(self.start_date, self.end_date, self.company)

	@property
	def actual_start_date(self):
		if self.joining_date and getdate(self.start_date) < self.joining_date <= getdate(self.end_date):
			return self.joining_date

		return self.start_date

	@property
	def actual_end_date(self):
		if self.relieving_date and getdate(self.start_date) <= self.relieving_date < getdate(self.end_date):
			return self.relieving_date

		return self.end_date

	def onload(self):
		if salary_revision := self.get_salary_revision():
			self.set_onload("salary_revision", salary_revision)

	def get_salary_revision(self) -> dict | None:
		"""Return the Salary Structure Assignments that start during this pay period, with the dates
		and amounts each one pays, or None. The assignment details are only for users who can edit
		Salary Structure Assignments."""
		self._period_slips = self.get_period_slips(validate=False)
		if not self._period_slips:
			return None

		show_assignment_details = frappe.has_permission("Salary Structure Assignment", "write")
		periods = []
		for slip in self._period_slips:
			assignment = slip._salary_structure_assignment
			period = {
				"from_date": assignment.period_start_date,
				"to_date": assignment.period_end_date,
				"total_working_days": slip.total_working_days,
				"leave_without_pay": slip.leave_without_pay,
				"absent_days": slip.absent_days,
				"payment_days": slip.payment_days,
			}
			if show_assignment_details:
				period.update(
					{
						"salary_structure_assignment": assignment.name,
						"salary_structure": slip.salary_structure,
						"base": assignment.base,
					}
				)
			periods.append(period)

		return {
			"effective_dates": [period["from_date"] for period in periods[1:]],
			"periods": periods,
			"components": self.get_salary_component_split(),
			"show_assignment_details": show_assignment_details,
		}

	def get_salary_component_split(self) -> list[dict]:
		"""Return what each assignment pays for each structure component. The income tax component
		is left out, because it is calculated on the whole slip."""
		split = []
		for component_type in COMPONENT_PARENTFIELDS:
			for salary_component, component in self.get_period_components(component_type).items():
				if component.row.variable_based_on_taxable_salary or not component.amount:
					continue

				precision = component.row.precision("amount")
				amounts = [flt(amount, precision) for amount in component.amounts[:-1]]
				# the latest assignment takes the rounding difference, so the parts add up to the total
				amounts.append(flt(component.amount - sum(amounts), precision))
				split.append(
					{
						"component_type": component_type,
						"salary_component": salary_component,
						"amounts": amounts,
						"amount": component.amount,
					}
				)

		return split

	def validate(self):
		self.check_salary_withholding()
		self.status = self.get_status()
		validate_active_employee(self.employee)
		self.validate_dates()
		self.check_existing()

		if self.payroll_frequency:
			self.get_date_details()

		if not (len(self.get("earnings")) or len(self.get("deductions"))):
			# get details from salary structure
			self.get_emp_and_working_day_details()
		else:
			self.get_working_days_details(lwp=self.leave_without_pay)

		self.set_salary_structure_assignment()
		self.calculate_net_pay()
		self.compute_year_to_date()
		self.compute_month_to_date()
		self.compute_component_wise_year_to_date()

		self.add_leave_balances()

		max_working_hours = frappe.db.get_single_value(
			"Payroll Settings", "max_working_hours_against_timesheet"
		)
		if max_working_hours:
			if self.salary_slip_based_on_timesheet and (self.total_working_hours > int(max_working_hours)):
				frappe.msgprint(
					_("Total working hours should not be greater than max working hours {0}").format(
						max_working_hours
					),
					alert=True,
				)

		if self.payroll_period and not self.current_payroll_period:
			self.current_payroll_period = self.payroll_period.name

	def check_salary_withholding(self):
		withholding = get_salary_withholdings(self.start_date, self.end_date, self.employee)
		if withholding:
			self.salary_withholding = withholding[0].salary_withholding
			self.salary_withholding_cycle = withholding[0].salary_withholding_cycle
		else:
			self.salary_withholding = None

	def set_net_total_in_words(self):
		doc_currency = self.currency
		company_currency = erpnext.get_company_currency(self.company)
		total = self.net_pay if self.is_rounding_total_disabled() else self.rounded_total
		base_total = self.base_net_pay if self.is_rounding_total_disabled() else self.base_rounded_total
		self.total_in_words = money_in_words(total, doc_currency)
		self.base_total_in_words = money_in_words(base_total, company_currency)

	def on_update(self):
		self.publish_update()

	def on_submit(self):
		if self.net_pay < 0:
			frappe.throw(_("Net Pay cannot be less than 0"))
		else:
			self.set_status()
			self.update_status(self.name)

			make_loan_repayment_entry(self)

			if not frappe.flags.via_payroll_entry and not frappe.flags.in_patch:
				email_salary_slip = cint(
					frappe.db.get_single_value("Payroll Settings", "email_salary_slip_to_employee")
				)
				if email_salary_slip:
					self.email_salary_slip()

		self.update_payment_status_for_gratuity_and_leave_encashment()
		self.create_benefits_ledger_entry()

	def update_payment_status_for_gratuity_and_leave_encashment(self):
		additional_salary_docs = frappe.db.get_all(
			"Additional Salary",
			filters={
				"payroll_date": ("between", [self.start_date, self.end_date]),
				"employee": self.employee,
				"ref_doctype": ["in", ["Gratuity", "Leave Encashment"]],
				"docstatus": 1,
			},
			fields=["ref_doctype", "ref_docname", "name"],
		)

		if not additional_salary_docs:
			return

		status = "Paid" if self.docstatus == 1 else "Unpaid"
		earnings = {entry.additional_salary for entry in self.earnings}

		for additional_salary in additional_salary_docs:
			if additional_salary.name in earnings:
				frappe.db.set_value(
					additional_salary.ref_doctype, additional_salary.ref_docname, "status", status
				)

	def create_benefits_ledger_entry(self):
		if self.benefit_ledger_components:
			args = {
				"payroll_period": self.payroll_period.name,
				"benefit_ledger_components": self.benefit_ledger_components,
				"benefit_details_parent": self.benefit_details_parent,
				"benefit_details_doctype": self.benefit_details_doctype,
			}
			create_employee_benefit_ledger_entry(self, args)

	def on_cancel(self):
		self.set_status()
		self.update_status()
		self.update_payment_status_for_gratuity_and_leave_encashment()
		delete_employee_benefit_ledger_entry("salary_slip", self.name)

		cancel_loan_repayment_entry(self)
		self.delete_unsent_emails()
		self.publish_update()

	def delete_unsent_emails(self):
		"""Remove queued salary slip emails, which are held until the posting date and carry the old PDF."""
		unsent_emails = frappe.get_all(
			"Email Queue",
			filters={"reference_doctype": self.doctype, "reference_name": self.name, "status": "Not Sent"},
			pluck="name",
		)
		if not unsent_emails:
			return

		frappe.db.delete("Email Queue Recipient", {"parent": ("in", unsent_emails)})
		frappe.db.delete("Email Queue", {"name": ("in", unsent_emails)})

	def publish_update(self):
		employee_user = frappe.db.get_value("Employee", self.employee, "user_id", cache=True)
		if not employee_user:
			return

		frappe.publish_realtime(
			event="hrms:update_salary_slips",
			message={"employee": self.employee},
			user=employee_user,
			after_commit=True,
		)

	def on_trash(self):
		from frappe.model.naming import revert_series_if_last

		if not self.has_custom_naming_series:
			revert_series_if_last(self.default_series, self.name)

		delete_employee_benefit_ledger_entry("salary_slip", self.name)
		self.delete_unsent_emails()

	def get_status(self):
		if self.docstatus == 2:
			return "Cancelled"
		else:
			if self.salary_withholding:
				return "Withheld"
			elif self.docstatus == 0:
				return "Draft"
			elif self.docstatus == 1:
				return "Submitted"

	def validate_dates(self):
		self.validate_from_to_dates("start_date", "end_date")

		if not self.joining_date:
			frappe.throw(
				_("Please set the Date Of Joining for employee {0}").format(frappe.bold(self.employee_name))
			)

		if date_diff(self.end_date, self.joining_date) < 0:
			frappe.throw(_("Cannot create Salary Slip for Employee joining after Payroll Period"))

		if self.relieving_date and date_diff(self.relieving_date, self.start_date) < 0:
			frappe.throw(_("Cannot create Salary Slip for Employee who has left before Payroll Period"))

	def is_rounding_total_disabled(self):
		return cint(frappe.db.get_single_value("Payroll Settings", "disable_rounded_total"))

	def check_existing(self):
		if not self.salary_slip_based_on_timesheet:
			ss = frappe.qb.DocType("Salary Slip")
			query = (
				frappe.qb.from_(ss)
				.select(ss.name)
				.where(
					(ss.start_date == self.start_date)
					& (ss.end_date == self.end_date)
					& (ss.docstatus != 2)
					& (ss.employee == self.employee)
					& (ss.name != self.name)
				)
			)

			if self.payroll_entry:
				query = query.where(ss.payroll_entry == self.payroll_entry)

			ret_exist = query.run()

			if ret_exist:
				frappe.throw(
					_("Salary Slip of employee {0} already created for this period").format(self.employee)
				)
		else:
			for data in self.timesheets:
				if frappe.db.get_value("Timesheet", data.time_sheet, "status") == "Payrolled":
					frappe.throw(
						_("Salary Slip of employee {0} already created for time sheet {1}").format(
							self.employee, data.time_sheet
						)
					)

	def get_date_details(self):
		if not self.end_date:
			date_details = get_start_end_dates(self.payroll_frequency, self.start_date or self.posting_date)
			self.start_date = date_details.start_date
			self.end_date = date_details.end_date

	@frappe.whitelist()
	def get_emp_and_working_day_details(self) -> None:
		"""First time, load all the components from salary structure"""
		if self.employee:
			self.set("earnings", [])
			self.set("deductions", [])
			self.set("employer_contributions", [])
			if hasattr(self, "loans"):
				self.set("loans", [])

			if self.payroll_frequency:
				self.get_date_details()

			self.validate_dates()

			# getin leave details
			self.get_working_days_details()
			struct = self.check_sal_struct()

			if struct:
				from hrms.payroll.doctype.salary_structure.salary_structure import make_salary_slip

				timesheet_config = self._get_ssa_doc().get_timesheet_config()
				self.salary_slip_based_on_timesheet = timesheet_config.based_on_timesheet
				if self.salary_slip_based_on_timesheet:
					self._timesheet_component = timesheet_config.timesheet_component
					self.set_time_sheet()
					self.add_timesheet_earning_component(timesheet_config)
				make_salary_slip(self.salary_structure, self)

			process_loan_interest_accrual_and_demand(self)

	def set_time_sheet(self):
		# caller (get_emp_and_working_day_details) gates this on salary_slip_based_on_timesheet
		self.set("timesheets", [])

		Timesheet = frappe.qb.DocType("Timesheet")
		timesheets = (
			frappe.qb.from_(Timesheet)
			.select(Timesheet.star)
			.where(
				(Timesheet.employee == self.employee)
				& (Timesheet.start_date.between(self.start_date, self.end_date))
				& (
					(Timesheet.status == "Submitted")
					| (Timesheet.status == "Billed")
					| (Timesheet.status == "Partially Billed")
				)
			)
		).run(as_dict=1)

		for data in timesheets:
			self.append("timesheets", {"time_sheet": data.name, "working_hours": data.total_hours})

	def check_sal_struct(self):
		ss = frappe.qb.DocType("Salary Structure")
		ssa = frappe.qb.DocType("Salary Structure Assignment")

		query = (
			frappe.qb.from_(ssa)
			.join(ss)
			.on(ssa.salary_structure == ss.name)
			.select(ssa.salary_structure)
			.where(
				(ssa.docstatus == 1)
				& (ss.docstatus == 1)
				& (ss.is_active == "Yes")
				& (ssa.employee == self.employee)
				& (
					(ssa.from_date <= self.start_date)
					| (ssa.from_date <= self.end_date)
					| (ssa.from_date <= self.joining_date)
				)
			)
			.orderby(ssa.from_date, order=Order.desc)
			.limit(1)
		)

		if not self.salary_slip_based_on_timesheet and self.payroll_frequency:
			query = query.where(ss.payroll_frequency == self.payroll_frequency)

		st_name = query.where(ssa.from_date <= self.actual_start_date).run() or query.run()

		if st_name:
			self.salary_structure = st_name[0][0]
			return self.salary_structure

		else:
			self.salary_structure = None
			frappe.msgprint(
				_("No active or default Salary Structure found for employee {0} for the given dates").format(
					self.employee
				),
				title=_("Salary Structure Missing"),
			)

	def add_timesheet_earning_component(self, timesheet_config):
		self.hour_rate = flt(timesheet_config.hour_rate)
		self.base_hour_rate = flt(self.hour_rate) * flt(self.exchange_rate)
		self.total_working_hours = sum([d.working_hours or 0.0 for d in self.timesheets]) or 0.0
		wages_amount = self.hour_rate * self.total_working_hours

		self.add_earning_for_hourly_wages(self, timesheet_config.timesheet_component, wages_amount)

	def add_earning_for_hourly_wages(self, doc, salary_component, amount):
		row_exists = False
		for row in doc.earnings:
			if row.salary_component == salary_component:
				row.amount = amount
				row_exists = True
				break

		if not row_exists:
			wages_row = get_salary_component_data(salary_component)
			wages_amount = self.hour_rate * self.total_working_hours

			self.update_component_row(
				wages_row,
				wages_amount,
				"earnings",
				default_amount=wages_amount,
			)

	def get_working_days_details(self, lwp=None, for_preview=0, lwp_days_corrected=None):
		payroll_settings = frappe.get_cached_value(
			"Payroll Settings",
			None,
			(
				"payroll_based_on",
				"include_holidays_in_total_working_days",
				"consider_marked_attendance_on_holidays",
				"daily_wages_fraction_for_half_day",
				"consider_unmarked_attendance_as",
			),
			as_dict=1,
		)

		consider_marked_attendance_on_holidays = (
			payroll_settings.include_holidays_in_total_working_days
			and payroll_settings.consider_marked_attendance_on_holidays
		)

		daily_wages_fraction_for_half_day = flt(payroll_settings.daily_wages_fraction_for_half_day) or 0.5

		working_days = date_diff(self.end_date, self.start_date) + 1
		if for_preview:
			self.total_working_days = working_days
			self.payment_days = working_days
			return

		holidays = self.get_holidays_for_employee(self.start_date, self.end_date)
		# holidays marked as half day are half a working day, so they are only excluded by half
		# when holidays are included in total working days, only absence and leave on them count by half
		half_day_holidays = self.get_half_day_holidays_for_employee(self.start_date, self.end_date)
		full_day_holidays = [date for date in holidays if date not in half_day_holidays]
		working_days_list = [add_days(getdate(self.start_date), days=day) for day in range(0, working_days)]

		if not cint(payroll_settings.include_holidays_in_total_working_days):
			working_days_list = [i for i in working_days_list if i not in full_day_holidays]

			working_days -= len(full_day_holidays) + HALF_DAY_HOLIDAY_FRACTION * len(half_day_holidays)
			if working_days < 0:
				frappe.throw(_("There are more holidays than working days this month."))

		if not payroll_settings.payroll_based_on:
			frappe.throw(_("Please set Payroll based on in Payroll settings"))

		if payroll_settings.payroll_based_on == "Attendance":
			actual_lwp, absent = self.calculate_lwp_ppl_and_absent_days_based_on_attendance(
				full_day_holidays,
				half_day_holidays,
				daily_wages_fraction_for_half_day,
				consider_marked_attendance_on_holidays,
			)
			self.absent_days = absent
		else:
			actual_lwp = self.calculate_lwp_or_ppl_based_on_leave_application(
				full_day_holidays, half_day_holidays, working_days_list, daily_wages_fraction_for_half_day
			)

		if not lwp:
			lwp = actual_lwp
		elif lwp != actual_lwp:
			frappe.msgprint(
				_("Leave Without Pay does not match with approved {} records").format(
					payroll_settings.payroll_based_on
				)
			)

		self.leave_without_pay = lwp
		self.total_working_days = working_days

		payment_days = self.get_payment_days(payroll_settings.include_holidays_in_total_working_days)

		if flt(payment_days) > flt(lwp):
			self.payment_days = flt(payment_days) - flt(lwp)

			if payroll_settings.payroll_based_on == "Attendance":
				self.payment_days -= flt(absent)

			consider_unmarked_attendance_as = payroll_settings.consider_unmarked_attendance_as or "Present"

			if payroll_settings.payroll_based_on == "Attendance":
				if consider_unmarked_attendance_as == "Absent":
					unmarked_days = self.get_unmarked_days(
						payroll_settings.include_holidays_in_total_working_days,
						full_day_holidays,
						half_day_holidays,
					)
					self.absent_days += unmarked_days  # will be treated as absent
					self.payment_days -= unmarked_days
				half_absent_days = self.get_half_absent_days(
					consider_marked_attendance_on_holidays,
					full_day_holidays,
				)
				self.absent_days += half_absent_days * (1 - daily_wages_fraction_for_half_day)
				self.payment_days -= half_absent_days * (1 - daily_wages_fraction_for_half_day)
		else:
			self.payment_days = 0

		if lwp_days_corrected and lwp_days_corrected > 0:
			if verify_lwp_days_corrected(self.employee, self.start_date, self.end_date, lwp_days_corrected):
				self.payment_days += lwp_days_corrected

	def get_unmarked_days(
		self,
		include_holidays_in_total_working_days: bool,
		holidays: list | None = None,
		half_day_holidays: list | None = None,
	) -> float:
		"""Calculates the number of unmarked days for an employee within a date range"""
		unmarked_days = (
			self.total_working_days
			- self._get_days_outside_period(
				include_holidays_in_total_working_days, holidays, half_day_holidays
			)
			- self._get_marked_attendance_days(holidays, half_day_holidays)
		)

		if include_holidays_in_total_working_days and (holidays or half_day_holidays):
			unmarked_days -= self._get_number_of_holidays(holidays, half_day_holidays)

		return unmarked_days

	def get_half_absent_days(self, consider_marked_attendance_on_holidays, holidays):
		"""Calculates the number of half absent days for an employee within a date range"""
		Attendance = frappe.qb.DocType("Attendance")
		query = (
			frappe.qb.from_(Attendance)
			.select(Count("*"))
			.where(
				(Attendance.attendance_date.between(self.actual_start_date, self.actual_end_date))
				& (Attendance.employee == self.employee)
				& (Attendance.docstatus == 1)
				& (Attendance.status == "Half Day")
				& (Attendance.half_day_status == "Absent")
			)
		)
		if (not consider_marked_attendance_on_holidays) and holidays:
			query = query.where(Attendance.attendance_date.notin(holidays))
		return query.run()[0][0]

	def _get_days_outside_period(
		self,
		include_holidays_in_total_working_days: bool,
		holidays: list | None = None,
		half_day_holidays: list | None = None,
	):
		"""Returns days before DOJ or after relieving date"""
		half_day_holidays = half_day_holidays or []

		def _get_days(start_date, end_date):
			no_of_days = date_diff(end_date, start_date) + 1

			if include_holidays_in_total_working_days:
				return no_of_days
			else:
				days = 0
				end_date = getdate(end_date)
				for day in range(no_of_days):
					date = add_days(end_date, -day)
					if date in half_day_holidays:
						days += HALF_DAY_HOLIDAY_FRACTION
					elif date not in holidays:
						days += 1
				return days

		days = 0
		if self.actual_start_date != self.start_date:
			days += _get_days(self.start_date, add_days(self.joining_date, -1))

		if self.actual_end_date != self.end_date:
			days += _get_days(add_days(self.relieving_date, 1), self.end_date)

		return days

	def _get_number_of_holidays(
		self, holidays: list | None = None, half_day_holidays: list | None = None
	) -> float:
		holidays = holidays or []
		half_day_holidays = half_day_holidays or []
		no_of_holidays = 0
		actual_end_date = getdate(self.actual_end_date)

		for days in range(date_diff(self.actual_end_date, self.actual_start_date) + 1):
			date = add_days(actual_end_date, -days)
			if date in half_day_holidays:
				no_of_holidays += HALF_DAY_HOLIDAY_FRACTION
			elif date in holidays:
				no_of_holidays += 1

		return no_of_holidays

	def _get_marked_attendance_days(
		self, holidays: list | None = None, half_day_holidays: list | None = None
	) -> float:
		Attendance = frappe.qb.DocType("Attendance")
		query = (
			frappe.qb.from_(Attendance)
			.select(Count("*"))
			.where(
				(Attendance.attendance_date.between(self.actual_start_date, self.actual_end_date))
				& (Attendance.employee == self.employee)
				& (Attendance.docstatus == 1)
			)
		)
		if holidays:
			query = query.where(Attendance.attendance_date.notin(holidays))

		marked_days = query.run()[0][0]

		if half_day_holidays:
			# attendance marked on a half day holiday accounts for half a working day
			marked_days -= (
				HALF_DAY_HOLIDAY_FRACTION
				* (query.where(Attendance.attendance_date.isin(half_day_holidays)).run()[0][0])
			)

		return marked_days

	def get_payment_days(self, include_holidays_in_total_working_days):
		if self.joining_date and self.joining_date > getdate(self.end_date):
			# employee joined after payroll date
			return 0

		if self.relieving_date:
			employee_status = frappe.db.get_value("Employee", self.employee, "status")
			if self.relieving_date < getdate(self.start_date) and employee_status != "Left":
				frappe.throw(
					_("Employee {0} relieved on {1} must be set as 'Left'").format(
						get_link_to_form("Employee", self.employee), formatdate(self.relieving_date)
					)
				)

		payment_days = date_diff(self.actual_end_date, self.actual_start_date) + 1

		if not cint(include_holidays_in_total_working_days):
			holidays = self.get_holidays_for_employee(self.actual_start_date, self.actual_end_date)
			half_day_holidays = self.get_half_day_holidays_for_employee(
				self.actual_start_date, self.actual_end_date
			)
			# half day holidays are working days for half the day, so only half of them is deducted
			payment_days -= len(holidays) - HALF_DAY_HOLIDAY_FRACTION * len(half_day_holidays)

		return payment_days

	def get_holidays_for_employee(self, start_date, end_date):
		holidays_by_range = {}
		uncached_ranges = {}
		for holiday_list_range in get_holiday_list_ranges_for_employee(self.employee, start_date, end_date):
			key = "{holiday_list}:{from_date}:{to_date}".format(**holiday_list_range)
			holidays_by_range[key] = frappe.cache().hget(HOLIDAYS_BETWEEN_DATES, key)
			if not holidays_by_range[key]:
				uncached_ranges[key] = [holiday_list_range]

		if uncached_ranges:
			fetched = get_holidays_in_ranges_map(uncached_ranges)
			for key in uncached_ranges:
				holidays_by_range[key] = [holiday.holiday_date for holiday in fetched.get(key, [])]
				frappe.cache().hset(HOLIDAYS_BETWEEN_DATES, key, holidays_by_range[key])

		return [holiday_date for holidays in holidays_by_range.values() for holiday_date in holidays]

	def get_half_day_holidays_for_employee(self, start_date, end_date):
		"""Returns holidays marked as half day, they count as half a working day"""
		half_day_holidays = []
		for holiday_list_range in get_holiday_list_ranges_for_employee(self.employee, start_date, end_date):
			key = "half_day:{holiday_list}:{from_date}:{to_date}".format(**holiday_list_range)
			holiday_dates = frappe.cache().hget(HOLIDAYS_BETWEEN_DATES, key)

			if holiday_dates is None:
				holiday_dates = get_holiday_dates_between(
					holiday_list_range.holiday_list,
					holiday_list_range.from_date,
					holiday_list_range.to_date,
					only_half_days=True,
				)
				frappe.cache().hset(HOLIDAYS_BETWEEN_DATES, key, holiday_dates)

			half_day_holidays.extend(holiday_dates)

		return half_day_holidays

	def calculate_lwp_or_ppl_based_on_leave_application(
		self, holidays, half_day_holidays, working_days_list, daily_wages_fraction_for_half_day
	):
		lwp = 0
		leaves = get_lwp_or_ppl_for_date_range(
			self.employee,
			self.start_date,
			self.end_date,
		)

		for d in working_days_list:
			if self.relieving_date and d > self.relieving_date:
				break

			leave = leaves.get(d)

			if not leave:
				continue

			if not leave.include_holiday and getdate(d) in holidays:
				continue

			equivalent_lwp_count = 0
			fraction_of_daily_salary_per_leave = flt(leave.fraction_of_daily_salary_per_leave)

			is_half_day_leave = False
			if cint(leave.half_day) and (leave.half_day_date == d or leave.from_date == leave.to_date):
				is_half_day_leave = True

			equivalent_lwp_count = (1 - daily_wages_fraction_for_half_day) if is_half_day_leave else 1

			if cint(leave.is_ppl):
				equivalent_lwp_count *= (
					(1 - fraction_of_daily_salary_per_leave) if fraction_of_daily_salary_per_leave else 1
				)

			if not leave.include_holiday and getdate(d) in half_day_holidays:
				# only half of the day was a working day, so only half of it can be unpaid
				equivalent_lwp_count *= HALF_DAY_HOLIDAY_FRACTION

			lwp += equivalent_lwp_count

		return lwp

	def get_leave_type_map(self) -> dict:
		"""Returns (partially paid leaves/leave without pay) leave types by name"""

		def _get_leave_type_map():
			leave_types = frappe.get_all(
				"Leave Type",
				or_filters={"is_ppl": 1, "is_lwp": 1},
				fields=["name", "is_lwp", "is_ppl", "fraction_of_daily_salary_per_leave", "include_holiday"],
			)
			return {leave_type.name: leave_type for leave_type in leave_types}

		return frappe.cache().get_value(LEAVE_TYPE_MAP, _get_leave_type_map)

	def get_employee_attendance(self, start_date, end_date):
		attendance = frappe.qb.DocType("Attendance")

		attendance_details = (
			frappe.qb.from_(attendance)
			.select(
				attendance.attendance_date,
				attendance.status,
				attendance.leave_type,
				attendance.half_day_status,
			)
			.where(
				(attendance.status.isin(["Absent", "Half Day", "On Leave"]))
				& (attendance.employee == self.employee)
				& (attendance.docstatus == 1)
				& (attendance.attendance_date.between(start_date, end_date))
			)
		).run(as_dict=1)

		return attendance_details

	def calculate_lwp_ppl_and_absent_days_based_on_attendance(
		self,
		holidays,
		half_day_holidays,
		daily_wages_fraction_for_half_day,
		consider_marked_attendance_on_holidays,
	):
		lwp = 0
		absent = 0

		leave_type_map = self.get_leave_type_map()
		attendance_details = self.get_employee_attendance(
			start_date=self.start_date, end_date=self.actual_end_date
		)

		for d in attendance_details:
			if (
				d.status in ("Half Day", "On Leave")
				and d.leave_type
				and d.leave_type not in leave_type_map.keys()
			):
				continue

			# skip counting absent on holidays
			if not consider_marked_attendance_on_holidays and getdate(d.attendance_date) in holidays:
				if d.status in ["Absent", "Half Day"] or (
					d.leave_type
					and d.leave_type in leave_type_map.keys()
					and not leave_type_map[d.leave_type]["include_holiday"]
				):
					continue

			if d.leave_type:
				fraction_of_daily_salary_per_leave = leave_type_map[d.leave_type][
					"fraction_of_daily_salary_per_leave"
				]

			# only half of the day was a working day, so a full day of leave or absence is unpaid by half
			# a half day leave already covers just that half, so it is left as is
			day_fraction = HALF_DAY_HOLIDAY_FRACTION if getdate(d.attendance_date) in half_day_holidays else 1

			if d.status == "Half Day" and d.leave_type and d.leave_type in leave_type_map.keys():
				equivalent_lwp = 1 - daily_wages_fraction_for_half_day

				if leave_type_map[d.leave_type]["is_ppl"]:
					# fraction is the paid share of the day, so the rest is leave without pay
					equivalent_lwp *= 1 - flt(fraction_of_daily_salary_per_leave)
				lwp += equivalent_lwp

			elif d.status == "On Leave" and d.leave_type and d.leave_type in leave_type_map.keys():
				equivalent_lwp = 1
				if leave_type_map[d.leave_type]["is_ppl"]:
					equivalent_lwp *= 1 - flt(fraction_of_daily_salary_per_leave)
				lwp += equivalent_lwp * day_fraction

			elif d.status == "Absent":
				absent += day_fraction

		return lwp, absent

	def set_salary_structure_assignment(self):
		# When the salary is split, an assignment that starts during the period is the slip's own
		# assignment (tax slab, future months), and the earlier ones only pay for their days
		split_salary = is_salary_split_on_assignment_change()
		applicable_on = self.actual_end_date if split_salary else self.actual_start_date
		self._salary_structure_assignment = frappe.db.get_value(
			"Salary Structure Assignment",
			{
				"employee": self.employee,
				"salary_structure": self.salary_structure,
				"from_date": ("<=", applicable_on),
				"docstatus": 1,
			},
			"*",
			order_by="from_date desc",
			as_dict=True,
		)

		# The split pays each day at the assignment that applies on it, so an assignment must apply
		# from the first day too. Days before the first assignment are not paid at a later one's rate.
		if (
			split_salary
			and self._salary_structure_assignment
			and not frappe.db.exists(
				"Salary Structure Assignment",
				{"employee": self.employee, "from_date": ("<=", self.actual_start_date), "docstatus": 1},
			)
		):
			self._salary_structure_assignment = None

		if not self._salary_structure_assignment:
			frappe.throw(
				_(
					"Please assign a Salary Structure for Employee {0} applicable from or before {1} first"
				).format(
					frappe.bold(self.employee_name),
					frappe.bold(formatdate(self.actual_start_date)),
				)
			)

	def get_period_slips(self, validate: bool = True) -> list["SalarySlip"]:
		"""Return one slip per Salary Structure Assignment that applies in this pay period, when an
		assignment starts after the period's first day. Each slip covers only its own dates, and
		counts its working and payment days with the same Payroll Settings as this slip."""
		if (
			getattr(self, "_without_period_split", False)
			or self.salary_slip_based_on_timesheet
			or not self.salary_structure
			or not flt(self.total_working_days)
			or not is_salary_split_on_assignment_change()
		):
			return []

		assignments = self.get_assignments_in_period()
		if not assignments:
			return []

		if validate:
			self.validate_assignments_in_period(assignments)

		period_slips = [self.get_period_slip(assignment) for assignment in assignments]

		# Leave Without Pay changed on the slip, and LWP corrections, have no date, so they apply
		# to the latest assignment
		difference = flt(self.payment_days) - sum(flt(slip.payment_days) for slip in period_slips)
		if difference:
			latest = period_slips[-1]
			latest.payment_days = min(
				max(flt(latest.payment_days) + difference, 0), flt(latest.total_working_days)
			)

		return period_slips

	def get_assignments_in_period(self) -> list[frappe._dict]:
		"""Return the assignment that applies on the period's first day and every assignment that
		starts after it, oldest first, each with the dates it covers. Empty when there is only one."""
		ssa = frappe.qb.DocType("Salary Structure Assignment")
		ss = frappe.qb.DocType("Salary Structure")
		assignments = (
			frappe.qb.from_(ssa)
			.join(ss)
			.on(ssa.salary_structure == ss.name)
			.select(ssa.star, ss.payroll_frequency)
			.where(
				(ssa.employee == self.employee)
				& (ssa.company == self.company)
				& (ssa.docstatus == 1)
				& (ssa.from_date <= self.actual_end_date)
			)
			.orderby(ssa.from_date, order=Order.desc)
			.orderby(ssa.creation, order=Order.desc)
			.run(as_dict=True)
		)

		in_period = []
		for assignment in assignments:
			# of two assignments from the same date, the one created last applies
			if in_period and assignment.from_date == in_period[-1].from_date:
				continue

			in_period.append(assignment)
			if getdate(assignment.from_date) <= getdate(self.actual_start_date):
				break
		else:
			# no assignment applies on the first day, which is not a split
			return []

		if len(in_period) < 2:
			return []

		in_period.reverse()
		for i, assignment in enumerate(in_period):
			assignment.period_start_date = self.start_date if i == 0 else assignment.from_date
			assignment.period_end_date = (
				add_days(in_period[i + 1].from_date, -1) if i + 1 < len(in_period) else self.end_date
			)

		return in_period

	def validate_assignments_in_period(self, assignments: list[frappe._dict]) -> None:
		latest = assignments[-1]
		for assignment in assignments[:-1]:
			for fieldname, label in (
				("currency", _("Currency")),
				("payroll_frequency", _("Payroll Frequency")),
				("payroll_payable_account", _("Payroll Payable Account")),
			):
				if (assignment.get(fieldname) or None) != (latest.get(fieldname) or None):
					frappe.throw(
						_(
							"Salary Structure Assignments {0} and {1} have a different {2}, so one salary slip cannot be calculated from both."
						).format(
							get_link_to_form("Salary Structure Assignment", assignment.name),
							get_link_to_form("Salary Structure Assignment", latest.name),
							label,
						),
						title=_("Cannot Split Salary"),
					)

	def get_period_slip(self, assignment: frappe._dict) -> "SalarySlip":
		slip = frappe.new_doc("Salary Slip")
		slip.update(
			{
				fieldname: self.get(fieldname)
				for fieldname in (
					"employee",
					"employee_name",
					"company",
					"posting_date",
					"payroll_frequency",
					"currency",
					"exchange_rate",
				)
			}
		)
		slip.update({"start_date": assignment.period_start_date, "end_date": assignment.period_end_date})
		slip.get_working_days_details()

		# formulas still see the dates of the whole pay period
		slip.update(
			{
				"start_date": self.start_date,
				"end_date": self.end_date,
				"salary_structure": assignment.salary_structure,
			}
		)
		slip._salary_structure_assignment = assignment
		return slip

	def add_period_structure_components(self, component_type: str) -> None:
		for salary_component, component in self.get_period_components(component_type).items():
			self.set_period_component_row(component_type, salary_component, component)

		if component_type == "earnings":
			self.add_period_accrued_benefits()

	def get_period_components(self, component_type: str) -> dict[str, frappe._dict]:
		"""Return what each period slip pays for each structure component, weighted by its share of
		the pay period's working days. Call it for earnings before deductions."""
		structure_earnings = {row.salary_component for slip in self._period_slips for row in slip.earnings}
		merged = {}

		# latest first, so rows follow the order of the latest salary structure
		for index in reversed(range(len(self._period_slips))):
			slip = self._period_slips[index]
			if not getattr(slip, "_evaluated_components", None):
				slip.accrued_benefits, slip.benefit_ledger_components = [], []
				slip._set_evaluated_components()

			if component_type == "deductions":
				# deductions see everything earned in the period, as on a slip without a split
				for row in self.earnings:
					if row.additional_salary or row.salary_component not in structure_earnings:
						copied_row = row.as_dict(no_default_fields=True, no_child_table_fields=True)
						slip.append("earnings", copied_row).from_whole_period = True
				slip.gross_pay = slip.get_component_totals("earnings", depends_on_payment_days=1)

			slip.add_structure_components(component_type)

			share = flt(slip.total_working_days) / flt(self.total_working_days)
			is_latest = slip is self._period_slips[-1]
			for row in slip.get(component_type):
				if row.get("from_whole_period"):
					continue

				component = merged.setdefault(
					row.salary_component,
					frappe._dict(row=row, amounts=[0.0] * len(self._period_slips), default_amount=0),
				)
				component.amounts[index] = flt(row.amount) * share
				if is_latest:
					# future months are paid from the latest assignment
					component.default_amount = flt(row.default_amount)

		for salary_component, component in merged.items():
			component.amount = flt(sum(component.amounts), component.row.precision("amount"))
			if frappe.get_cached_value("Salary Component", salary_component, "round_to_the_nearest_integer"):
				component.amount = rounded(component.amount)

		return merged

	def set_period_component_row(
		self, component_type: str, salary_component: str, component: frappe._dict
	) -> None:
		amount = component.amount
		remove_if_zero_valued = frappe.get_cached_value(
			"Salary Component", salary_component, "remove_if_zero_valued"
		)
		row = next(
			(
				d
				for d in self.get(component_type)
				if d.salary_component == salary_component and not d.additional_salary
			),
			None,
		)
		if not row:
			if not amount and remove_if_zero_valued:
				return
			row = self.append(component_type)

		for attr in COMPONENT_ROW_FLAGS:
			row.set(attr, component.row.get(attr))
		row.update(
			{
				"default_amount": component.default_amount,
				"additional_amount": 0,
				"amount": amount,
				"deduct_full_tax_on_selected_payroll_date": component.row.deduct_full_tax_on_selected_payroll_date,
			}
		)

		if not amount and remove_if_zero_valued:
			self.remove(row)
			return

		# the tax component is calculated later, on the whole slip
		if not row.variable_based_on_taxable_salary:
			self._period_component_amounts[(component_type, salary_component)] = amount

		self.data[row.abbr] = amount
		self.default_data[row.abbr] = row.default_amount

	def add_period_accrued_benefits(self) -> None:
		accrued = {}
		for slip in self._period_slips:
			share = flt(slip.total_working_days) / flt(self.total_working_days)
			for entry in slip.benefit_ledger_components:
				merged = accrued.setdefault(entry["salary_component"], {**entry, "amount": 0})
				merged["amount"] += flt(entry["amount"]) * share

		for entry in accrued.values():
			self.append(
				"accrued_benefits", {"salary_component": entry["salary_component"], "amount": entry["amount"]}
			)
			self.benefit_ledger_components.append(entry)

	def get_period_component_amount(self, row) -> float | None:
		"""The amount of a structure component on a split slip, or None if the slip is not split."""
		if row.additional_salary:
			return None

		return (getattr(self, "_period_component_amounts", None) or {}).get(
			(row.parentfield, row.salary_component)
		)

	def calculate_net_pay(self, skip_tax_breakup_computation: bool = False):
		def set_gross_pay_and_base_gross_pay():
			self.gross_pay = self.get_component_totals("earnings", depends_on_payment_days=1)
			self.base_gross_pay = flt(
				flt(self.gross_pay) * flt(self.exchange_rate), self.precision("base_gross_pay")
			)

		self._period_component_amounts = {}
		self._period_slips = self.get_period_slips()

		# get remaining numbers of sub-period (period for which one salary is processed)
		if self.payroll_period:
			self.remaining_sub_periods = get_period_factor(
				self.employee,
				self.start_date,
				self.end_date,
				self.payroll_frequency,
				self.payroll_period,
				joining_date=self.joining_date,
				relieving_date=self.relieving_date,
			)[1]

		if self.salary_structure:
			self.calculate_component_amounts("earnings")

		set_gross_pay_and_base_gross_pay()

		if self.salary_structure:
			self.calculate_component_amounts("deductions")

		set_loan_repayment(self)

		# Region-specific deductions (e.g. India statutory deductions) are injected
		# here so they are reflected in both saved slips and the preview generated
		# by process_salary_structure, before totals are finalised below.
		self.apply_regional_deductions()

		# shown on the slip, but never part of gross, deduction or net pay
		if self.salary_structure:
			self.calculate_component_amounts("employer_contributions")

		self.apply_regional_employer_contributions()

		self.set_precision_for_component_amounts()
		self.set_net_pay()
		if not skip_tax_breakup_computation:
			self.compute_income_tax_breakup()

	@hrms.allow_regional
	def apply_regional_deductions(self):
		"Hook point for region-specific salary slip deductions."
		pass

	@hrms.allow_regional
	def apply_regional_employer_contributions(self):
		"Hook point for region-specific employer contributions, after the structure rows are added."
		pass

	def set_net_pay(self):
		self.total_deduction = self.get_component_totals("deductions")
		self.base_total_deduction = flt(
			flt(self.total_deduction) * flt(self.exchange_rate), self.precision("base_total_deduction")
		)
		self.net_pay = flt(self.gross_pay) - (
			flt(self.total_deduction) + flt(self.get("total_loan_repayment"))
		)
		self.rounded_total = rounded(self.net_pay)
		self.base_net_pay = flt(flt(self.net_pay) * flt(self.exchange_rate), self.precision("base_net_pay"))
		self.base_rounded_total = flt(rounded(self.base_net_pay), self.precision("base_net_pay"))
		if self.hour_rate:
			self.base_hour_rate = flt(
				flt(self.hour_rate) * flt(self.exchange_rate), self.precision("base_hour_rate")
			)
		self.set_net_total_in_words()

	def compute_taxable_earnings_for_year(self):
		# get taxable_earnings, opening_taxable_earning, paid_taxes for previous period
		self.previous_taxable_earnings, exempted_amount = self.get_taxable_earnings_for_prev_period(
			self.payroll_period.start_date, self.start_date, self.tax_slab.allow_tax_exemption
		)

		self.previous_taxable_earnings_before_exemption = self.previous_taxable_earnings + exempted_amount

		self.compute_current_and_future_taxable_earnings()

		# Deduct taxes forcefully for unsubmitted tax exemption proof and unclaimed benefits in the last period
		if self.payroll_period.end_date <= getdate(self.end_date):
			self.deduct_tax_for_unsubmitted_tax_exemption_proof = 1

		# Get taxable unclaimed benefits
		self.unclaimed_taxable_benefits = 0

		# Total exemption amount based on tax exemption declaration
		self.total_exemption_amount = self.get_total_exemption_amount()

		# Employee Other Incomes
		self.other_incomes = self.get_income_form_other_sources() or 0.0

		# Total taxable earnings including additional and other incomes
		self.total_taxable_earnings = (
			self.previous_taxable_earnings
			+ self.current_structured_taxable_earnings
			+ self.future_structured_taxable_earnings
			+ self.current_additional_earnings
			+ self.other_incomes
			+ self.unclaimed_taxable_benefits
			- self.total_exemption_amount
		)

		# Total taxable earnings without additional earnings with full tax
		self.total_taxable_earnings_without_full_tax_addl_components = (
			self.total_taxable_earnings - self.current_additional_earnings_with_full_tax
		)

	def compute_current_and_future_taxable_earnings(self):
		# get taxable_earnings for current period (all days)
		self.current_taxable_earnings = self.get_taxable_earnings(self.tax_slab.allow_tax_exemption)
		self.future_structured_taxable_earnings = self.current_taxable_earnings.taxable_earnings * (
			round(self.remaining_sub_periods) - 1
		)

		current_taxable_earnings_before_exemption = (
			self.current_taxable_earnings.taxable_earnings
			+ self.current_taxable_earnings.amount_exempted_from_income_tax
		)
		self.future_structured_taxable_earnings_before_exemption = (
			current_taxable_earnings_before_exemption * (round(self.remaining_sub_periods) - 1)
		)

		# get taxable_earnings, addition_earnings for current actual payment days
		self.current_taxable_earnings_for_payment_days = self.get_taxable_earnings(
			self.tax_slab.allow_tax_exemption, based_on_payment_days=1
		)

		self.current_structured_taxable_earnings = (
			self.current_taxable_earnings_for_payment_days.taxable_earnings
		)
		self.current_structured_taxable_earnings_before_exemption = (
			self.current_structured_taxable_earnings
			+ self.current_taxable_earnings_for_payment_days.amount_exempted_from_income_tax
		)

		self.current_additional_earnings = self.current_taxable_earnings_for_payment_days.additional_income

		self.current_additional_earnings_with_full_tax = (
			self.current_taxable_earnings_for_payment_days.additional_income_with_full_tax
		)

	def compute_income_tax_breakup(self):
		if not self.payroll_period:
			return

		self.standard_tax_exemption_amount = 0
		self.tax_exemption_declaration = 0
		self.deductions_before_tax_calculation = 0

		self.non_taxable_earnings = self.compute_non_taxable_earnings()

		self.ctc = self.compute_ctc()

		self.income_from_other_sources = self.get_income_form_other_sources()

		self.total_earnings = self.ctc + self.income_from_other_sources

		if hasattr(self, "tax_slab"):
			self.standard_tax_exemption_amount = flt(self.tax_slab.standard_tax_exemption_amount)
			if self.tax_slab.allow_tax_exemption:
				self.deductions_before_tax_calculation = (
					self.compute_annual_deductions_before_tax_calculation()
				)

			self.tax_exemption_declaration = (
				self.get_total_exemption_amount() - self.standard_tax_exemption_amount
			)

		self.annual_taxable_amount = self.total_earnings - (
			self.non_taxable_earnings
			+ self.deductions_before_tax_calculation
			+ self.tax_exemption_declaration
			+ self.standard_tax_exemption_amount
		)

		self.income_tax_deducted_till_date = self.get_income_tax_deducted_till_date()

		if hasattr(self, "total_structured_tax_amount") and hasattr(self, "current_structured_tax_amount"):
			self.future_income_tax_deductions = (
				self.total_structured_tax_amount
				+ self.get("full_tax_on_additional_earnings", 0)
				- self.income_tax_deducted_till_date
			)

			self.current_month_income_tax = self.get("current_tax_amount_for_payment_days", 0)

			# non included current_month_income_tax separately as its already considered
			# while calculating income_tax_deducted_till_date

			self.total_income_tax = self.income_tax_deducted_till_date + self.future_income_tax_deductions

	def compute_ctc(self):
		if hasattr(self, "previous_taxable_earnings"):
			return (
				self.previous_taxable_earnings_before_exemption
				+ self.current_structured_taxable_earnings_before_exemption
				+ self.future_structured_taxable_earnings_before_exemption
				+ self.current_additional_earnings
				+ self.unclaimed_taxable_benefits
				+ self.non_taxable_earnings
			)

		return 0.0

	def compute_non_taxable_earnings(self):
		# Previous period non taxable earnings
		prev_period_non_taxable_earnings = self.get_salary_slip_details(
			self.payroll_period.start_date, self.start_date, parentfield="earnings", is_tax_applicable=0
		)

		(
			current_period_non_taxable_earnings,
			non_taxable_additional_salary,
		) = self.get_non_taxable_earnings_for_current_period()

		future_period_non_taxable_earnings = self.get_future_period_non_taxable_earnings()

		non_taxable_earnings = (
			prev_period_non_taxable_earnings
			+ current_period_non_taxable_earnings
			+ future_period_non_taxable_earnings
			+ non_taxable_additional_salary
		)

		return non_taxable_earnings

	def get_future_period_non_taxable_earnings(self):
		salary_slip = frappe.copy_doc(self)
		# future periods are paid in full, from this slip's assignment
		salary_slip._salary_structure_assignment = self._salary_structure_assignment
		salary_slip._without_period_split = True
		salary_slip.payment_days = salary_slip.total_working_days
		salary_slip.calculate_net_pay(skip_tax_breakup_computation=True)

		future_period_non_taxable_earnings = 0
		for earning in salary_slip.earnings:
			if not earning.is_tax_applicable and not earning.additional_salary:
				future_period_non_taxable_earnings += earning.amount

		return future_period_non_taxable_earnings * (ceil(self.remaining_sub_periods) - 1)

	def get_non_taxable_earnings_for_current_period(self):
		current_period_non_taxable_earnings = 0.0
		non_taxable_additional_salary = 0.0

		# Current period non taxable earnings
		for earning in self.earnings:
			if earning.is_tax_applicable:
				continue

			if earning.additional_amount:
				non_taxable_additional_salary += earning.additional_amount

				# Future recurring additional salary
				if earning.additional_salary and earning.is_recurring_additional_salary:
					non_taxable_additional_salary += self.get_future_recurring_additional_amount(
						earning.additional_salary, earning.additional_amount
					)
			else:
				current_period_non_taxable_earnings += earning.amount

		return current_period_non_taxable_earnings, non_taxable_additional_salary

	def compute_annual_deductions_before_tax_calculation(self):
		prev_period_exempted_amount = 0
		current_period_exempted_amount = 0
		future_period_exempted_amount = 0

		# Previous period exempted amount
		prev_period_exempted_amount = self.get_salary_slip_details(
			self.payroll_period.start_date,
			self.start_date,
			parentfield="deductions",
			exempted_from_income_tax=1,
		)

		# Current period exempted amount
		for d in self.get("deductions"):
			if d.exempted_from_income_tax:
				current_period_exempted_amount += d.amount

		# Future period exempted amount
		for deduction in self._evaluated_components["deductions"]:
			if deduction.exempted_from_income_tax:
				if deduction.amount_based_on_formula:
					for sub_period in range(1, ceil(self.remaining_sub_periods)):
						future_period_exempted_amount += self.get_amount_from_formula(deduction, sub_period)
				else:
					future_period_exempted_amount += deduction.amount * (ceil(self.remaining_sub_periods) - 1)

		return (
			prev_period_exempted_amount + current_period_exempted_amount + future_period_exempted_amount
		) or 0

	def get_amount_from_formula(self, struct_row, sub_period=1):
		if self.payroll_frequency == "Monthly":
			start_date = frappe.utils.add_months(self.start_date, sub_period)
			end_date = frappe.utils.add_months(self.end_date, sub_period)
			if getdate(self.end_date) == get_last_day(self.end_date):
				end_date = get_last_day(end_date)
			posting_date = frappe.utils.add_months(self.posting_date, sub_period)

		elif self.payroll_frequency == "Bimonthly":
			start_date = getdate(self.start_date)
			for _i in range(sub_period):
				start_date = add_days(
					get_last_day(start_date) if start_date.day > 15 else start_date.replace(day=15), 1
				)
			end_date = start_date.replace(day=15) if start_date.day <= 15 else get_last_day(start_date)
			posting_date = start_date

		else:
			days_to_add = 0
			if self.payroll_frequency == "Weekly":
				days_to_add = sub_period * 7

			if self.payroll_frequency == "Fortnightly":
				days_to_add = sub_period * 14

			if self.payroll_frequency == "Daily":
				days_to_add = sub_period

			start_date = frappe.utils.add_days(self.start_date, days_to_add)
			end_date = frappe.utils.add_days(self.end_date, days_to_add)
			posting_date = start_date

		local_data = self.data.copy()
		local_data.update({"start_date": start_date, "end_date": end_date, "posting_date": posting_date})

		return flt(self.eval_condition_and_formula(struct_row, local_data))

	def get_income_tax_deducted_till_date(self):
		tax_deducted = 0.0
		for tax_component in self.get("_component_based_variable_tax") or {}:
			tax_deducted += (
				self._component_based_variable_tax[tax_component]["previous_total_paid_taxes"]
				+ self._component_based_variable_tax[tax_component]["current_tax_amount_for_payment_days"]
			)
		return tax_deducted

	def calculate_component_amounts(self, component_type):
		if component_type == "earnings":
			self.accrued_benefits = []
			self.benefit_ledger_components = []

		if not getattr(self, "_evaluated_components", None):
			self._set_evaluated_components()

		self.add_structure_components(component_type)

		if component_type == "employer_contributions":
			# additional salary, tax and flexi benefits are earning/deduction only
			return

		self.add_additional_salary_components(component_type)
		if component_type == "earnings":
			self.add_employee_benefits()
		else:
			self.add_tax_components()

	def _set_evaluated_components(self) -> None:
		"""Ask the Salary Structure Assignment to evaluate all component formulas
		once and return fully-resolved rows (with default_amount + flags). Shared
		across the earnings and deductions passes so cross-component references
		(e.g. a deduction referencing an earning abbr) resolve correctly."""
		self._evaluated_components = self._get_ssa_doc().get_evaluated_components()

	def _get_ssa_doc(self):
		if not getattr(self, "_ssa_doc", None):
			if not hasattr(self, "_salary_structure_assignment"):
				self.set_salary_structure_assignment()
			self._ssa_doc = frappe.get_cached_doc(
				"Salary Structure Assignment", self._salary_structure_assignment.name
			)
		return self._ssa_doc

	def add_structure_components(self, component_type):
		self.data, self.default_data = self.get_data_for_eval()

		if getattr(self, "_period_slips", None):
			self.add_period_structure_components(component_type)
			return

		for struct_row in self._evaluated_components[component_type]:
			self.add_structure_component(struct_row, component_type)

	def add_structure_component(self, struct_row, component_type):
		# the timesheet wage component is added separately (hour_rate * hours) in
		# add_timesheet_earning_component, so skip it here to avoid double-adding
		if self.salary_slip_based_on_timesheet and struct_row.salary_component == getattr(
			self, "_timesheet_component", None
		):
			return

		# struct_row is a resolved row from the Salary Structure Assignment carrying the
		# component's formula/condition/flags. The slip evaluates it against its own context:
		#   - self.data:         payment-days prorated values -> the actual `amount`
		#   - self.default_data: full-cycle values            -> the `default_amount`
		# (proration cascades through dependent formulas, e.g. SA = BS * 0.5 inherits BS's proration).
		amount = self.eval_condition_and_formula(struct_row, self.data)
		# amount is None when the component's condition is false for this slip
		condition_met = amount is not None
		if struct_row.statistical_component or struct_row.accrual_component:
			# update statistical component amount in reference data based on payment days
			# since row for statistical component is not added to salary slip
			self.default_data[struct_row.abbr] = flt(amount)
			if struct_row.depends_on_payment_days:
				amount = (
					flt(amount) * flt(self.payment_days) / flt(self.total_working_days)
					if self.total_working_days
					else 0
				)
				self.data[struct_row.abbr] = flt(amount, struct_row.precision)

			is_accrual_component = (
				condition_met
				and component_type == "earnings"
				and struct_row.accrual_component
				and hasattr(self, "benefit_ledger_components")
			)
			if is_accrual_component:
				self.append(
					"accrued_benefits",
					{
						"salary_component": struct_row.salary_component,
						"amount": amount,
					},
				)
				self.benefit_ledger_components.append(
					{
						"salary_component": struct_row.salary_component,
						"amount": amount,
						"is_accrual": 1,
						"transaction_type": "Accrual",
						"flexible_benefit": 0,
						"remarks": "Accrual Component assigned via salary structure",
					}
				)
		else:
			# default behavior, the system does not add if component amount is zero
			# if remove_if_zero_valued is unchecked, then ask system to add component row
			remove_if_zero_valued = frappe.get_cached_value(
				"Salary Component", struct_row.salary_component, "remove_if_zero_valued"
			)

			default_amount = 0

			if amount is None:
				self.set(
					component_type,
					[
						d
						for d in self.get(component_type)
						if d.salary_component != struct_row.salary_component or d.additional_salary
					],
				)
				self.data[struct_row.abbr] = 0
				self.default_data[struct_row.abbr] = 0
				return

			if (
				amount
				or (struct_row.amount_based_on_formula and amount is not None)
				or (not remove_if_zero_valued and amount is not None and not self.data[struct_row.abbr])
			):
				# full-cycle default comes from SSA (period-independent); the slip only
				# computes the prorated `amount` above (proration is a period concern)
				default_amount = flt(struct_row.default_amount)
				if not struct_row.condition_met or struct_row.depends_on_payment_days:
					default_amount = flt(self.get_full_cycle_amount(struct_row))
				self.default_data[struct_row.abbr] = default_amount
				self.update_component_row(
					struct_row,
					amount,
					component_type,
					data=self.data,
					default_amount=default_amount,
					remove_if_zero_valued=remove_if_zero_valued,
				)

	def get_full_cycle_amount(self, struct_row):
		if not (
			struct_row.depends_on_payment_days
			and struct_row.amount_based_on_formula
			and re.search(r"\bpayment_days\b", struct_row.formula or "")
		):
			return self.eval_condition_and_formula(struct_row, self.default_data)

		return self.eval_condition_and_formula(
			frappe._dict(struct_row, condition=None),
			{**self.default_data, "payment_days": self.total_working_days},
		)

	def get_data_for_eval(self):
		"""Returns data for evaluating formula"""
		if not hasattr(self, "_salary_structure_assignment"):
			self.set_salary_structure_assignment()

		data = get_component_eval_context(self.employee, self._salary_structure_assignment)
		# Overlay salary-slip fields (payment_days, gross_pay, start_date, …) last, so the
		# actual period context wins on a name collision with an Employee field (e.g. a saved
		# payslip keeps its own department/branch snapshot, not the employee's current one).
		slip_data = self.as_dict()
		# Exception: ctc is computed later by compute_ctc(), so it's still 0/unset here
		# drop it instead of overwriting the real value from Employee/SSA.
		slip_data.pop("ctc", None)
		data.update(slip_data)

		# shallow copy to store default amounts (without payment-days proration) for tax calculation
		default_data = data.copy()

		for key in COMPONENT_PARENTFIELDS:
			for d in self.get(key):
				default_data[d.abbr] = d.default_amount or 0
				data[d.abbr] = d.amount or 0

		return data, default_data

	def eval_condition_and_formula(self, struct_row, data):
		try:
			condition, formula, amount = struct_row.condition, struct_row.formula, struct_row.amount
			if condition and not _safe_eval(condition, self.whitelisted_globals, data):
				return None
			if struct_row.amount_based_on_formula and formula:
				# struct_row is a evaluated row (frappe._dict) from the SSA; precision is carried as an int
				amount = flt(_safe_eval(formula, self.whitelisted_globals, data), struct_row.precision)
			if amount:
				data[struct_row.abbr] = amount

			return amount

		except NameError as ne:
			throw_error_message(
				struct_row,
				ne,
				title=_("Name error"),
				description=_("This error can be due to missing or deleted field."),
			)
		except SyntaxError as se:
			throw_error_message(
				struct_row,
				se,
				title=_("Syntax error"),
				description=_("This error can be due to invalid syntax."),
			)
		except Exception as exc:
			throw_error_message(
				struct_row,
				exc,
				title=_("Error in formula or condition"),
				description=_("This error can be due to invalid formula or condition."),
			)
			raise

	def add_employee_benefits(self):
		# Fetch employee benefits based on mandatory benefit application setting, get amounts for accrual or payouts for each and add to salary slip accrued_benefits/earnings table
		if not self.payroll_period:
			return

		self.benefit_details_parent, self.benefit_details_doctype = get_benefits_details_parent(
			self.employee, self.payroll_period.name, self._salary_structure_assignment.name
		)

		if not self.benefit_details_parent:
			return

		SalaryComponent = frappe.qb.DocType("Salary Component")
		EmployeeBenefitDetail = frappe.qb.DocType(self.benefit_details_doctype)
		employee_benefits = (
			frappe.qb.from_(EmployeeBenefitDetail)
			.join(SalaryComponent)
			.on(EmployeeBenefitDetail.salary_component == SalaryComponent.name)
			.select(
				EmployeeBenefitDetail.salary_component,
				EmployeeBenefitDetail.amount.as_("yearly_amount"),
				SalaryComponent.payout_method,
				SalaryComponent.depends_on_payment_days,
				SalaryComponent.round_to_the_nearest_integer,
				SalaryComponent.final_cycle_accrual_payout,
			)
			.where(EmployeeBenefitDetail.parent == self.benefit_details_parent)
			.where(SalaryComponent.is_flexible_benefit == 1)
			.where(SalaryComponent.accrual_component == 1)
			.run(as_dict=True)
		)

		if employee_benefits:
			employee_benefits = self.get_current_period_employee_benefit_amounts(employee_benefits)
			self.add_current_period_employee_benefits(employee_benefits)

	def add_current_period_employee_benefits(self, employee_benefits: dict):
		"""Add flexible benefit payouts and accruals to salary slip Accrued Benefits table. Maintain benefit_ledger_components list to track accruals and payouts in this payroll cycle to be added to Employee Benefit Ledger."""
		for benefit in employee_benefits:
			if benefit.amount <= 0:
				continue

			earning_component = get_salary_component_data(benefit.salary_component)
			if not earning_component.is_flexible_benefit:
				continue

			if benefit.is_accrual:
				self.append(
					"accrued_benefits",
					{
						"salary_component": benefit.salary_component,
						"amount": benefit.amount,
					},
				)
			else:
				self.update_component_row(
					earning_component,
					benefit.amount,
					"earnings",
				)

			transaction_type = "Accrual" if benefit.is_accrual else "Payout"
			remarks = "Pro rata flexible benefit accrual" if benefit.is_accrual else "Flexible benefit payout"

			self.benefit_ledger_components.append(
				{
					"salary_component": benefit.salary_component,
					"is_accrual": benefit.is_accrual,
					"amount": flt(benefit.amount),
					"transaction_type": transaction_type,
					"flexible_benefit": 1,
					"yearly_benefit": benefit.get("yearly_amount", 0),
					"remarks": remarks,
				}
			)

	def get_current_period_employee_benefit_amounts(self, employee_benefits: dict) -> dict:
		"""Calculate employee benefit amounts for the current salary slip period based on payout method."""
		from collections import defaultdict

		is_last_payroll_cycle = False
		if self.payroll_period and (
			getdate(self.payroll_period.end_date) <= getdate(self.end_date)
			or (self.relieving_date and getdate(self.relieving_date) <= getdate(self.end_date))
		):
			is_last_payroll_cycle = True

		total_sub_periods = get_period_factor(
			self.employee,
			self.start_date,
			self.end_date,
			self.payroll_frequency,
			self.payroll_period,
		)[0]

		ledger_map = self._get_benefit_ledger_entries(employee_benefits)
		precision = frappe.get_precision("Employee Benefit Detail", "amount")

		# Process each benefit according to its payout method
		for benefit in employee_benefits:
			current_period_benefit = benefit.yearly_amount / total_sub_periods if total_sub_periods else 0
			if benefit.depends_on_payment_days:
				current_period_benefit = (
					flt(current_period_benefit) * flt(self.payment_days) / flt(self.total_working_days)
				)

			# Get accrued and paid totals for this benefit
			total_accrued = ledger_map[benefit.salary_component].get("Accrual", 0)
			total_paid = ledger_map[benefit.salary_component].get("Payout", 0)

			current_period_benefit, is_accrual = self._get_benefit_amount_and_transaction_type(
				benefit, current_period_benefit, total_accrued, total_paid, is_last_payroll_cycle
			)

			current_period_benefit = flt(current_period_benefit, precision)
			if benefit.round_to_the_nearest_integer:
				current_period_benefit = rounded(current_period_benefit or 0)
			benefit.is_accrual = is_accrual
			benefit.amount = current_period_benefit

		return employee_benefits

	def _get_benefit_ledger_entries(self, employee_benefits):
		"""Fetch existing benefit ledger entries and map amounts by benefit salary component and transaction type."""
		from collections import defaultdict

		ledger_entries = frappe.get_all(
			"Employee Benefit Ledger",
			filters={
				"employee": self.employee,
				"salary_component": ["in", [benefit.salary_component for benefit in employee_benefits]],
				"payroll_period": self.payroll_period.name,
			},
			fields=["salary_component", "transaction_type", "amount"],
		)
		benefit_ledger_map = defaultdict(lambda: defaultdict(float))
		for entry in ledger_entries:
			benefit_ledger_map[entry["salary_component"]][entry["transaction_type"]] += entry["amount"]

		return benefit_ledger_map

	def _get_benefit_amount_and_transaction_type(
		self, benefit, current_period_benefit, total_accrued, total_paid, is_last_payroll_cycle
	):  # Process according to payout method
		is_accrual = 1

		if benefit.payout_method == "Accrue and payout at end of payroll period":
			current_period_benefit, is_accrual = self._get_final_period_benefit_payout(
				benefit, current_period_benefit, total_accrued, total_paid, is_last_payroll_cycle
			)
		elif benefit.payout_method == "Accrue per cycle, pay only on claim":
			current_period_benefit, is_accrual = self._get_claim_based_benefit_payout(
				benefit, current_period_benefit, total_accrued, total_paid, is_last_payroll_cycle
			)

		return current_period_benefit, is_accrual

	def _get_final_period_benefit_payout(
		self, benefit, current_period_benefit, total_accrued, total_paid, is_last_payroll_cycle
	):
		"""Process 'Accrue and payout at end of payroll period' benefit"""
		is_accrual = 1
		benefit_claims = [
			row
			for row in self.earnings
			if row.salary_component == benefit.salary_component and getattr(row, "additional_salary", None)
		]  # Any claims for this benefit component to be paid via additional salary in this payroll cycle
		claimed_amount = sum(row.amount for row in benefit_claims) if benefit_claims else 0
		total_paid += claimed_amount

		if 0 < (benefit.yearly_amount - total_accrued) < current_period_benefit:
			current_period_benefit = (
				benefit.yearly_amount - total_accrued
			)  # Limit benefit amount to remaining yearly amount

		if is_last_payroll_cycle:  # On last payroll cycle, pay out all accrued benefits
			current_period_benefit = max(total_accrued + current_period_benefit - total_paid, 0)
			is_accrual = 0

		return current_period_benefit, is_accrual

	def _get_claim_based_benefit_payout(
		self, benefit, current_period_benefit, total_accrued, total_paid, is_last_payroll_cycle
	):
		"""Process 'Accrue per cycle, pay only on claim' benefits.
		Always record the full entitlement for the current cycle, even if part of it
		was already claimed. This ensures the Employee Benefit Ledger shows
		the correct total entitlement for accurate future claim balance calculations.
		"""
		is_accrual = 1
		benefit_claims = [
			row
			for row in self.earnings
			if row.salary_component == benefit.salary_component and getattr(row, "additional_salary", None)
		]
		claimed_amount = sum(row.amount for row in benefit_claims) if benefit_claims else 0
		total_paid += claimed_amount

		if 0 < (benefit.yearly_amount - total_accrued) < current_period_benefit:
			current_period_benefit = (
				benefit.yearly_amount - total_accrued
			)  # Limit benefit amount to remaining yearly amount

		# Pay out all unclaimed benefits in final cycle if final payout option is enabled
		if is_last_payroll_cycle and benefit.final_cycle_accrual_payout:
			current_period_benefit = max(total_accrued + current_period_benefit - total_paid, 0)
			is_accrual = 0

		return current_period_benefit, is_accrual

	def add_additional_salary_components(self, component_type):
		additional_salaries = get_additional_salaries(
			self.employee, self.start_date, self.end_date, component_type
		)

		for additional_salary in additional_salaries:
			component_data = get_salary_component_data(additional_salary.component)
			# keep a zero tax overwrite so tax is not recalculated from the slabs
			remove_if_zero_valued = (
				frappe.get_cached_value(
					"Salary Component", additional_salary.component, "remove_if_zero_valued"
				)
				and not component_data.variable_based_on_taxable_salary
			)
			# apply a zero overwrite so the structure amount is removed
			if (
				flt(additional_salary.amount) == 0
				and remove_if_zero_valued
				and not additional_salary.overwrite
			):
				continue
			self.update_component_row(
				component_data,
				additional_salary.amount,
				component_type,
				additional_salary,
				is_recurring=additional_salary.is_recurring,
				remove_if_zero_valued=remove_if_zero_valued,
			)

			if (
				component_type == "earnings"
				and hasattr(self, "benefit_ledger_components")
				and flt(additional_salary.amount)
			):
				if (
					additional_salary.ref_doctype == "Employee Benefit Claim"
					and component_data.is_flexible_benefit
				) or component_data.accrual_component:
					# track benefit claim or accrual component payout to record in Employee Benefit Ledger
					if additional_salary.ref_doctype == "Employee Benefit Claim":
						remarks = f"Payout against Employee Benefit Claim {additional_salary.ref_docname}"
						flexible_benefit = 1
					else:
						remarks = "Accrual Component payout via Additional Salary"
						flexible_benefit = 0

					self.benefit_ledger_components.append(
						{
							"salary_component": additional_salary.component,
							"amount": additional_salary.amount,
							"is_accrual": 0,
							"transaction_type": "Payout",
							"flexible_benefit": flexible_benefit,
							"remarks": remarks,
						}
					)

	def add_tax_components(self):
		# Calculate variable_based_on_taxable_salary after all components updated in salary slip
		tax_components, self.other_deduction_components = [], []
		for d in self._evaluated_components["deductions"]:
			if d.variable_based_on_taxable_salary == 1 and not d.formula and not flt(d.amount):
				tax_components.append(d.salary_component)
			else:
				self.other_deduction_components.append(d.salary_component)

		# consider manually added tax component
		if not tax_components:
			tax_components = [
				d.salary_component for d in self.get("deductions") if d.variable_based_on_taxable_salary
			]

		if self.is_new() and not tax_components:
			tax_components = self.get_tax_components()
			frappe.msgprint(
				_(
					"Added tax components from the Salary Component master as the salary structure didn't have any tax component."
				),
				indicator="blue",
				alert=True,
			)

		self._component_based_variable_tax = {}
		if tax_components and self.payroll_period and self.salary_structure:
			self.tax_slab = self.get_income_tax_slabs()
			self.compute_taxable_earnings_for_year()

		if self.handle_additional_salary_tax_component():
			self._component_based_variable_tax.setdefault(self.additional_salary_component, {})
			self.calculate_variable_tax(self.additional_salary_component, True)
			return

		for tax_component in tax_components:
			self._component_based_variable_tax.setdefault(tax_component, {})
			self.calculate_variable_based_on_taxable_salary(tax_component)
			if self._component_based_variable_tax[tax_component]:
				tax_amount = self._component_based_variable_tax[tax_component]["current_tax_amount"]
				tax_row = get_salary_component_data(tax_component)
				self.update_component_row(tax_row, tax_amount, "deductions")

	def get_tax_components(self) -> list:
		"""
		Returns:
		        list: A list of tax components specific to the company.
		        If no tax components are defined for the company,
		        it returns the default tax components.
		"""
		tax_components = frappe.cache().get_value(
			TAX_COMPONENTS_BY_COMPANY, self._fetch_tax_components_by_company
		)

		default_tax_components = tax_components.get("default", [])
		return tax_components.get(self.company, default_tax_components)

	def _fetch_tax_components_by_company(self) -> dict:
		"""
		Returns:
		    dict: A dictionary containing tax components grouped by company.

		Raises:
		    None
		"""

		tax_components = {}
		sc = frappe.qb.DocType("Salary Component")
		sca = frappe.qb.DocType("Salary Component Account")

		components = (
			frappe.qb.from_(sc)
			.left_join(sca)
			.on(sca.parent == sc.name)
			.select(
				sc.name,
				sca.company,
			)
			.where(sc.variable_based_on_taxable_salary == 1)
			.where(sc.disabled == 0)
		).run(as_dict=True)

		for component in components:
			key = component.company or "default"
			tax_components.setdefault(key, [])
			tax_components[key].append(component.name)

		return tax_components

	def handle_additional_salary_tax_component(self) -> bool:
		component = next(
			(d for d in self.get("deductions") if d.variable_based_on_taxable_salary and d.additional_salary),
			None,
		)

		if not component:
			return False

		additional_salary = frappe.db.get_value(
			"Additional Salary",
			component.additional_salary,
			["amount", "overwrite_salary_structure_amount"],
			as_dict=1,
		)
		self.additional_salary_amount = additional_salary.amount
		self.additional_salary_component = component.salary_component

		if additional_salary.overwrite_salary_structure_amount:
			return True
		else:
			# overwriting disabled, remove addtional salary tax component
			self.get("deductions", []).remove(component)
			return False

	def update_component_row(
		self,
		component_data,
		amount,
		component_type,
		additional_salary=None,
		is_recurring=0,
		data=None,
		default_amount=None,
		remove_if_zero_valued=None,
	):
		component_row = None
		for d in self.get(component_type):
			if d.salary_component != component_data.salary_component:
				continue

			if (not d.additional_salary and (not additional_salary or additional_salary.overwrite)) or (
				additional_salary and additional_salary.name == d.additional_salary
			):
				component_row = d
				break

		if additional_salary and additional_salary.overwrite:
			# Additional Salary with overwrite checked, remove default rows of same component
			self.set(
				component_type,
				[
					d
					for d in self.get(component_type)
					if d.salary_component != component_data.salary_component
					or (d.additional_salary and additional_salary.name != d.additional_salary)
					or d == component_row
				],
			)

		if not component_row:
			if not (amount or default_amount) and remove_if_zero_valued:
				return

			component_row = self.append(component_type)
			for attr in COMPONENT_ROW_FLAGS:
				component_row.set(attr, component_data.get(attr))

		if additional_salary:
			if additional_salary.overwrite:
				component_row.additional_amount = flt(
					flt(amount) - flt(component_row.get("default_amount", 0)),
					component_row.precision("additional_amount"),
				)
			else:
				component_row.default_amount = 0
				component_row.additional_amount = amount

			component_row.is_recurring_additional_salary = is_recurring
			component_row.additional_salary = additional_salary.name
			component_row.deduct_full_tax_on_selected_payroll_date = (
				additional_salary.deduct_full_tax_on_selected_payroll_date
			)
		else:
			component_row.default_amount = default_amount or amount
			component_row.additional_amount = 0
			component_row.deduct_full_tax_on_selected_payroll_date = (
				component_data.deduct_full_tax_on_selected_payroll_date
			)

		component_row.amount = amount

		if not self.skip_payment_days_adjustment(component_row):
			self.update_component_amount_based_on_payment_days(component_row, remove_if_zero_valued)

		if data:
			data[component_row.abbr] = component_row.amount

	def update_component_amount_based_on_payment_days(self, component_row, remove_if_zero_valued=None):
		component_row.amount = self.get_amount_based_on_payment_days(component_row)[0]

		# remove 0 valued components that have been updated later
		if component_row.amount == 0 and remove_if_zero_valued:
			self.remove(component_row)

	def set_precision_for_component_amounts(self):
		for component_type in COMPONENT_PARENTFIELDS:
			for component_row in self.get(component_type):
				component_row.amount = flt(component_row.amount, component_row.precision("amount"))

	def calculate_variable_based_on_taxable_salary(self, tax_component):
		if not self.payroll_period:
			if get_payroll_period(self.start_date, self.start_date, self.company) and get_payroll_period(
				self.end_date, self.end_date, self.company
			):
				frappe.throw(
					_(
						"Salary Slip period {0} to {1} spans two Payroll Periods, cannot calculate {2}. Align the payroll dates with the Payroll Period boundaries."
					).format(formatdate(self.start_date), formatdate(self.end_date), tax_component),
					title=_("Payroll Period Mismatch"),
				)

			frappe.msgprint(
				_("Start and end dates not in a valid Payroll Period, cannot calculate {0}.").format(
					tax_component
				)
			)
			return

		return self.calculate_variable_tax(tax_component)

	def calculate_variable_tax(self, tax_component, has_additional_salary_tax_component=False):
		self.previous_total_paid_taxes = self.get_tax_paid_in_period(
			self.payroll_period.start_date, self.start_date, tax_component
		)

		# Structured tax amount
		eval_locals, default_data = self.get_data_for_eval()
		self.total_structured_tax_amount, __ = calculate_tax_by_tax_slab(
			self.total_taxable_earnings_without_full_tax_addl_components,
			self.tax_slab,
			self.whitelisted_globals,
			eval_locals,
		)

		# the tax row is prorated by payment days, so the current period counts only as that share
		payment_days_share = 1
		if not has_additional_salary_tax_component:
			tax_row = next(
				(
					d
					for d in self.get("deductions")
					if d.salary_component == tax_component and not d.additional_salary
				),
				None,
			) or get_salary_component_data(tax_component)
			if cint(tax_row.depends_on_payment_days) and cint(self.total_working_days):
				payment_days_share = flt(self.payment_days) / cint(self.total_working_days)

		remaining_sub_periods = self.remaining_sub_periods - 1 + payment_days_share

		if has_additional_salary_tax_component:
			self.current_structured_tax_amount = self.additional_salary_amount
		elif remaining_sub_periods > 0:
			self.current_structured_tax_amount = (
				self.total_structured_tax_amount - self.previous_total_paid_taxes
			) / remaining_sub_periods
		else:
			self.current_structured_tax_amount = 0.0

		# Total taxable earnings with additional earnings with full tax
		self.full_tax_on_additional_earnings = 0.0
		if self.current_additional_earnings_with_full_tax:
			self.total_tax_amount, __ = calculate_tax_by_tax_slab(
				self.total_taxable_earnings, self.tax_slab, self.whitelisted_globals, eval_locals
			)
			self.full_tax_on_additional_earnings = self.total_tax_amount - self.total_structured_tax_amount

		self.current_tax_amount = max(
			0,
			flt(
				self.current_structured_tax_amount
				if has_additional_salary_tax_component
				else (self.current_structured_tax_amount + self.full_tax_on_additional_earnings)
			),
		)
		self.current_tax_amount_for_payment_days = flt(self.current_tax_amount * payment_days_share)

		self._component_based_variable_tax[tax_component].update(
			{
				"previous_total_paid_taxes": self.previous_total_paid_taxes,
				"total_structured_tax_amount": self.total_structured_tax_amount,
				"current_structured_tax_amount": self.current_structured_tax_amount,
				"full_tax_on_additional_earnings": self.full_tax_on_additional_earnings,
				"current_tax_amount": self.current_tax_amount,
				"current_tax_amount_for_payment_days": self.current_tax_amount_for_payment_days,
			}
		)

	def get_income_tax_slabs(self):
		income_tax_slab = self._salary_structure_assignment.income_tax_slab

		if not income_tax_slab:
			frappe.throw(
				_("Income Tax Slab not set in Salary Structure Assignment: {0}").format(
					get_link_to_form("Salary Structure Assignment", self._salary_structure_assignment.name)
				),
				title=_("Missing Tax Slab"),
			)

		income_tax_slab_doc = frappe.get_cached_doc("Income Tax Slab", income_tax_slab)
		if income_tax_slab_doc.docstatus != 1:
			frappe.throw(_("Income Tax Slab: {0} is not submitted").format(income_tax_slab))

		if income_tax_slab_doc.disabled:
			frappe.throw(_("Income Tax Slab: {0} is disabled").format(income_tax_slab))

		if getdate(income_tax_slab_doc.effective_from) > getdate(self.payroll_period.start_date):
			frappe.throw(
				_("Income Tax Slab must be effective on or before Payroll Period Start Date: {0}").format(
					self.payroll_period.start_date
				)
			)

		return income_tax_slab_doc

	def get_taxable_earnings_for_prev_period(self, start_date, end_date, allow_tax_exemption=False):
		exempted_amount = 0
		taxable_earnings = self.get_salary_slip_details(
			start_date, end_date, parentfield="earnings", is_tax_applicable=1
		)

		if allow_tax_exemption:
			exempted_amount = self.get_salary_slip_details(
				start_date, end_date, parentfield="deductions", exempted_from_income_tax=1
			)

		opening_taxable_earning = self.get_opening_for("taxable_earnings_till_date", start_date, end_date)

		return (taxable_earnings + opening_taxable_earning) - exempted_amount, exempted_amount

	def get_opening_for(self, field_to_select, start_date, end_date):
		if self._salary_structure_assignment.from_date < self.payroll_period.start_date:
			return 0
		if self._salary_structure_assignment.get(field_to_select):
			return self._salary_structure_assignment.get(field_to_select)

		# a revision within the period carries no opening, so take it from the earliest assignment
		return (
			frappe.db.get_value(
				"Salary Structure Assignment",
				{
					"employee": self.employee,
					"company": self.company,
					"docstatus": 1,
					"from_date": (
						"between",
						[self.payroll_period.start_date, self._salary_structure_assignment.from_date],
					),
				},
				field_to_select,
				order_by="from_date asc",
			)
			or 0
		)

	def get_salary_slip_details(
		self,
		start_date,
		end_date,
		parentfield,
		salary_component=None,
		is_tax_applicable=None,
		is_flexible_benefit=0,
		exempted_from_income_tax=0,
		variable_based_on_taxable_salary=0,
		field_to_select="amount",
	):
		ss = frappe.qb.DocType("Salary Slip")
		sd = frappe.qb.DocType("Salary Detail")

		field = sd.amount if field_to_select == "amount" else sd.additional_amount

		query = (
			frappe.qb.from_(ss)
			.join(sd)
			.on(sd.parent == ss.name)
			.select(Sum(field))
			.where(sd.parentfield == parentfield)
			.where(sd.is_flexible_benefit == is_flexible_benefit)
			.where(ss.docstatus == 1)
			.where(ss.employee == self.employee)
			.where(ss.start_date.between(start_date, end_date))
			.where(ss.end_date.between(start_date, end_date))
		)

		if is_tax_applicable is not None:
			query = query.where(sd.is_tax_applicable == is_tax_applicable)

		if exempted_from_income_tax:
			query = query.where(sd.exempted_from_income_tax == exempted_from_income_tax)

		if variable_based_on_taxable_salary:
			query = query.where(sd.variable_based_on_taxable_salary == variable_based_on_taxable_salary)

		if salary_component:
			query = query.where(sd.salary_component == salary_component)

		result = query.run()
		return flt(result[0][0]) if result else 0.0

	def get_tax_paid_in_period(self, start_date, end_date, tax_component):
		# find total_tax_paid, tax paid for benefit, additional_salary
		total_tax_paid = self.get_salary_slip_details(
			start_date,
			end_date,
			parentfield="deductions",
			salary_component=tax_component,
			variable_based_on_taxable_salary=1,
		)

		tax_deducted_till_date = self.get_opening_for("tax_deducted_till_date", start_date, end_date)

		return total_tax_paid + tax_deducted_till_date

	def get_taxable_earnings(self, allow_tax_exemption=False, based_on_payment_days=0):
		taxable_earnings = 0
		additional_income = 0
		additional_income_with_full_tax = 0
		amount_exempted_from_income_tax = 0

		for earning in self.earnings:
			if based_on_payment_days:
				amount, additional_amount = self.get_amount_based_on_payment_days(earning)
			else:
				if earning.additional_amount:
					amount, additional_amount = earning.amount or 0, earning.additional_amount or 0
				else:
					amount, additional_amount = earning.default_amount or 0, earning.additional_amount or 0

			if earning.is_tax_applicable:
				taxable_earnings += amount - additional_amount
				additional_income += additional_amount

				# Get additional amount based on future recurring additional salary
				if additional_amount and earning.is_recurring_additional_salary:
					additional_income += self.get_future_recurring_additional_amount(
						earning.additional_salary, earning.additional_amount
					)  # Used earning.additional_amount to consider the amount for the full month

				if earning.deduct_full_tax_on_selected_payroll_date:
					additional_income_with_full_tax += additional_amount

		if allow_tax_exemption:
			for ded in self.deductions:
				if ded.exempted_from_income_tax:
					amount, additional_amount = ded.amount, ded.additional_amount
					if based_on_payment_days:
						amount, additional_amount = self.get_amount_based_on_payment_days(ded)

					taxable_earnings -= flt(amount - additional_amount)
					additional_income -= additional_amount
					amount_exempted_from_income_tax += flt(amount - additional_amount)

					if additional_amount and ded.is_recurring_additional_salary:
						additional_income -= self.get_future_recurring_additional_amount(
							ded.additional_salary, ded.additional_amount
						)  # Used ded.additional_amount to consider the amount for the full month

		return frappe._dict(
			{
				"taxable_earnings": taxable_earnings,
				"additional_income": additional_income,
				"amount_exempted_from_income_tax": amount_exempted_from_income_tax,
				"additional_income_with_full_tax": additional_income_with_full_tax,
			}
		)

	def get_future_recurring_period(
		self,
		additional_salary,
	):
		to_date = frappe.db.get_value("Additional Salary", additional_salary, "to_date", cache=True)

		if self.relieving_date and (not to_date or getdate(self.relieving_date) < getdate(to_date)):
			to_date = self.relieving_date

		# future month count excluding current
		from_date, to_date = getdate(self.start_date), getdate(to_date)

		# If recurring period end date is beyond the payroll period,
		# last day of payroll period should be considered for recurring period calculation
		if getdate(to_date) > getdate(self.payroll_period.end_date):
			to_date = getdate(self.payroll_period.end_date)

		future_recurring_period = ((to_date.year - from_date.year) * 12) + (to_date.month - from_date.month)

		if future_recurring_period > 0 and to_date.month == from_date.month:
			future_recurring_period -= 1

		return future_recurring_period

	def get_future_recurring_additional_amount(self, additional_salary, monthly_additional_amount):
		future_recurring_additional_amount = 0

		future_recurring_period = self.get_future_recurring_period(additional_salary)

		if future_recurring_period > 0:
			future_recurring_additional_amount = (
				monthly_additional_amount * future_recurring_period
			)  # Used earning.additional_amount to consider the amount for the full month
		return future_recurring_additional_amount

	def skip_payment_days_adjustment(self, row):
		# Skip payment days adjustment for:
		# 1. Arrear/Payroll Correction additional salary - already calculated based on LWP days in previous cycles
		# 2. Employee Benefit Claim - payout often includes amount for previous cycles
		# 3. Accrual components - paid based on accrual amounts from previous cycles
		if row.accrual_component:
			return True

		return bool(row.additional_salary) and frappe.db.get_value(
			"Additional Salary", row.additional_salary, "ref_doctype", cache=True
		) in ["Arrear", "Payroll Correction", "Employee Benefit Claim"]

	def get_amount_based_on_payment_days(self, row):
		period_amount = self.get_period_component_amount(row)
		if period_amount is not None:
			return period_amount, 0

		amount, additional_amount = row.amount, row.additional_amount
		timesheet_component = getattr(self, "_timesheet_component", None)

		if self.skip_payment_days_adjustment(row):
			return amount, additional_amount

		if not row.additional_salary and not row.default_amount:
			amount, additional_amount = amount, additional_amount
		elif (
			self.salary_structure
			and cint(row.depends_on_payment_days)
			and flt(self.total_working_days)
			and not (
				row.additional_salary and row.default_amount
			)  # to identify overwritten additional salary
			and (
				row.salary_component != timesheet_component
				or getdate(self.start_date) < self.joining_date
				or (self.relieving_date and getdate(self.end_date) > self.relieving_date)
			)
		):
			additional_amount = flt(
				(flt(row.additional_amount) * flt(self.payment_days) / flt(self.total_working_days)),
				row.precision("additional_amount"),
			)
			amount = (
				flt(
					(flt(row.default_amount) * flt(self.payment_days) / flt(self.total_working_days)),
					row.precision("amount"),
				)
				+ additional_amount
			)

		elif (
			not self.payment_days
			and row.salary_component != timesheet_component
			and cint(row.depends_on_payment_days)
		):
			amount, additional_amount = 0, 0
		elif (
			not row.amount
			and row.additional_amount
			and not (row.additional_salary and row.default_amount)  # overwritten amount is final
		):
			amount = flt(row.additional_amount)

		# apply rounding
		if frappe.db.get_value(
			"Salary Component", row.salary_component, "round_to_the_nearest_integer", cache=True
		):
			amount, additional_amount = rounded(amount or 0), rounded(additional_amount or 0)

		return amount, additional_amount

	def get_total_exemption_amount(self):
		total_exemption_amount = 0
		if self.tax_slab.allow_tax_exemption:
			if self.deduct_tax_for_unsubmitted_tax_exemption_proof:
				exemption_proof = frappe.db.get_value(
					"Employee Tax Exemption Proof Submission",
					{"employee": self.employee, "payroll_period": self.payroll_period.name, "docstatus": 1},
					"exemption_amount",
					cache=True,
				)
				if exemption_proof:
					total_exemption_amount = exemption_proof
			else:
				declaration = frappe.db.get_value(
					"Employee Tax Exemption Declaration",
					{"employee": self.employee, "payroll_period": self.payroll_period.name, "docstatus": 1},
					"total_exemption_amount",
					cache=True,
				)
				if declaration:
					total_exemption_amount = declaration

		if self.tax_slab.standard_tax_exemption_amount:
			total_exemption_amount += flt(self.tax_slab.standard_tax_exemption_amount)

		return total_exemption_amount

	def get_income_form_other_sources(self):
		return (
			frappe.get_all(
				"Employee Other Income",
				filters={
					"employee": self.employee,
					"payroll_period": self.payroll_period.name,
					"company": self.company,
					"docstatus": 1,
				},
				fields=[{"SUM": "amount", "as": "total_amount"}],
			)[0].total_amount
			or 0.0
		)

	def get_component_totals(self, component_type, depends_on_payment_days=0):
		total = 0.0
		components = self.get(component_type) or []

		for d in components:
			if d.do_not_include_in_total:
				continue

			if depends_on_payment_days:
				amount = self.get_amount_based_on_payment_days(d)[0]
			else:
				amount = flt(d.amount, d.precision("amount"))

			total += amount

		return total

	def email_salary_slip(self):
		receiver = frappe.db.get_value("Employee", self.employee, "prefered_email", cache=True)
		payroll_settings = frappe.get_single("Payroll Settings")

		subject = f"Salary Slip - from {self.start_date} to {self.end_date}"
		message = _("Please see attachment")
		if payroll_settings.email_template:
			email_template = frappe.get_doc("Email Template", payroll_settings.email_template)
			context = self.as_dict()
			subject = frappe.render_template(email_template.subject, context)
			message = frappe.render_template(email_template.response, context)

		password = None
		if payroll_settings.encrypt_salary_slips_in_emails:
			password = generate_password_for_pdf(payroll_settings.password_policy, self.employee)
			if not payroll_settings.email_template:
				message += "<br>" + _(
					"Note: Your salary slip is password protected, the password to unlock the PDF is of the format {0}."
				).format(payroll_settings.password_policy)

		if receiver:
			posting_date = getdate(self.posting_date)
			email_args = {
				"sender": payroll_settings.sender_email,
				"recipients": [receiver],
				"message": message,
				"subject": subject,
				"attachments": [
					frappe.attach_print(self.doctype, self.name, file_name=self.name, password=password)
				],
				"reference_doctype": self.doctype,
				"reference_name": self.name,
				"send_after": posting_date if posting_date > getdate() else None,
			}
			if not frappe.flags.in_test:
				enqueue(method=frappe.sendmail, queue="short", timeout=300, is_async=True, **email_args)
			else:
				frappe.sendmail(**email_args)
		else:
			msgprint(_("{0}: Employee email not found, hence email not sent").format(self.employee_name))

	def update_status(self, salary_slip=None):
		for data in self.timesheets:
			if data.time_sheet:
				timesheet = frappe.get_doc("Timesheet", data.time_sheet)
				timesheet.salary_slip = salary_slip
				timesheet.flags.ignore_validate_update_after_submit = True
				timesheet.set_status()
				timesheet.save()

	def set_status(self, status=None):
		"""Get and update status"""
		if not status:
			status = self.get_status()
		self.db_set("status", status)

	def process_salary_structure(self, for_preview=0, lwp_days_corrected=None):
		"""Calculate salary after salary structure details have been updated"""
		self._without_period_split = for_preview
		if self.payroll_frequency:
			self.get_date_details()
		self.pull_emp_details()
		self.get_working_days_details(for_preview=for_preview, lwp_days_corrected=lwp_days_corrected)
		self.calculate_net_pay()

	def pull_emp_details(self):
		account_details = frappe.get_cached_value(
			"Employee", self.employee, ["bank_name", "bank_ac_no", "salary_mode"], as_dict=1
		)
		if account_details:
			self.mode_of_payment = account_details.salary_mode
			self.bank_name = account_details.bank_name
			self.bank_account_no = account_details.bank_ac_no

	@frappe.whitelist()
	def process_salary_based_on_working_days(self) -> None:
		self.get_working_days_details(lwp=self.leave_without_pay)
		self.calculate_net_pay()

	@frappe.whitelist()
	def set_totals(self) -> None:
		self.gross_pay = 0.0
		if self.salary_slip_based_on_timesheet == 1:
			self.calculate_total_for_salary_slip_based_on_timesheet()
		else:
			self.gross_pay = self.get_component_totals("earnings")
			self.total_deduction = self.get_component_totals("deductions")
			self.net_pay = (
				flt(self.gross_pay) - flt(self.total_deduction) - flt(self.get("total_loan_repayment"))
			)
		self.set_base_totals()

	def set_base_totals(self):
		self.base_gross_pay = flt(self.gross_pay) * flt(self.exchange_rate)
		self.base_total_deduction = flt(self.total_deduction) * flt(self.exchange_rate)
		self.rounded_total = rounded(self.net_pay or 0)
		self.base_net_pay = flt(self.net_pay) * flt(self.exchange_rate)
		self.base_rounded_total = rounded(self.base_net_pay or 0)
		self.set_net_total_in_words()

	# calculate total working hours, earnings based on hourly wages and totals
	def calculate_total_for_salary_slip_based_on_timesheet(self):
		if self.timesheets:
			self.total_working_hours = 0
			for timesheet in self.timesheets:
				if timesheet.working_hours:
					self.total_working_hours += timesheet.working_hours

		wages_amount = self.total_working_hours * self.hour_rate
		self.base_hour_rate = flt(self.hour_rate) * flt(self.exchange_rate)
		salary_component = frappe.db.get_value(
			"Salary Structure", {"name": self.salary_structure}, "salary_component", cache=True
		)
		if self.earnings:
			for i, earning in enumerate(self.earnings):
				if earning.salary_component == salary_component:
					self.earnings[i].amount = wages_amount
				if not earning.do_not_include_in_total:
					self.gross_pay += flt(self.earnings[i].amount, earning.precision("amount"))
		self.net_pay = flt(self.gross_pay) - flt(self.total_deduction) - flt(self.get("total_loan_repayment"))

	def compute_year_to_date(self):
		year_to_date = 0
		period_start_date, period_end_date = self.get_year_to_date_period()

		salary_slip_sum = frappe.get_list(
			"Salary Slip",
			fields=[
				{"SUM": "net_pay", "as": "net_sum"},
				{"SUM": "gross_pay", "as": "gross_sum"},
				{"SUM": "base_net_pay", "as": "base_net_sum"},
				{"SUM": "base_gross_pay", "as": "base_gross_sum"},
			],
			filters={
				"employee": self.employee,
				"start_date": [">=", period_start_date],
				"end_date": ["<", self.start_date],
				"name": ["!=", self.name],
				"docstatus": 1,
			},
		)

		year_to_date = flt(salary_slip_sum[0].net_sum) if salary_slip_sum else 0.0
		gross_year_to_date = flt(salary_slip_sum[0].gross_sum) if salary_slip_sum else 0.0
		base_year_to_date = flt(salary_slip_sum[0].base_net_sum) if salary_slip_sum else 0.0
		base_gross_year_to_date = flt(salary_slip_sum[0].base_gross_sum) if salary_slip_sum else 0.0

		year_to_date += self.net_pay
		gross_year_to_date += self.gross_pay
		self.year_to_date = year_to_date
		self.gross_year_to_date = gross_year_to_date
		self.base_year_to_date = base_year_to_date + flt(self.base_net_pay)
		self.base_gross_year_to_date = base_gross_year_to_date + flt(self.base_gross_pay)

	def compute_month_to_date(self):
		month_to_date = 0
		first_day_of_the_month = get_first_day(self.start_date)
		salary_slip_sum = frappe.get_list(
			"Salary Slip",
			fields=[{"SUM": "net_pay", "as": "sum"}, {"SUM": "base_net_pay", "as": "base_sum"}],
			filters={
				"employee": self.employee,
				"start_date": [">=", first_day_of_the_month],
				"end_date": ["<", self.start_date],
				"name": ["!=", self.name],
				"docstatus": 1,
			},
		)

		month_to_date = flt(salary_slip_sum[0].sum) if salary_slip_sum else 0.0

		month_to_date += self.net_pay
		self.month_to_date = month_to_date
		base_month_to_date = flt(salary_slip_sum[0].base_sum) if salary_slip_sum else 0.0
		self.base_month_to_date = base_month_to_date + flt(self.base_net_pay)

	def compute_component_wise_year_to_date(self):
		period_start_date, period_end_date = self.get_year_to_date_period()

		ss = frappe.qb.DocType("Salary Slip")
		sd = frappe.qb.DocType("Salary Detail")

		for key in COMPONENT_PARENTFIELDS:
			for component in self.get(key):
				year_to_date = 0
				component_sum = (
					frappe.qb.from_(sd)
					.inner_join(ss)
					.on(sd.parent == ss.name)
					.select(Sum(sd.amount).as_("sum"))
					.where(
						(ss.employee == self.employee)
						& (sd.salary_component == component.salary_component)
						& (ss.start_date >= period_start_date)
						& (ss.end_date < self.start_date)
						& (ss.name != self.name)
						& (ss.docstatus == 1)
					)
				).run()

				year_to_date = flt(component_sum[0][0]) if component_sum else 0.0
				year_to_date += component.amount
				component.year_to_date = year_to_date

	def get_year_to_date_period(self):
		if self.payroll_period:
			period_start_date = self.payroll_period.start_date
			period_end_date = self.payroll_period.end_date
		else:
			# get dates based on fiscal year if no payroll period exists
			fiscal_year = get_fiscal_year(date=self.start_date, company=self.company, as_dict=1)
			period_start_date = fiscal_year.year_start_date
			period_end_date = fiscal_year.year_end_date

		return period_start_date, period_end_date

	def add_leave_balances(self):
		self.set("leave_details", [])

		if frappe.db.get_single_value("Payroll Settings", "show_leave_balances_in_salary_slip"):
			from hrms.hr.doctype.leave_application.leave_application import get_leave_details

			leave_details = get_leave_details(self.employee, self.end_date, True)

			for leave_type, leave_values in leave_details["leave_allocation"].items():
				self.append(
					"leave_details",
					{
						"leave_type": leave_type,
						"total_allocated_leaves": flt(leave_values.get("total_leaves")),
						"expired_leaves": flt(leave_values.get("expired_leaves")),
						"used_leaves": flt(leave_values.get("leaves_taken")),
						"pending_leaves": flt(leave_values.get("leaves_pending_approval")),
						"available_leaves": flt(leave_values.get("remaining_leaves")),
					},
				)

	def on_discard(self):
		self.db_set("status", "Cancelled")


def get_benefits_details_parent(employee, payroll_period, salary_structure_assignment):
	"""Returns the parent and doctype of benefit details based on the following logic:
	1. If 'Mandatory Benefit Application' is enabled in Payroll Settings, only consider Employee Benefit Application
	2. If not enabled, prefer Employee Benefit Application but fallback to Salary Structure Assignment if
	   former does not exist"""
	mandatory_benefit_application = frappe.db.get_single_value(
		"Payroll Settings", "mandatory_benefit_application"
	)
	benefit_details_parent = None
	benefit_details_doctype = None
	# Check if Employee Benefit Application exists
	employee_benefit_application = frappe.db.get_value(
		"Employee Benefit Application",
		{"employee": employee, "payroll_period": payroll_period, "docstatus": 1},
		"name",
	)

	if mandatory_benefit_application:
		# If mandatory, only consider Employee Benefit Application
		if employee_benefit_application:
			benefit_details_parent = employee_benefit_application
			benefit_details_doctype = "Employee Benefit Application Detail"
	else:
		# If not mandatory, prefer Employee Benefit Application but fallback to Salary Structure Assignment
		if employee_benefit_application:
			benefit_details_parent = employee_benefit_application
			benefit_details_doctype = "Employee Benefit Application Detail"
		else:
			benefit_details_parent = salary_structure_assignment
			benefit_details_doctype = "Employee Benefit Detail"

	return benefit_details_parent, benefit_details_doctype


def unlink_ref_doc_from_salary_slip(doc, method=None):
	"""Unlinks accrual Journal Entry from Salary Slips on cancellation"""
	linked_ss = frappe.get_all(
		"Salary Slip", filters={"journal_entry": doc.name, "docstatus": ["<", 2]}, pluck="name"
	)

	if linked_ss:
		for ss in linked_ss:
			ss_doc = frappe.get_doc("Salary Slip", ss)
			frappe.db.set_value("Salary Slip", ss_doc.name, "journal_entry", "")


class SystemFormattedDate(datetime.date):
	"""Date that renders in the system date format when interpolated into a password policy.

	Subclasses `date` so that policies relying on the underlying object, like
	`{date_of_birth.year}` or `{date_of_birth:%d%m%Y}`, keep working.
	"""

	def __str__(self):
		return formatdate(datetime.date(self.year, self.month, self.day))


class SystemFormattedDatetime(datetime.datetime):
	"""Datetime counterpart of `SystemFormattedDate`."""

	def __str__(self):
		return format_datetime(
			datetime.datetime(
				self.year, self.month, self.day, self.hour, self.minute, self.second, self.microsecond
			)
		)


def format_dates_in_system_format(value):
	# datetime is a subclass of date, so it has to be checked first
	if isinstance(value, datetime.datetime):
		return SystemFormattedDatetime(
			value.year, value.month, value.day, value.hour, value.minute, value.second, value.microsecond
		)
	if isinstance(value, datetime.date):
		return SystemFormattedDate(value.year, value.month, value.day)
	return value


def generate_password_for_pdf(policy_template, employee):
	employee = frappe.get_cached_doc("Employee", employee)
	values = {key: format_dates_in_system_format(value) for key, value in employee.as_dict().items()}
	return policy_template.format(**values)


def is_salary_split_on_assignment_change() -> bool:
	return bool(cint(frappe.db.get_single_value("Payroll Settings", "split_salary_on_assignment_change")))


def get_salary_component_data(component):
	# get_cached_value doesn't work here due to alias "name as salary_component"
	return frappe.db.get_value(
		"Salary Component",
		component,
		(
			"name as salary_component",
			"depends_on_payment_days",
			"salary_component_abbr as abbr",
			"do_not_include_in_total",
			"do_not_include_in_accounts",
			"is_tax_applicable",
			"is_flexible_benefit",
			"variable_based_on_taxable_salary",
			"accrual_component",
			"exempted_from_income_tax",
		),
		as_dict=1,
		cache=True,
	)


def get_payroll_payable_account(company, payroll_entry):
	if payroll_entry:
		payroll_payable_account = frappe.db.get_value(
			"Payroll Entry", payroll_entry, "payroll_payable_account", cache=True
		)
	else:
		payroll_payable_account = frappe.db.get_value(
			"Company", company, "default_payroll_payable_account", cache=True
		)

	return payroll_payable_account


def get_lwp_or_ppl_for_date_range(employee, start_date, end_date):
	LeaveApplication = frappe.qb.DocType("Leave Application")
	LeaveType = frappe.qb.DocType("Leave Type")

	leaves = (
		frappe.qb.from_(LeaveApplication)
		.inner_join(LeaveType)
		.on(LeaveType.name == LeaveApplication.leave_type)
		.select(
			LeaveApplication.name,
			LeaveType.is_ppl,
			LeaveType.fraction_of_daily_salary_per_leave,
			LeaveType.include_holiday,
			LeaveApplication.from_date,
			LeaveApplication.to_date,
			LeaveApplication.half_day,
			LeaveApplication.half_day_date,
		)
		.where(
			((LeaveType.is_lwp == 1) | (LeaveType.is_ppl == 1))
			& (LeaveApplication.docstatus == 1)
			& (LeaveApplication.status == "Approved")
			& (LeaveApplication.employee == employee)
			& ((LeaveApplication.salary_slip.isnull()) | (LeaveApplication.salary_slip == ""))
			& ((LeaveApplication.from_date <= end_date) & (LeaveApplication.to_date >= start_date))
		)
	).run(as_dict=True)

	leave_date_mapper = frappe._dict()
	for leave in leaves:
		if leave.from_date == leave.to_date:
			leave_date_mapper[leave.from_date] = leave
		else:
			date_diff = (getdate(leave.to_date) - getdate(leave.from_date)).days
			for i in range(date_diff + 1):
				date = add_days(leave.from_date, i)
				leave_date_mapper[date] = leave

	return leave_date_mapper


@frappe.whitelist()
def make_salary_slip_from_timesheet(source_name: str, target_doc: str | Document | None = None) -> Document:
	frappe.has_permission("Timesheet", "read", source_name, throw=True)
	target = frappe.new_doc("Salary Slip")
	set_missing_values(source_name, target)
	if not target.check_sal_struct():
		frappe.throw(
			_("Cannot create Salary Slip: no active Salary Structure is assigned to employee {0}.").format(
				frappe.bold(target.employee_name)
			)
		)

	timesheet_config = frappe.get_cached_value(
		"Salary Structure",
		target.salary_structure,
		["salary_slip_based_on_timesheet", "salary_component"],
		as_dict=True,
	)
	if not timesheet_config or not timesheet_config.salary_slip_based_on_timesheet:
		frappe.throw(
			_(
				"The Assigned Salary Structure {0} for the employee {1} is not configured for Salary Slip based on Timesheet."
			).format(frappe.bold(target.salary_structure), frappe.bold(target.employee_name))
		)
	if not timesheet_config.salary_component:
		frappe.throw(
			_(
				"The Assigned Salary Structure {0} for the employee {1} does not have a Salary Component configured for Salary Slip based on Timesheet."
			).format(frappe.bold(target.salary_structure), frappe.bold(target.employee_name))
		)
	target.run_method("get_emp_and_working_day_details")

	return target


def set_missing_values(time_sheet, target):
	doc = frappe.get_doc("Timesheet", time_sheet)
	target.employee = doc.employee
	target.employee_name = doc.employee_name
	target.salary_slip_based_on_timesheet = 1
	target.start_date = doc.start_date
	target.end_date = doc.end_date
	target.posting_date = doc.modified
	target.total_working_hours = doc.total_hours
	target.append("timesheets", {"time_sheet": doc.name, "working_hours": doc.total_hours})


def verify_lwp_days_corrected(employee, start_date, end_date, lwp_days_corrected):
	#  Verify that the provided lwp_days_corrected matches actual payroll corrections.
	PayrollCorrection = frappe.qb.DocType("Payroll Correction")
	SalarySlip = frappe.qb.DocType("Salary Slip")

	actual_days_reversed = (
		frappe.qb.from_(PayrollCorrection)
		.join(SalarySlip)
		.on(PayrollCorrection.salary_slip_reference == SalarySlip.name)
		.select(Sum(PayrollCorrection.days_to_reverse).as_("total_days"))
		.where(
			(PayrollCorrection.employee == employee)
			& (PayrollCorrection.docstatus == 1)
			& (SalarySlip.start_date == start_date)
			& (SalarySlip.end_date == end_date)
		)
	).run(pluck=True)

	actual_total = actual_days_reversed[0] or 0.0

	if lwp_days_corrected != actual_total:
		frappe.throw(
			_(
				"LWP Days Reversed ({0}) does not match actual Payroll Corrections total ({1}) for employee {2} from {3} to {4}"
			).format(lwp_days_corrected, actual_total, employee, start_date, end_date),
			title=_("Invalid LWP Days Reversed"),
		)

	return True


def on_doctype_update():
	frappe.db.add_index("Salary Slip", ["employee", "start_date", "end_date"])


@frappe.whitelist(methods=["POST"])
def enqueue_email_salary_slips(names: list | str) -> None:
	"""enqueue bulk emailing salary slips"""
	import json

	if isinstance(names, str):
		names = json.loads(names)

	names = list(dict.fromkeys(names))
	if len(names) > 2500:
		frappe.throw(
			_("You can email at most 2500 salary slips at a time."),
			title=_("Too Many Salary Slips"),
		)

	for name in names:
		frappe.has_permission("Salary Slip", "read", name, throw=True)

	frappe.enqueue("hrms.payroll.doctype.salary_slip.salary_slip.email_salary_slips", names=names)
	frappe.msgprint(
		_("Salary slip emails have been enqueued for sending. Check {0} for status.").format(
			f"""<a href='{frappe.utils.get_url_to_list("Email Queue")}' target='blank'>Email Queue</a>"""
		)
	)


def email_salary_slips(names) -> None:
	for name in names:
		salary_slip = frappe.get_doc("Salary Slip", name)
		salary_slip.email_salary_slip()
