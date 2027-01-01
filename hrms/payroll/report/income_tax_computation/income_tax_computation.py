# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _, scrub
from frappe.query_builder import Case
from frappe.query_builder.functions import Sum
from frappe.utils import add_days, flt, formatdate, get_link_to_form, getdate, rounded

from hrms.payroll.doctype.income_tax_slab.income_tax_slab import calculate_tax_by_tax_slab
from hrms.payroll.doctype.payroll_entry.payroll_entry import get_start_end_dates


def execute(filters=None):
	return IncomeTaxComputationReport(filters).run()


class IncomeTaxComputationReport:
	def __init__(self, filters=None):
		self.filters = frappe._dict(filters or {})
		self.columns = []
		self.data = []
		self.employees = frappe._dict()
		self.skipped_employees = {}
		self.payroll_period_start_date = None
		self.payroll_period_end_date = None
		if self.filters.payroll_period:
			self.payroll_period_start_date, self.payroll_period_end_date = frappe.db.get_value(
				"Payroll Period", self.filters.payroll_period, ["start_date", "end_date"]
			)

	def run(self):
		self.get_fixed_columns()
		self.get_data()
		return self.columns, self.data

	def get_data(self):
		self.get_employee_details()
		if not self.employees:
			self.notify_skipped_employees()
			return

		self.get_future_salary_slips()
		self.get_gross_earnings()
		self.get_income_from_other_sources()
		self.get_tax_exempted_earnings_and_deductions()
		self.get_employee_tax_exemptions()
		self.get_hra()
		self.get_standard_tax_exemption()
		self.get_total_taxable_amount()
		self.get_applicable_tax()
		self.exclude_skipped_employees()
		if not self.employees:
			self.notify_skipped_employees()
			return

		self.get_total_deducted_tax()
		self.get_payable_tax()

		self.data = list(self.employees.values())
		self.notify_skipped_employees()

	def get_employee_details(self):
		filters = self.get_employee_filters()
		fields = [
			"name as employee",
			"employee_name",
			"company",
			"department",
			"designation",
			"date_of_joining",
			"relieving_date",
		]

		employees = frappe.get_all("Employee", filters=filters, fields=fields)
		ss_assignments = self.get_ss_assignments([d.employee for d in employees])

		for d in employees:
			if d.employee in list(ss_assignments.keys()):
				# skip employees whose employment does not overlap the payroll period,
				# i.e. those who joined after the period ended or were relieved before it started
				if getdate(d.date_of_joining) > getdate(self.payroll_period_end_date):
					continue
				if d.relieving_date and getdate(d.relieving_date) < getdate(self.payroll_period_start_date):
					continue

				d.update(ss_assignments[d.employee])

				if getdate(d.slab_effective_from) > getdate(self.payroll_period_start_date):
					self.skipped_employees[d.employee] = _(
						"Assigned Income Tax Slab {0} is effective from {1}, after the payroll period start date {2}"
					).format(
						d.income_tax_slab,
						formatdate(d.slab_effective_from),
						formatdate(self.payroll_period_start_date),
					)
					continue

				d.pop("slab_effective_from", None)
				d.total_exemption = 0.0
				d.non_taxable_earnings = 0.0
				self.employees.setdefault(d.employee, d)

		if not self.employees and not self.skipped_employees:
			frappe.throw(_("No employees found with selected filters and active salary structure"))

	def get_employee_filters(self):
		filters = {"company": self.filters.company}
		if self.filters.employee:
			return {"name": self.filters.employee}

		if self.filters.department:
			filters["department"] = self.filters.department
		if self.filters.employee_status:
			filters["status"] = self.filters.employee_status

		return filters

	def get_ss_assignments(self, employees):
		ss_assignments = frappe.get_all(
			"Salary Structure Assignment",
			filters={
				"employee": ["in", employees],
				"docstatus": 1,
				"from_date": ["<=", self.payroll_period_end_date],
			},
			fields=[
				"employee",
				"company",
				"currency",
				"from_date",
				"income_tax_slab",
				"salary_structure",
				"taxable_earnings_till_date",
				"tax_deducted_till_date",
			],
			order_by="from_date desc",
		)

		assignments_by_employee = frappe._dict()
		for d in ss_assignments:
			assignments_by_employee.setdefault(d.employee, []).append(d)

		employee_ss_assignments = frappe._dict()
		for employee, assignments in assignments_by_employee.items():
			for d in assignments:
				if not (d.salary_structure and d.income_tax_slab):
					continue

				tax_slab = frappe.get_cached_value(
					"Income Tax Slab",
					d.income_tax_slab,
					["allow_tax_exemption", "disabled", "effective_from"],
					as_dict=1,
				)
				if not tax_slab or tax_slab.disabled:
					continue

				employee_ss_assignments[employee] = {
					"salary_structure": d.salary_structure,
					"currency": d.currency,
					"income_tax_slab": d.income_tax_slab,
					"slab_effective_from": tax_slab.effective_from,
					"allow_tax_exemption": tax_slab.allow_tax_exemption,
					"total_exemption": 0.0,
					"first_assignment_date": assignments[-1].from_date,
					"taxable_earnings_till_date": self.get_opening_for(
						"taxable_earnings_till_date", d, assignments
					),
					"tax_deducted_till_date": self.get_opening_for("tax_deducted_till_date", d, assignments),
				}
				break

		return employee_ss_assignments

	def get_opening_for(self, fieldname, assignment, assignments):
		# opening entries are valid only when the SSA was created within the payroll period
		if getdate(assignment.from_date) < getdate(self.payroll_period_start_date):
			return 0.0

		if flt(assignment.get(fieldname)):
			return flt(assignment.get(fieldname))

		for d in reversed(assignments):
			if d.company == assignment.company and getdate(d.from_date) >= getdate(
				self.payroll_period_start_date
			):
				return flt(d.get(fieldname))

		return 0.0

	def get_future_salary_slips(self):
		self.future_salary_slips = frappe._dict()
		for employee in list(self.employees.keys()):
			last_ss = self.get_last_salary_slip(employee)
			if last_ss and last_ss.end_date == self.payroll_period_end_date:
				continue

			relieving_date = self.employees[employee].get("relieving_date", "")
			if last_ss:
				ss_start_date = add_days(last_ss.end_date, 1)
			else:
				ss_start_date = self.get_first_salary_slip_start_date(employee)
				salary_structure = self.employees[employee].get("salary_structure")
				last_ss = frappe._dict(
					{
						"payroll_frequency": frappe.get_cached_value(
							"Salary Structure", salary_structure, "payroll_frequency"
						)
						or "Monthly",
						"salary_structure": salary_structure,
					}
				)

			while getdate(ss_start_date) < getdate(self.payroll_period_end_date) and (
				not relieving_date or getdate(ss_start_date) < relieving_date
			):
				ss_end_date = get_start_end_dates(last_ss.payroll_frequency, ss_start_date).end_date

				ss = frappe.new_doc("Salary Slip")
				ss.employee = employee
				ss.start_date = ss_start_date
				ss.end_date = ss_end_date
				ss.salary_structure = last_ss.salary_structure
				ss.payroll_frequency = last_ss.payroll_frequency
				ss.company = self.filters.company
				try:
					ss.process_salary_structure(for_preview=1)
					self.future_salary_slips.setdefault(employee, []).append(ss.as_dict())
				except Exception:
					break

				ss_start_date = add_days(ss_end_date, 1)

	def get_first_salary_slip_start_date(self, employee):
		emp_details = self.employees[employee]
		return max(
			getdate(self.payroll_period_start_date),
			getdate(emp_details.date_of_joining),
			getdate(emp_details.first_assignment_date),
		)

	def get_last_salary_slip(self, employee):
		last_salary_slip = frappe.db.get_value(
			"Salary Slip",
			{
				"employee": employee,
				"docstatus": 1,
				"start_date": ["between", [self.payroll_period_start_date, self.payroll_period_end_date]],
			},
			["name", "start_date", "end_date", "salary_structure", "payroll_frequency"],
			order_by="start_date desc",
			as_dict=1,
		)

		return last_salary_slip

	def get_gross_earnings(self):
		# Get total earnings from existing salary slip
		ss = frappe.qb.DocType("Salary Slip")
		existing_ss = frappe._dict(
			(
				frappe.qb.from_(ss)
				.select(ss.employee, Sum(ss.gross_pay).as_("amount"))
				.where(ss.docstatus == 1)
				.where(ss.employee.isin(list(self.employees.keys())))
				.where(ss.start_date >= self.payroll_period_start_date)
				.where(ss.end_date <= self.payroll_period_end_date)
				.groupby(ss.employee)
			).run()
		)

		for employee, employee_details in self.employees.items():
			opening_taxable_earnings = employee_details["taxable_earnings_till_date"]
			future_ss_earnings = self.get_future_earnings(employee)
			gross_earnings = (
				flt(opening_taxable_earnings) + flt(existing_ss.get(employee)) + future_ss_earnings
			)

			self.employees[employee].setdefault("gross_earnings", gross_earnings)

	def get_future_earnings(self, employee):
		future_earnings = 0.0
		for ss in self.future_salary_slips.get(employee, []):
			future_earnings += flt(ss.gross_pay)

		return future_earnings

	def get_tax_exempted_earnings_and_deductions(self):
		tax_exempted_components = self.get_tax_exempted_components()

		if not tax_exempted_components:
			return

		# Get component totals from existing salary slips
		ss = frappe.qb.DocType("Salary Slip")
		ss_comps = frappe.qb.DocType("Salary Detail")

		records = (
			frappe.qb.from_(ss)
			.inner_join(ss_comps)
			.on(ss.name == ss_comps.parent)
			.select(ss.name, ss.employee, ss_comps.salary_component, Sum(ss_comps.amount).as_("amount"))
			.where(ss.docstatus == 1)
			.where(ss.employee.isin(list(self.employees.keys())))
			.where(ss_comps.do_not_include_in_total == 0)
			.where(ss_comps.salary_component.isin(tax_exempted_components))
			.where(ss.start_date >= self.payroll_period_start_date)
			.where(ss.end_date <= self.payroll_period_end_date)
			.groupby(ss.employee, ss_comps.salary_component)
		).run(as_dict=True)

		existing_ss_exemptions = frappe._dict()
		for d in records:
			existing_ss_exemptions.setdefault(d.employee, {}).setdefault(scrub(d.salary_component), d.amount)

		non_taxable_earnings = {scrub(d) for d in self.nontaxable_earning_components}

		for employee in list(self.employees.keys()):
			if not self.employees[employee]["allow_tax_exemption"]:
				continue

			exemptions = existing_ss_exemptions.get(employee, {})
			self.add_exemptions_from_future_salary_slips(employee, exemptions)
			self.employees[employee].update(exemptions)

			self.employees[employee]["total_exemption"] += sum(list(exemptions.values()))
			self.employees[employee]["non_taxable_earnings"] = sum(
				amount for component, amount in exemptions.items() if component in non_taxable_earnings
			)

	def add_exemptions_from_future_salary_slips(self, employee, exemptions):
		for ss in self.future_salary_slips.get(employee, []):
			for e in ss.earnings:
				if not e.is_tax_applicable:
					exemptions.setdefault(scrub(e.salary_component), 0)
					exemptions[scrub(e.salary_component)] += flt(e.amount)

			for d in ss.deductions:
				if d.exempted_from_income_tax:
					exemptions.setdefault(scrub(d.salary_component), 0)
					exemptions[scrub(d.salary_component)] += flt(d.amount)

		return exemptions

	def get_tax_exempted_components(self):
		# nontaxable earning components
		self.nontaxable_earning_components = nontaxable_earning_components = [
			d.name
			for d in frappe.get_all(
				"Salary Component", {"type": "Earning", "is_tax_applicable": 0, "disabled": 0}
			)
		]

		# tax exempted deduction components
		tax_exempted_deduction_components = [
			d.name
			for d in frappe.get_all(
				"Salary Component", {"type": "Deduction", "exempted_from_income_tax": 1, "disabled": 0}
			)
		]

		tax_exempted_components = nontaxable_earning_components + tax_exempted_deduction_components

		# Add columns
		for d in tax_exempted_components:
			self.add_column(d)

		return tax_exempted_components

	def get_employee_tax_exemptions(self):
		# add columns
		exemption_categories = frappe.get_all("Employee Tax Exemption Category", {"is_active": 1})
		for d in exemption_categories:
			self.add_column(d.name)

		self.employees_with_proofs = []
		self.get_tax_exemptions("Employee Tax Exemption Proof Submission")
		if self.filters.consider_tax_exemption_declaration:
			self.get_tax_exemptions("Employee Tax Exemption Declaration")

	def get_tax_exemptions(self, source):
		# Get category-wise exmeptions based on submitted proofs or declarations
		if source == "Employee Tax Exemption Proof Submission":
			child_doctype = "Employee Tax Exemption Proof Submission Detail"
		else:
			child_doctype = "Employee Tax Exemption Declaration Category"

		max_exemptions = self.get_max_exemptions_based_on_category()

		par = frappe.qb.DocType(source)
		child = frappe.qb.DocType(child_doctype)

		eligible_amount = (
			Case()
			.when((child.max_amount > 0) & (child.amount > child.max_amount), child.max_amount)
			.else_(child.amount)
		)

		records = (
			frappe.qb.from_(par)
			.inner_join(child)
			.on(par.name == child.parent)
			.select(par.employee, child.exemption_category, Sum(eligible_amount).as_("amount"))
			.where(par.docstatus == 1)
			.where(par.employee.isin(list(self.employees.keys())))
			.where(par.payroll_period == self.filters.payroll_period)
			.groupby(par.employee, child.exemption_category)
		).run(as_dict=True)

		for d in records:
			if not self.employees[d.employee]["allow_tax_exemption"]:
				continue

			if source == "Employee Tax Exemption Declaration" and d.employee in self.employees_with_proofs:
				continue

			amount = flt(d.amount)
			max_eligible_amount = flt(max_exemptions.get(d.exemption_category))
			if max_eligible_amount and amount > max_eligible_amount:
				amount = max_eligible_amount

			self.employees[d.employee].setdefault(scrub(d.exemption_category), amount)
			self.employees[d.employee]["total_exemption"] += amount

			if (
				source == "Employee Tax Exemption Proof Submission"
				and d.employee not in self.employees_with_proofs
			):
				self.employees_with_proofs.append(d.employee)

	def get_max_exemptions_based_on_category(self):
		return dict(
			frappe.get_all(
				"Employee Tax Exemption Category",
				filters={"is_active": 1},
				fields=["name", "max_amount"],
				as_list=1,
			)
		)

	def get_hra(self):
		if not frappe.get_meta("Employee Tax Exemption Declaration").has_field("monthly_house_rent"):
			return

		self.add_column("HRA")

		self.employees_with_proofs = []
		self.get_eligible_hra("Employee Tax Exemption Proof Submission")
		if self.filters.consider_tax_exemption_declaration:
			self.get_eligible_hra("Employee Tax Exemption Declaration")

	def get_eligible_hra(self, source):
		if source == "Employee Tax Exemption Proof Submission":
			hra_amount_field = "total_eligible_hra_exemption"
		else:
			hra_amount_field = "annual_hra_exemption"

		records = frappe.get_all(
			source,
			filters={
				"docstatus": 1,
				"employee": ["in", list(self.employees.keys())],
				"payroll_period": self.filters.payroll_period,
			},
			fields=["employee", hra_amount_field],
			as_list=1,
		)

		for d in records:
			if not self.employees[d[0]]["allow_tax_exemption"]:
				continue

			if d[0] not in self.employees_with_proofs:
				self.employees[d[0]].setdefault("hra", d[1])

				self.employees[d[0]]["total_exemption"] += d[1]
				self.employees_with_proofs.append(d[0])

	def get_standard_tax_exemption(self):
		self.add_column("Standard Tax Exemption")

		for emp_details in self.employees.values():
			standard_exemption = flt(
				frappe.get_cached_value(
					"Income Tax Slab", emp_details.income_tax_slab, "standard_tax_exemption_amount"
				)
			)
			emp_details["standard_tax_exemption"] = standard_exemption
			emp_details["total_exemption"] += standard_exemption

		self.add_column("Total Exemption")

	def get_income_from_other_sources(self):
		self.add_column("Other Income")

		for employee in list(self.employees.keys()):
			other_income = (
				frappe.get_all(
					"Employee Other Income",
					filters={
						"employee": employee,
						"payroll_period": self.filters.payroll_period,
						"company": self.filters.company,
						"docstatus": 1,
					},
					fields=[{"SUM": "amount", "as": "total_amount"}],
				)[0].total_amount
				or 0.0
			)

			self.employees[employee].setdefault("other_income", other_income)

	def get_total_taxable_amount(self):
		self.add_column("Total Taxable Amount")

		for employee, emp_details in self.employees.items():
			total_taxable_amount = 0.0
			annual_taxable_amount = tax_exemption_declaration = standard_tax_exemption_amount = (
				deductions_before_tax_calculation
			) = 0.0

			last_ss = self.get_last_salary_slip(employee)
			future_salary_slips = self.future_salary_slips.get(employee, [])

			if last_ss and (last_ss.end_date == self.payroll_period_end_date or not future_salary_slips):
				(
					annual_taxable_amount,
					tax_exemption_declaration,
					deductions_before_tax_calculation,
					standard_tax_exemption_amount,
				) = frappe.db.get_value(
					"Salary Slip",
					last_ss.name,
					[
						"annual_taxable_amount",
						"tax_exemption_declaration",
						"deductions_before_tax_calculation",
						"standard_tax_exemption_amount",
					],
				)
			elif future_salary_slips:
				last_ss = future_salary_slips[0]
				annual_taxable_amount = last_ss.get("annual_taxable_amount", 0.0)
				tax_exemption_declaration = last_ss.get("tax_exemption_declaration", 0.0)
				standard_tax_exemption_amount = last_ss.get("standard_tax_exemption_amount", 0.0)
				deductions_before_tax_calculation = last_ss.get("deductions_before_tax_calculation", 0.0)

			if annual_taxable_amount:
				# Remove exemptions already factored into salary slip so that report can apply its own logic (declaration vs proof)
				total_taxable_amount = (
					flt(annual_taxable_amount)
					+ flt(tax_exemption_declaration)
					+ flt(standard_tax_exemption_amount)
					+ flt(deductions_before_tax_calculation)
					- (emp_details["total_exemption"] - emp_details["non_taxable_earnings"])
				)

			emp_details["total_taxable_amount"] = total_taxable_amount

	def get_applicable_tax(self):
		self.add_column("Income Tax (Slab Based)", "income_tax_slab_based")
		self.add_column("Other Taxes and Charges")
		self.add_column("Total Applicable Tax", "applicable_tax")

		is_tax_rounded = frappe.db.get_value(
			"Salary Component",
			{"variable_based_on_taxable_salary": 1, "disabled": 0},
			"round_to_the_nearest_integer",
		)

		for emp, emp_details in self.employees.items():
			tax_slab = emp_details.get("income_tax_slab")
			if tax_slab:
				eval_data = self.get_data_for_eval(emp, emp_details)
				if eval_data is None:
					continue
				tax_slab = frappe.get_cached_doc("Income Tax Slab", tax_slab)
				eval_globals, eval_locals = eval_data
				tax_amount, other_taxes_and_charges = calculate_tax_by_tax_slab(
					emp_details["total_taxable_amount"],
					tax_slab,
					eval_globals=eval_globals,
					eval_locals=eval_locals,
				)
			else:
				tax_amount = 0.0
				other_taxes_and_charges = 0.0

			if is_tax_rounded:
				tax_amount = rounded(tax_amount)
				other_taxes_and_charges = rounded(other_taxes_and_charges)

			emp_details["income_tax_slab_based"] = tax_amount - other_taxes_and_charges
			emp_details["other_taxes_and_charges"] = other_taxes_and_charges
			emp_details["applicable_tax"] = tax_amount

	def get_data_for_eval(self, emp: str, emp_details: dict) -> tuple | None:
		last_ss = self.get_last_salary_slip(emp)

		if last_ss:
			salary_slip = frappe.get_cached_doc("Salary Slip", last_ss.name)
		else:
			salary_slip = frappe.new_doc("Salary Slip")
			salary_slip.employee = emp
			salary_slip.company = emp_details.company
			salary_slip.salary_structure = emp_details.salary_structure
			salary_slip.start_date = self.get_first_salary_slip_start_date(emp)
			salary_slip.payroll_frequency = frappe.db.get_value(
				"Salary Structure", emp_details.salary_structure, "payroll_frequency"
			)
			salary_slip.end_date = get_start_end_dates(
				salary_slip.payroll_frequency, salary_slip.start_date
			).end_date
			try:
				salary_slip.process_salary_structure()
			except Exception:
				self.skipped_employees.setdefault(
					emp,
					_("A salary slip could not be evaluated for this payroll period"),
				)
				return None

		eval_locals, __ = salary_slip.get_data_for_eval()

		return salary_slip.whitelisted_globals, eval_locals

	def exclude_skipped_employees(self):
		for employee in self.skipped_employees:
			self.employees.pop(employee, None)

	def notify_skipped_employees(self):
		if not self.skipped_employees:
			return

		employee_names = dict(
			frappe.get_all(
				"Employee",
				filters={"name": ("in", list(self.skipped_employees))},
				fields=["name", "employee_name"],
				as_list=1,
			)
		)

		rows = "".join(
			f"<li>{get_link_to_form('Employee', employee)} ({employee_names.get(employee, employee)}): {reason}</li>"
			for employee, reason in self.skipped_employees.items()
		)
		frappe.msgprint(
			_("The following employees were left out of the report:") + f"<ul>{rows}</ul>",
			title=_("Employees skipped"),
			indicator="orange",
		)

	def get_total_deducted_tax(self):
		SalaryComponent = frappe.qb.DocType("Salary Component")
		tax_components = (
			frappe.qb.from_(SalaryComponent)
			.select(SalaryComponent.name)
			.where(
				(SalaryComponent.is_income_tax_component == 1)
				| (SalaryComponent.variable_based_on_taxable_salary == 1)
			)
			.where(SalaryComponent.type == "Deduction")
			.where(SalaryComponent.disabled == 0)
		).run(pluck="name")

		for emp_details in self.employees.values():
			emp_details["total_tax_deducted"] = flt(emp_details.get("tax_deducted_till_date"))

		if not tax_components:
			return []

		self.add_column("Total Tax Deducted")

		ss = frappe.qb.DocType("Salary Slip")
		ss_ded = frappe.qb.DocType("Salary Detail")

		records = (
			frappe.qb.from_(ss)
			.inner_join(ss_ded)
			.on(ss.name == ss_ded.parent)
			.select(ss.employee, Sum(ss_ded.amount).as_("amount"))
			.where(ss.docstatus == 1)
			.where(ss.employee.isin(list(self.employees.keys())))
			.where(ss_ded.salary_component.isin(tax_components))
			.where(ss_ded.parentfield == "deductions")
			.where(ss.start_date >= self.payroll_period_start_date)
			.where(ss.end_date <= self.payroll_period_end_date)
			.groupby(ss.employee)
		).run(as_dict=True)

		for d in records:
			self.employees[d.employee]["total_tax_deducted"] += flt(d.amount)

	def get_payable_tax(self):
		self.add_column("Payable Tax")

		for __, emp_details in self.employees.items():
			payable_tax = flt(emp_details.get("applicable_tax")) - flt(emp_details.get("total_tax_deducted"))
			if payable_tax < 0:
				payable_tax = 0.0
			emp_details["payable_tax"] = payable_tax

	def add_column(self, label, fieldname=None, fieldtype=None, options=None, width=None):
		fieldtype = fieldtype or "Currency"
		col = {
			"label": _(label),
			"fieldname": fieldname or scrub(label),
			"fieldtype": fieldtype,
			"options": options or ("currency" if fieldtype == "Currency" else None),
			"width": width or "140px",
		}
		self.columns.append(col)

	def get_fixed_columns(self):
		self.columns = [
			{
				"label": _("Employee"),
				"fieldname": "employee",
				"fieldtype": "Link",
				"options": "Employee",
				"width": "140px",
			},
			{
				"label": _("Employee Name"),
				"fieldname": "employee_name",
				"fieldtype": "Data",
				"width": "160px",
			},
			{
				"label": _("Department"),
				"fieldname": "department",
				"fieldtype": "Link",
				"options": "Department",
				"width": "140px",
			},
			{
				"label": _("Designation"),
				"fieldname": "designation",
				"fieldtype": "Link",
				"options": "Designation",
				"width": "140px",
			},
			{"label": _("Date of Joining"), "fieldname": "date_of_joining", "fieldtype": "Date"},
			{
				"label": _("Income Tax Slab"),
				"fieldname": "income_tax_slab",
				"fieldtype": "Link",
				"options": "Income Tax Slab",
				"width": "140px",
			},
			{
				"label": _("Currency"),
				"fieldname": "currency",
				"fieldtype": "Link",
				"options": "Currency",
				"width": "90px",
			},
			{
				"label": _("Gross Earnings"),
				"fieldname": "gross_earnings",
				"fieldtype": "Currency",
				"options": "currency",
				"width": "140px",
			},
		]
