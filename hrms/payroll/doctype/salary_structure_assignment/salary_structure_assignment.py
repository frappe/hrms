# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import (
	cint,
	date_diff,
	flt,
	fmt_money,
	get_first_day,
	get_last_day,
	get_link_to_form,
	getdate,
	nowdate,
	rounded,
)

import hrms
from hrms.payroll.doctype.payroll_period.payroll_period import get_payroll_period
from hrms.payroll.doctype.salary_structure.salary_structure import validate_max_benefit_for_flexible_benefit
from hrms.payroll.utils import (
	COMPONENT_EVAL_GLOBALS,
	CTC_SOLVER_TOLERANCE,
	_safe_eval,
	get_component_eval_context,
	resolve_base_for_ctc,
	sanitize_expression,
	throw_error_message,
)

# Fields copied from the salary structure component row onto each evaluated row
# handed to the salary slip. The slip reads these to build/identify slip rows.
SALARY_COMPONENT_FLAGS = (
	"salary_component",
	"abbr",
	"amount_based_on_formula",
	"statistical_component",
	"accrual_component",
	"depends_on_payment_days",
	"do_not_include_in_total",
	"do_not_include_in_accounts",
	"is_tax_applicable",
	"is_flexible_benefit",
	"variable_based_on_taxable_salary",
	"exempted_from_income_tax",
	"deduct_full_tax_on_selected_payroll_date",
)

PERIODS_PER_YEAR = {
	"Monthly": 12,
	"Fortnightly": 26,
	"Bimonthly": 24,
	"Weekly": 52,
	"Daily": 365,
}


class DuplicateAssignment(frappe.ValidationError):
	pass


class SalaryStructureAssignment(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from hrms.payroll.doctype.employee_benefit_detail.employee_benefit_detail import EmployeeBenefitDetail
		from hrms.payroll.doctype.employee_cost_center.employee_cost_center import EmployeeCostCenter

		amended_from: DF.Link | None
		annual_gross_earning: DF.Currency
		base: DF.Currency
		calculate_component_amount_from: DF.Literal["Base and Variable", "CTC"]
		company: DF.Link
		ctc: DF.Currency
		currency: DF.Link
		department: DF.Link | None
		designation: DF.Link | None
		employee: DF.Link
		employee_benefits: DF.Table[EmployeeBenefitDetail]
		employee_name: DF.Data | None
		employee_promotion: DF.Link | None
		from_date: DF.Date
		grade: DF.Link | None
		income_tax_slab: DF.Link | None
		leave_encashment_amount_per_day: DF.Currency
		max_benefits: DF.Currency
		payroll_cost_centers: DF.Table[EmployeeCostCenter]
		payroll_payable_account: DF.Link | None
		salary_structure: DF.Link
		tax_deducted_till_date: DF.Currency
		taxable_earnings_till_date: DF.Currency
		variable: DF.Currency
	# end: auto-generated types

	def validate(self):
		self.validate_dates()
		self.validate_employee_promotion()
		self.validate_company()
		self.validate_income_tax_slab()
		self.set_payroll_payable_account()
		self.validate_payroll_payable_account()
		validate_max_benefit_for_flexible_benefit(self.employee_benefits, self.max_benefits)

		if not self.get("payroll_cost_centers"):
			self.set_payroll_cost_centers()

		self.validate_cost_centers()
		self.validate_opening_entries()
		self.warn_about_missing_opening_entries()
		self.set_compensation()

	def before_update_after_submit(self):
		self.validate_ctc_unchanged()

	def on_update_after_submit(self):
		self.validate_cost_centers()

	def validate_ctc_unchanged(self):
		previous = self.get_doc_before_save()
		if previous and flt(previous.ctc) != flt(self.ctc):
			frappe.throw(
				_(
					"Total Cost To Company (CTC) cannot be changed from {0} to {1} after submission. Cancel and amend the assignment instead."
				).format(
					frappe.bold(fmt_money(previous.ctc, currency=self.currency)),
					frappe.bold(fmt_money(self.ctc, currency=self.currency)),
				),
				title=_("CTC Cannot Be Changed"),
			)

	def validate_dates(self):
		joining_date, relieving_date = frappe.db.get_value(
			"Employee", self.employee, ["date_of_joining", "relieving_date"]
		)

		if self.from_date:
			if frappe.db.exists(
				"Salary Structure Assignment",
				{"employee": self.employee, "from_date": self.from_date, "docstatus": 1},
			):
				frappe.throw(
					_("Salary Structure Assignment for Employee already exists"), DuplicateAssignment
				)

			if joining_date and getdate(self.from_date) < joining_date:
				frappe.throw(
					_("From Date {0} cannot be before employee's joining Date {1}").format(
						self.from_date, joining_date
					)
				)

			# flag - old_employee is for migrating the old employees data via patch
			if relieving_date and getdate(self.from_date) > relieving_date and not self.flags.old_employee:
				frappe.throw(
					_("From Date {0} cannot be after employee's relieving Date {1}").format(
						self.from_date, relieving_date
					)
				)

	def validate_employee_promotion(self):
		if not self.employee_promotion:
			return

		# a re-save of the same link cannot add a second assignment, so only a new link takes the locks
		new_link = self.is_new() or self.has_value_changed("employee_promotion")

		# the row lock stops two assignments being saved for one promotion at the same time
		promotion = frappe.db.get_value(
			"Employee Promotion",
			self.employee_promotion,
			["employee", "docstatus"],
			as_dict=True,
			for_update=new_link,
		)
		if not promotion or promotion.docstatus != 1 or promotion.employee != self.employee:
			frappe.throw(
				_("Employee Promotion {0} must be submitted and for employee {1}").format(
					get_link_to_form("Employee Promotion", self.employee_promotion), self.employee
				),
				title=_("Invalid Employee Promotion"),
			)

		if not new_link:
			return

		# a locking read sees rows committed after this transaction's snapshot
		if existing := get_promotion_assignments(self.employee_promotion, exclude=self.name, for_update=True):
			frappe.throw(
				_("Employee Promotion {0} already has Salary Structure Assignment {1}").format(
					get_link_to_form("Employee Promotion", self.employee_promotion),
					get_link_to_form("Salary Structure Assignment", existing[0].name),
				),
				title=_("Salary Structure Assignment Exists"),
			)

	def validate_company(self):
		salary_structure = frappe.db.get_value(
			"Salary Structure", self.salary_structure, ["company", "docstatus", "is_active"], as_dict=True
		)
		if self.company != salary_structure.company:
			frappe.throw(
				_("Salary Structure {0} does not belong to company {1}").format(
					frappe.bold(self.salary_structure), frappe.bold(self.company)
				)
			)

		if salary_structure.docstatus != 1 or salary_structure.is_active != "Yes":
			frappe.throw(
				_("Salary Structure {0} must be submitted and active").format(
					get_link_to_form("Salary Structure", self.salary_structure)
				)
			)

	def validate_income_tax_slab(self):
		tax_component = get_tax_component(self.salary_structure)
		if tax_component and not self.income_tax_slab:
			frappe.throw(
				_(
					"Income Tax Slab is mandatory since the Salary Structure {0} has a tax component {1}"
				).format(
					get_link_to_form("Salary Structure", self.salary_structure), frappe.bold(tax_component)
				),
				exc=frappe.MandatoryError,
				title=_("Missing Mandatory Field"),
			)

		if not self.income_tax_slab:
			return

		income_tax_slab = frappe.db.get_value(
			"Income Tax Slab", self.income_tax_slab, ["currency", "docstatus", "disabled"], as_dict=True
		)
		if income_tax_slab.docstatus != 1 or income_tax_slab.disabled:
			frappe.throw(
				_("Income Tax Slab {0} must be submitted and enabled").format(
					get_link_to_form("Income Tax Slab", self.income_tax_slab)
				)
			)

		if self.currency != income_tax_slab.currency:
			frappe.throw(
				_("Currency of selected Income Tax Slab should be {0} instead of {1}").format(
					self.currency, income_tax_slab.currency
				)
			)

	def set_payroll_payable_account(self):
		if not self.payroll_payable_account:
			payroll_payable_account = frappe.db.get_value(
				"Company", self.company, "default_payroll_payable_account"
			)
			if not payroll_payable_account:
				payroll_payable_account = frappe.db.get_value(
					"Account",
					{
						"account_name": _("Payroll Payable"),
						"company": self.company,
						"account_currency": frappe.db.get_value("Company", self.company, "default_currency"),
						"is_group": 0,
					},
				)
			self.payroll_payable_account = payroll_payable_account

	def validate_payroll_payable_account(self):
		if not self.payroll_payable_account:
			return

		account = frappe.db.get_value(
			"Account",
			self.payroll_payable_account,
			["company", "is_group", "root_type", "account_currency"],
			as_dict=True,
		)
		currencies = {self.currency, frappe.get_cached_value("Company", self.company, "default_currency")}
		if (
			not account
			or account.company != self.company
			or account.is_group
			or account.root_type != "Liability"
			or account.account_currency not in currencies
		):
			frappe.throw(
				_(
					"Payroll Payable Account {0} must be a non-group Liability account of company {1} in {2}"
				).format(
					frappe.bold(self.payroll_payable_account),
					frappe.bold(self.company),
					" / ".join(sorted(c for c in currencies if c)),
				),
				title=_("Invalid Payroll Payable Account"),
			)

	@frappe.whitelist()
	def set_payroll_cost_centers(self) -> None:
		self.payroll_cost_centers = []
		default_payroll_cost_center = self.get_payroll_cost_center()
		if default_payroll_cost_center:
			self.append(
				"payroll_cost_centers", {"cost_center": default_payroll_cost_center, "percentage": 100}
			)

	def get_payroll_cost_center(self):
		payroll_cost_center = frappe.db.get_value("Employee", self.employee, "payroll_cost_center")
		if not payroll_cost_center and self.department:
			payroll_cost_center = frappe.db.get_value("Department", self.department, "payroll_cost_center")

		return payroll_cost_center

	def validate_cost_centers(self):
		if not self.get("payroll_cost_centers"):
			return

		total_percentage = 0
		for entry in self.payroll_cost_centers:
			company = frappe.db.get_value("Cost Center", entry.cost_center, "company")
			if company != self.company:
				frappe.throw(
					_("Row {0}: Cost Center {1} does not belong to Company {2}").format(
						entry.idx, frappe.bold(entry.cost_center), frappe.bold(self.company)
					),
					title=_("Invalid Cost Center"),
				)

			total_percentage += flt(entry.percentage)

		if flt(total_percentage, 2) != 100:
			frappe.throw(_("Total percentage against cost centers should be 100"))

	def validate_opening_entries(self):
		if not (flt(self.taxable_earnings_till_date) or flt(self.tax_deducted_till_date)):
			return

		payroll_period = get_payroll_period(self.from_date, self.from_date, self.company)
		if not payroll_period:
			return

		SSA = frappe.qb.DocType("Salary Structure Assignment")
		earlier_assignment = (
			frappe.qb.from_(SSA)
			.select(SSA.name)
			.where(
				(SSA.employee == self.employee)
				& (SSA.company == self.company)
				& (SSA.docstatus == 1)
				& (SSA.name != (self.name or ""))
				& (SSA.from_date >= payroll_period.start_date)
				& (SSA.from_date < self.from_date)
				& ((SSA.taxable_earnings_till_date != 0) | (SSA.tax_deducted_till_date != 0))
			)
			.orderby(SSA.from_date)
			.limit(1)
		).run()
		if earlier_assignment:
			frappe.throw(
				_(
					"Opening entries for Payroll Period {0} are already set in {1}. Leave {2} and {3} empty on later assignments."
				).format(
					frappe.bold(payroll_period.name),
					get_link_to_form("Salary Structure Assignment", earlier_assignment[0][0]),
					frappe.bold(_("Taxable Earnings Till Date")),
					frappe.bold(_("Tax Deducted Till Date")),
				),
				title=_("Duplicate Opening Entries"),
			)

	def warn_about_missing_opening_entries(self):
		if (
			self.are_opening_entries_required()
			and not self.taxable_earnings_till_date
			and not self.tax_deducted_till_date
		):
			msg = _(
				"Please specify {0} and {1} from the previous employer (if any), for the correct tax calculation in future salary slips."
			).format(
				frappe.bold(_("Taxable Earnings Till Date")),
				frappe.bold(_("Tax Deducted Till Date")),
			)
			frappe.msgprint(
				msg,
				indicator="orange",
				title=_("Missing Opening Entries"),
			)

	def get_evaluated_components(self) -> frappe._dict:
		"""Evaluate all salary structure components for this assignment and return
		fully-evaluated rows the salary slip can consume directly.

		Earnings, deductions and employer contributions are evaluated in one
		shared pass (so a deduction formula can reference an earning abbr), each
		row carrying its full-cycle ``default_amount`` plus the flags the slip
		needs. This is period-independent: the (period-dependent) timesheet wage
		is built by the salary slip itself, not here. The slip consumes
		``default_amount`` directly and applies payment-days proration / tax on
		top (it re-evaluates each formula once against its prorated context for
		the actual ``amount``).
		"""
		_data, rows_by_type = self._evaluate_all_components()

		return frappe._dict(
			earnings=rows_by_type["earnings"],
			deductions=rows_by_type["deductions"],
			employer_contributions=rows_by_type["employer_contributions"],
		)

	def get_timesheet_config(self) -> frappe._dict:
		"""Lightweight read of the linked structure's timesheet settings, needed
		by the slip early (before component evaluation runs)."""
		ss = (
			frappe.get_cached_value(
				"Salary Structure",
				self.salary_structure,
				["salary_slip_based_on_timesheet", "hour_rate", "salary_component"],
				as_dict=True,
			)
			or frappe._dict()
		)
		return frappe._dict(
			based_on_timesheet=cint(ss.salary_slip_based_on_timesheet),
			hour_rate=flt(ss.hour_rate),
			timesheet_component=ss.salary_component,
		)

	def set_compensation(self) -> None:
		if self.calculate_component_amount_from == "CTC" and flt(self.ctc) <= 0:
			frappe.throw(
				_("Set the Total Cost To Company (CTC) to calculate component amounts from it"),
				title=_("Missing CTC"),
			)

		ctc_adjusted = self.set_base_from_ctc()
		self.calculate_ctc_and_gross()

		if ctc_adjusted:
			frappe.msgprint(
				_("CTC set to {0}, the closest this salary structure can produce.").format(
					fmt_money(self.ctc, currency=self.currency)
				),
				indicator="orange",
				alert=True,
			)

	def set_base_from_ctc(self) -> bool:
		if self.calculate_component_amount_from != "CTC" or not self.salary_structure or flt(self.ctc) <= 0:
			return False

		target_ctc = flt(self.ctc)
		self.base, achieved_ctc = resolve_base_for_ctc(self, flt(self.base), target_ctc)

		return abs(achieved_ctc - target_ctc) > CTC_SOLVER_TOLERANCE

	def calculate_ctc_and_gross(self) -> None:
		if not self.salary_structure:
			self.annual_gross_earning = 0
			self.ctc = 0
			return

		salary_structure = frappe.get_cached_doc("Salary Structure", self.salary_structure)
		periods = PERIODS_PER_YEAR.get(salary_structure.payroll_frequency, 12)

		data, rows_by_type = self._evaluate_all_components()

		# Reuse the per-period gross already computed in the eval context: payable
		# earnings only (excludes statistical and do_not_include_in_total), matching
		# the salary slip's gross_pay.
		gross_per_period = flt(data.get("gross_pay"))

		# CTC also includes costs that are part of CTC but not payable: do_not_include_in_total
		# earnings (shown on the slip, excluded from gross) and employer contributions (off-slip).
		non_payable_earnings_per_period = sum(
			flt(r.default_amount)
			for r in rows_by_type["earnings"]
			if not r.statistical_component and r.do_not_include_in_total
		)
		employer_per_period = sum(
			flt(r.default_amount)
			for r in rows_by_type["employer_contributions"]
			if not r.statistical_component
		)

		self.annual_gross_earning = flt(gross_per_period * periods, self.precision("annual_gross_earning"))
		self.ctc = flt(
			(gross_per_period + non_payable_earnings_per_period + employer_per_period) * periods,
			self.precision("ctc"),
		)

	def _evaluate_all_components(self) -> tuple[frappe._dict, dict]:
		"""Single shared-context pass over earnings -> deductions ->
		employer_contributions. Returns the final context and evaluated rows by
		type. Does not mutate the cached salary structure doc."""
		salary_structure = frappe.get_cached_doc("Salary Structure", self.salary_structure)
		data = self._get_component_eval_context()

		rows_by_type = {}
		rows_by_type["earnings"] = self._evaluate_component_table(
			salary_structure.get("earnings") or [], data
		)

		# Expose full-cycle gross_pay so deduction / employer-contribution formulas can
		# reference it (e.g. PF, ESI), mirroring how the salary slip sets gross_pay after
		# earnings and before deductions.
		data["gross_pay"] = sum(
			flt(r.default_amount)
			for r in rows_by_type["earnings"]
			if not r.statistical_component and not r.do_not_include_in_total
		)

		rows_by_type["deductions"] = self._evaluate_component_table(
			salary_structure.get("deductions") or [], data
		)
		rows_by_type["employer_contributions"] = self._evaluate_component_table(
			salary_structure.get("employer_contributions") or [], data
		)

		# last, so the hook can read every abbr resolved above
		self.apply_regional_ctc_components(rows_by_type, data)

		return data, rows_by_type

	@hrms.allow_regional
	def apply_regional_ctc_components(self, rows_by_type: dict, data: frappe._dict) -> None:
		"""Hook point for statutory employer contributions a formula cannot express.

		Add rows via ``upsert_employer_contribution``. Never mutate ``self`` or the
		cached Salary Structure -- both are shared across a Payroll Entry run.
		"""
		pass

	def upsert_employer_contribution(
		self, rows_by_type: dict, data: frappe._dict, salary_component: str, amount: float
	) -> frappe._dict | None:
		"""Add or replace an employer contribution row, keyed by component.

		A zero amount clears an existing row but never adds one.
		"""
		# the structure row calls it `abbr`, the component `salary_component_abbr`
		fields = [f for f in SALARY_COMPONENT_FLAGS if f != "abbr"] + ["salary_component_abbr"]
		component = frappe.db.get_value("Salary Component", salary_component, fields, as_dict=True)
		if not component:
			return None

		rows = rows_by_type["employer_contributions"]
		row = next((r for r in rows if r.salary_component == salary_component), None)

		if row is None:
			if not flt(amount):
				return None

			row = frappe._dict(
				condition=None,
				condition_met=True,
				formula=None,
				precision=frappe.get_precision("Salary Detail", "amount"),
			)
			for field in SALARY_COMPONENT_FLAGS:
				row[field] = component.get(field)
			row.salary_component = salary_component
			row.abbr = component.salary_component_abbr
			rows.append(row)
		else:
			row.condition = None
			row.formula = None
			row.amount_based_on_formula = 0

		value = flt(amount, row.precision)
		row.default_amount = value
		row.amount = value
		if row.abbr:
			data[row.abbr] = value

		return row

	def _get_component_eval_context(self) -> frappe._dict:
		data = get_component_eval_context(self.employee, self.as_dict())

		# The SSA has no salary slip, so formulas referencing slip period fields (e.g.
		# start_date) would raise NameError. Seed a full cycle -- the period containing
		# from_date -- with no LWP/absence so proration-based formulas yield full-cycle
		# values (payment_days == total_working_days, ratio 1).
		frequency = frappe.get_cached_value("Salary Structure", self.salary_structure, "payroll_frequency")
		dates = self._get_full_cycle_dates(frequency)
		period_days = date_diff(dates.end_date, dates.start_date) + 1
		data.start_date = dates.start_date
		data.end_date = dates.end_date
		data.posting_date = dates.end_date
		data.payment_days = period_days
		data.total_working_days = period_days
		data.leave_without_pay = 0
		data.absent_days = 0
		data.unmarked_days = 0
		return data

	def _get_full_cycle_dates(self, frequency: str) -> frappe._dict:
		from hrms.payroll.doctype.payroll_entry.payroll_entry import get_start_end_dates

		if frequency not in ("Monthly", "Bimonthly", ""):
			return get_start_end_dates(frequency, self.from_date)

		# get_start_end_dates needs a fiscal year covering from_date for month-based
		# frequencies, which long-running assignments may predate. Use calendar months.
		from_date = getdate(self.from_date)
		start_date, end_date = get_first_day(from_date), get_last_day(from_date)
		if frequency == "Bimonthly":
			if from_date.day <= 15:
				end_date = start_date.replace(day=15)
			else:
				start_date = start_date.replace(day=16)

		return frappe._dict(start_date=start_date, end_date=end_date)

	def _evaluate_component_table(self, rows, data: frappe._dict) -> list:
		"""Evaluate one component table against the shared ``data`` (mutating it
		with each component's full-cycle amount). Returns fresh ``frappe._dict``
		rows (cache-safe copies). Raises a clear error on a bad formula/condition.
		Rows whose condition is falsey in this full-cycle context are still returned
		with a zero default_amount: the condition may depend on period fields
		(e.g. leave_without_pay > 0) that only the salary slip knows, so the slip
		re-evaluates it."""
		evaluated_components = []
		for struct_row in rows:
			condition = sanitize_expression(struct_row.condition)
			formula = sanitize_expression(struct_row.formula)
			amount = flt(struct_row.amount)
			condition_met = True

			try:
				if condition and not _safe_eval(condition, COMPONENT_EVAL_GLOBALS.copy(), data):
					condition_met = False
					default_amount = 0
				elif struct_row.amount_based_on_formula and formula:
					default_amount = flt(
						_safe_eval(formula, COMPONENT_EVAL_GLOBALS.copy(), data),
						struct_row.precision("amount"),
					)
				else:
					default_amount = amount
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

			if should_round_component(struct_row):
				default_amount = rounded(default_amount)

			if condition_met:
				data[struct_row.abbr] = default_amount

			evaluated_component_row = frappe._dict(
				default_amount=default_amount,
				amount=amount,
				condition_met=condition_met,
				condition=condition,
				formula=formula,
				precision=struct_row.precision("amount"),
			)
			for field in SALARY_COMPONENT_FLAGS:
				evaluated_component_row[field] = struct_row.get(field)
			evaluated_components.append(evaluated_component_row)

		return evaluated_components

	@frappe.whitelist()
	def are_opening_entries_required(self) -> bool:
		if not get_tax_component(self.salary_structure):
			return False

		payroll_period = get_payroll_period(self.from_date, self.from_date, self.company)
		if payroll_period and getdate(self.from_date) <= getdate(payroll_period.start_date):
			return False

		return not frappe.db.exists(
			"Salary Structure Assignment",
			{
				"employee": self.employee,
				"company": self.company,
				"docstatus": 1,
				"from_date": ("<", self.from_date),
				"name": ("!=", self.name or ""),
			},
		)


def should_round_component(row) -> bool:
	# the salary slip does not round statistical and accrual components either
	if row.statistical_component or row.accrual_component:
		return False

	return bool(
		frappe.get_cached_value("Salary Component", row.salary_component, "round_to_the_nearest_integer")
	)


def get_assigned_salary_structure(employee, on_date):
	if not employee or not on_date:
		return None

	salary_structure_assignment = frappe.qb.DocType("Salary Structure Assignment")

	query = (
		frappe.qb.from_(salary_structure_assignment)
		.select(salary_structure_assignment.salary_structure)
		.where(salary_structure_assignment.employee == employee)
		.where(salary_structure_assignment.docstatus == 1)
		.where(on_date >= salary_structure_assignment.from_date)
		.orderby(salary_structure_assignment.from_date, order=frappe.qb.desc)
		.limit(1)
	)

	result = query.run()
	return result[0][0] if result else None


def get_promotion_assignments(
	promotion: str, exclude: str | None = None, for_update: bool = False
) -> list[frappe._dict]:
	filters = {"employee_promotion": promotion, "docstatus": ("<", 2)}
	if exclude:
		filters["name"] = ("!=", exclude)

	return frappe.db.get_values(
		"Salary Structure Assignment",
		filters,
		["name", "docstatus"],
		as_dict=True,
		for_update=for_update,
	)


@frappe.whitelist()
def get_employee_currency(employee: str) -> str:
	frappe.has_permission("Employee", "read", employee, throw=True)
	employee_currency = frappe.db.get_value(
		"Salary Structure Assignment",
		{"employee": employee, "docstatus": 1, "from_date": ("<=", nowdate())},
		"currency",
		order_by="from_date desc",
	) or frappe.db.get_value(
		"Salary Structure Assignment",
		{"employee": employee, "docstatus": 1},
		"currency",
		order_by="from_date asc",
	)
	if not employee_currency:
		frappe.throw(
			_("There is no Salary Structure assigned to {0}. First assign a Salary Structure.").format(
				employee
			)
		)
	return employee_currency


def get_tax_component(salary_structure: str) -> str | None:
	salary_structure = frappe.get_cached_doc("Salary Structure", salary_structure)
	for d in salary_structure.deductions:
		if cint(d.variable_based_on_taxable_salary) and not d.formula and not flt(d.amount):
			return d.salary_component
	return None


@frappe.whitelist()
def get_compensation(assignment: str | dict) -> dict:
	frappe.has_permission("Salary Structure Assignment", "write", throw=True)

	assignment = frappe.parse_json(assignment)
	assignment["doctype"] = "Salary Structure Assignment"

	if assignment.get("salary_structure"):
		frappe.has_permission("Salary Structure", doc=assignment["salary_structure"], throw=True)

	assignment = frappe.get_doc(assignment)
	assignment.check_permission("write")

	ctc_adjusted = assignment.set_base_from_ctc()
	assignment.calculate_ctc_and_gross()

	return {
		"base": assignment.base,
		"ctc": assignment.ctc,
		"annual_gross_earning": assignment.annual_gross_earning,
		"ctc_adjusted": ctc_adjusted,
	}
