# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

import datetime
import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.mapper import get_mapped_doc
from frappe.utils import cint, cstr, flt, get_link_to_form

import erpnext

from hrms.payroll.utils import COMPONENT_PARENTFIELDS, sanitize_expression


class SalaryStructure(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from hrms.payroll.doctype.employee_benefit_detail.employee_benefit_detail import EmployeeBenefitDetail
		from hrms.payroll.doctype.salary_detail.salary_detail import SalaryDetail

		amended_from: DF.Link | None
		company: DF.Link
		currency: DF.Link
		deductions: DF.Table[SalaryDetail]
		earnings: DF.Table[SalaryDetail]
		employee_benefits: DF.Table[EmployeeBenefitDetail]
		employer_contributions: DF.Table[SalaryDetail]
		hour_rate: DF.Currency
		is_active: DF.Literal["", "Yes", "No"]
		is_default: DF.Literal["Yes", "No"]
		leave_encashment_amount_per_day: DF.Currency
		letter_head: DF.Link | None
		max_benefits: DF.Currency
		mode_of_payment: DF.Link | None
		net_pay: DF.Currency
		payment_account: DF.Link | None
		payroll_frequency: DF.Literal["", "Monthly", "Fortnightly", "Bimonthly", "Weekly", "Daily"]
		salary_component: DF.Link | None
		salary_slip_based_on_timesheet: DF.Check
		total_deduction: DF.Currency
		total_earning: DF.Currency
	# end: auto-generated types

	def before_validate(self):
		self.sanitize_condition_and_formula_fields()

	def before_update_after_submit(self):
		self.sanitize_condition_and_formula_fields()

	def validate(self):
		self.set_missing_values()
		self.calculate_totals()
		self.validate_amount()
		self.validate_repeated_components()
		self.validate_component_based_on_tax_slab()
		self.validate_payment_days_based_dependent_component()
		self.validate_timesheet_component()
		self.validate_formula_setup()
		validate_max_benefit_for_flexible_benefit(self.employee_benefits, self.max_benefits)

	def on_update(self):
		self.reset_condition_and_formula_fields()

	def on_update_after_submit(self):
		self.reset_condition_and_formula_fields()

	def validate_formula_setup(self):
		for table in COMPONENT_PARENTFIELDS:
			for row in self.get(table):
				if not row.amount_based_on_formula and row.formula:
					frappe.msgprint(
						_(
							"{0} Row #{1}: Formula is set but {2} is disabled for the Salary Component {3}."
						).format(
							table.capitalize(),
							row.idx,
							frappe.bold(_("Amount Based on Formula")),
							frappe.bold(row.salary_component),
						),
						title=_("Warning"),
						indicator="orange",
					)

	def set_missing_values(self):
		overwritten_fields = [
			"depends_on_payment_days",
			"variable_based_on_taxable_salary",
			"is_tax_applicable",
			"is_flexible_benefit",
		]
		overwritten_fields_if_missing = ["amount_based_on_formula", "formula", "amount"]
		for table in COMPONENT_PARENTFIELDS:
			for d in self.get(table):
				component_default_value = frappe.db.get_value(
					"Salary Component",
					cstr(d.salary_component),
					overwritten_fields + overwritten_fields_if_missing,
					as_dict=1,
				)
				if component_default_value:
					for fieldname in overwritten_fields:
						value = component_default_value.get(fieldname)
						if d.get(fieldname) != value:
							d.set(fieldname, value)

					if not (d.get("amount") or d.get("formula")):
						for fieldname in overwritten_fields_if_missing:
							d.set(fieldname, component_default_value.get(fieldname))

	def validate_repeated_components(self):
		# the salary slip keeps one row per component, so a repeated component is only
		# safe when every row has a condition and at most one of them can apply
		for table in COMPONENT_PARENTFIELDS:
			rows_by_component = {}
			for row in self.get(table):
				rows_by_component.setdefault(row.salary_component, []).append(row)

			for component, rows in rows_by_component.items():
				if len(rows) > 1 and any(not row.condition for row in rows):
					frappe.throw(
						_(
							"{0} Rows {1}: Salary Component {2} is added more than once. Set a condition on each row, or combine them into one row."
						).format(
							_(self.meta.get_label(table)),
							", ".join(str(row.idx) for row in rows),
							frappe.bold(component),
						),
						title=_("Repeated Salary Component"),
					)

	def validate_component_based_on_tax_slab(self):
		for row in self.deductions:
			if row.variable_based_on_taxable_salary and (row.amount or row.formula):
				frappe.throw(
					_(
						"Row #{0}: Cannot set amount or formula for Salary Component {1} with Variable Based On Taxable Salary"
					).format(row.idx, row.salary_component)
				)

	def calculate_totals(self):
		totals = {}
		for table in ("earnings", "deductions"):
			totals[table] = sum(
				flt(d.amount)
				for d in self.get(table)
				if not (d.statistical_component or d.do_not_include_in_total)
			)

		self.total_earning = flt(totals["earnings"], self.precision("total_earning"))
		self.total_deduction = flt(totals["deductions"], self.precision("total_deduction"))
		self.net_pay = (
			0
			if self.salary_slip_based_on_timesheet
			else flt(self.total_earning - self.total_deduction, self.precision("net_pay"))
		)

	def validate_amount(self):
		if flt(self.net_pay) < 0 and self.salary_slip_based_on_timesheet:
			frappe.throw(_("Net pay cannot be negative"))

	def validate_payment_days_based_dependent_component(self):
		abbreviations = self.get_component_abbreviations()
		for component_type in COMPONENT_PARENTFIELDS:
			for row in self.get(component_type):
				if (
					row.formula
					and row.depends_on_payment_days
					# check if the formula contains any of the payment days components
					and any(re.search(r"\b" + abbr + r"\b", row.formula) for abbr in abbreviations)
				):
					message = _("Row #{0}: The {1} Component has the options {2} and {3} enabled.").format(
						row.idx,
						frappe.bold(row.salary_component),
						frappe.bold(_("Amount based on formula")),
						frappe.bold(_("Depends On Payment Days")),
					)
					message += "<br><br>" + _(
						"Disable {0} for the {1} component, to prevent the amount from being deducted twice, as its formula already uses a payment-days-based component."
					).format(frappe.bold(_("Depends On Payment Days")), frappe.bold(row.salary_component))
					frappe.throw(message, title=_("Payment Days Dependency"))

	def get_component_abbreviations(self):
		abbr = []
		for table in COMPONENT_PARENTFIELDS:
			abbr += [d.abbr for d in self.get(table) if d.depends_on_payment_days]

		return abbr

	def validate_timesheet_component(self):
		if not self.salary_slip_based_on_timesheet:
			return

		for component in self.earnings:
			if component.salary_component == self.salary_component:
				frappe.msgprint(
					_(
						"Row #{0}: Timesheet amount will overwrite the Earning component amount for the Salary Component {1}"
					).format(component.idx, frappe.bold(self.salary_component)),
					title=_("Warning"),
					indicator="orange",
				)
				break

	def sanitize_condition_and_formula_fields(self):
		for table in COMPONENT_PARENTFIELDS:
			for row in self.get(table):
				row.condition = row.condition.strip() if row.condition else ""
				row.formula = row.formula.strip() if row.formula else ""
				row._condition, row.condition = row.condition, sanitize_expression(row.condition)
				row._formula, row.formula = row.formula, sanitize_expression(row.formula)

	def reset_condition_and_formula_fields(self):
		# set old values (allowing multiline strings for better readability in the doctype form)
		for table in COMPONENT_PARENTFIELDS:
			for row in self.get(table):
				row.condition = row._condition
				row.formula = row._formula

		self.db_update_all()

	def get_employees(self, **kwargs):
		filters = {field: value for field, value in kwargs.items() if value}
		return frappe.get_list("Employee", filters={"status": "Active", **filters}, pluck="name")

	@frappe.whitelist(methods=["POST"])
	def assign_salary_structure(
		self,
		branch: str | None = None,
		grade: str | None = None,
		department: str | None = None,
		designation: str | None = None,
		employee: str | None = None,
		payroll_payable_account: str | None = None,
		from_date: str | None = None,
		base: float | None = None,
		variable: float | None = None,
		income_tax_slab: str | None = None,
	) -> None:
		employees = self.get_employees(
			company=self.company,
			grade=grade,
			department=department,
			designation=designation,
			name=employee,
			branch=branch,
		)

		if employees:
			if len(employees) > 20:
				frappe.enqueue(
					assign_salary_structure_for_employees,
					timeout=3000,
					employees=employees,
					salary_structure=self,
					payroll_payable_account=payroll_payable_account,
					from_date=from_date,
					base=base,
					variable=variable,
					income_tax_slab=income_tax_slab,
				)
			else:
				assign_salary_structure_for_employees(
					employees,
					self,
					payroll_payable_account=payroll_payable_account,
					from_date=from_date,
					base=base,
					variable=variable,
					income_tax_slab=income_tax_slab,
				)
		else:
			frappe.msgprint(_("No Employee Found"))


def assign_salary_structure_for_employees(
	employees,
	salary_structure,
	payroll_payable_account=None,
	from_date=None,
	base=None,
	variable=None,
	income_tax_slab=None,
):
	assignments = []
	existing_assignments_for = get_existing_assignments(employees, salary_structure, from_date)
	count = 0
	savepoint = "before_assignment_submission"

	for employee in employees:
		try:
			frappe.db.savepoint(savepoint)
			if employee in existing_assignments_for:
				continue

			count += 1

			assignment = create_salary_structure_assignment(
				employee,
				salary_structure.name,
				salary_structure.company,
				salary_structure.currency,
				from_date,
				payroll_payable_account,
				base,
				variable,
				income_tax_slab,
			)
			assignments.append(assignment)
			frappe.publish_progress(
				count * 100 / len(set(employees) - set(existing_assignments_for)),
				title=_("Assigning Structures..."),
			)
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			frappe.log_error(
				f"Salary Structure Assignment failed for employee {employee}",
				reference_doctype="Salary Structure Assignment",
			)

	if assignments:
		frappe.msgprint(_("Structures have been assigned successfully"))


def create_salary_structure_assignment(
	employee,
	salary_structure,
	company,
	currency,
	from_date,
	payroll_payable_account=None,
	base=None,
	variable=None,
	income_tax_slab=None,
):
	assignment = frappe.new_doc("Salary Structure Assignment")

	if not payroll_payable_account:
		payroll_payable_account = frappe.db.get_value("Company", company, "default_payroll_payable_account")
		if not payroll_payable_account:
			frappe.throw(_('Please set "Default Payroll Payable Account" in Company Defaults'))

	payroll_payable_account_currency = frappe.db.get_value(
		"Account", payroll_payable_account, "account_currency"
	)
	company_curency = erpnext.get_company_currency(company)
	if payroll_payable_account_currency != currency and payroll_payable_account_currency != company_curency:
		frappe.throw(
			_("Invalid Payroll Payable Account. The account currency must be {0} or {1}").format(
				currency, company_curency
			)
		)

	assignment.employee = employee
	assignment.salary_structure = salary_structure
	assignment.company = company
	assignment.currency = currency
	assignment.payroll_payable_account = payroll_payable_account
	assignment.from_date = from_date
	assignment.base = base
	assignment.variable = variable
	assignment.income_tax_slab = income_tax_slab
	assignment.save()
	assignment.submit()

	return assignment.name


def get_existing_assignments(employees, salary_structure, from_date):
	ssa = frappe.qb.DocType("Salary Structure Assignment")
	salary_structures_assignments = (
		frappe.qb.from_(ssa)
		.select(ssa.employee)
		.distinct()
		.where(
			(ssa.salary_structure == salary_structure.name)
			& (ssa.employee.isin(employees))
			& (ssa.from_date == from_date)
			& (ssa.company == salary_structure.company)
			& (ssa.docstatus == 1)
		)
	).run(pluck="employee")
	if salary_structures_assignments:
		frappe.msgprint(
			_(
				"Skipping Salary Structure Assignment for the following employees, as Salary Structure Assignment records already exists against them. {0}"
			).format("\n".join(salary_structures_assignments))
		)
	return salary_structures_assignments


@frappe.whitelist()
def make_salary_slip(
	source_name: str,
	target_doc: str | Document | None = None,
	employee: str | None = None,
	posting_date: str | datetime.date | None = None,
	as_print: bool = False,
	print_format: str | None = None,
	for_preview: int = 0,
	lwp_days_corrected: float | None = None,
) -> str | Document:
	if employee:
		frappe.has_permission("Employee", "read", employee, throw=True)

	return _make_salary_slip(
		source_name,
		target_doc=target_doc,
		employee=employee,
		posting_date=posting_date,
		as_print=as_print,
		print_format=print_format,
		for_preview=for_preview,
		lwp_days_corrected=lwp_days_corrected,
	)


def _make_salary_slip(
	source_name: str,
	target_doc: str | Document | None = None,
	employee: str | None = None,
	posting_date: str | datetime.date | None = None,
	as_print: bool = False,
	print_format: str | None = None,
	for_preview: int = 0,
	lwp_days_corrected: float | None = None,
	ignore_permissions: bool = False,
) -> str | Document:
	def postprocess(source, target):
		if employee:
			target.employee = employee
			if posting_date:
				target.posting_date = posting_date

		target.run_method(
			"process_salary_structure", for_preview=for_preview, lwp_days_corrected=lwp_days_corrected
		)

	doc = get_mapped_doc(
		"Salary Structure",
		source_name,
		{
			"Salary Structure": {
				"doctype": "Salary Slip",
				"field_map": {
					"total_earning": "gross_pay",
					"name": "salary_structure",
					"currency": "currency",
				},
			}
		},
		target_doc,
		postprocess,
		ignore_permissions=ignore_permissions,
		ignore_child_tables=True,
		cached=True,
	)

	if cint(as_print):
		doc.name = f"Preview for {employee}"
		return frappe.get_print(doc.doctype, doc.name, doc=doc, print_format=print_format)
	else:
		return doc


@frappe.whitelist()
def get_employees(salary_structure: str) -> list[str]:
	employees = frappe.get_list(
		"Salary Structure Assignment",
		filters={"salary_structure": salary_structure, "docstatus": 1},
		pluck="employee",
	)

	if not employees:
		frappe.throw(
			_(
				"There's no Employee with Salary Structure: {0}. Assign {1} to an Employee to preview Salary Slip"
			).format(salary_structure, salary_structure)
		)

	return list(set(employees))


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_salary_component(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict
) -> list:
	frappe.has_permission("Salary Component", "read", throw=True)
	if filters.get("company"):
		frappe.has_permission("Company", "select", doc=filters.get("company"), throw=True)

	sc = frappe.qb.DocType("Salary Component")
	sca = frappe.qb.DocType("Salary Component Account")
	company = filters.get("company")

	query = (
		frappe.qb.from_(sc)
		.left_join(sca)
		.on(sca.parent == sc.name)
		.select(sc.name, sca.account, sca.company)
		.where(
			(sc.type == filters.get("component_type"))
			& (sc.disabled == 0)
			& (sc[searchfield].like(f"%{txt}%") | sc.name.like(f"%{txt}%"))
		)
		.limit(page_len)
		.offset(start)
	)
	if company:
		query = query.where((sca.company == company) | sca.company.isnull())

	return [(d.name, d.account, d.company) for d in query.run(as_dict=True)]


def validate_max_benefit_for_flexible_benefit(employee_benefits, max_benefits=None):
	if not employee_benefits:
		return

	benefit_total = 0
	benefit_components = []

	for benefit in employee_benefits:
		if benefit.salary_component in benefit_components:
			frappe.throw(
				_("Salary Component {0} cannot be selected more than once in Employee Benefits").format(
					benefit.salary_component
				)
			)

		benefit_total += benefit.amount
		max_of_component = frappe.db.get_value(
			"Salary Component", benefit.salary_component, "max_benefit_amount"
		)
		if max_of_component and max_of_component > 0 and benefit.amount > max_of_component:
			frappe.throw(
				_(
					"Benefit amount {0} for Salary Component {1} should not be greater than maximum benefit amount {2} set in {3}"
				).format(
					benefit.amount,
					benefit.salary_component,
					max_of_component,
					get_link_to_form("Salary Component", benefit.salary_component),
				)
			)
		benefit_components.append(benefit.salary_component)

	if max_benefits and benefit_total > max_benefits:
		frappe.throw(
			_("Total of all employee benefits cannot be greater that Max Benefits Amount {0}").format(
				max_benefits
			),
			title=_("Invalid Benefit Amounts"),
		)
