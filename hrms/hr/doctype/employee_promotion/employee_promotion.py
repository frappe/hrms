# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

<<<<<<< HEAD
from hrms.hr.utils import update_employee_work_history, validate_active_employee


class EmployeePromotion(Document):
	def validate(self):
		validate_active_employee(self.employee)
=======
from hrms.hr.utils import get_formatted_value, update_employee_work_history, validate_active_employee
from hrms.payroll.doctype.salary_structure_assignment.salary_structure_assignment import (
	PERIODS_PER_YEAR,
	get_promotion_assignments,
)
from hrms.payroll.utils import CTC_SOLVER_TOLERANCE, get_breakup_rows, solve_base_for_ctc


class EmployeePromotion(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from hrms.hr.doctype.employee_property_history.employee_property_history import (
			EmployeePropertyHistory,
		)
		from hrms.hr.doctype.job_offer_component.job_offer_component import JobOfferComponent

		amended_from: DF.Link | None
		company: DF.Link | None
		ctc_breakup: DF.Table[JobOfferComponent]
		current_base: DF.Currency
		current_ctc: DF.Currency
		current_salary_structure: DF.Link | None
		current_salary_structure_assignment: DF.Link | None
		department: DF.Link | None
		employee: DF.Link
		employee_name: DF.Data | None
		promotion_date: DF.Date
		promotion_details: DF.Table[EmployeePropertyHistory]
		revised_base: DF.Currency
		revised_ctc: DF.Currency
		salary_currency: DF.Link | None
		salary_structure: DF.Link | None
	# end: auto-generated types

	def validate(self):
		validate_active_employee(self.employee)
		self.set_current_salary()
		self.set_revised_salary()

	def set_current_salary(self):
		salary = get_salary_on(self.employee, self.promotion_date)
		self.current_salary_structure_assignment = salary.name
		self.current_salary_structure = salary.salary_structure
		self.current_base = salary.base
		self.current_ctc = salary.ctc
		if not self.salary_structure:
			self.salary_structure = salary.salary_structure

	def set_revised_salary(self):
		self.set("ctc_breakup", [])
		if not self.salary_structure:
			return

		if self.revised_base_follows_ctc():
			self.solve_revised_base_on_save()

		assignment = self.get_revised_assignment()
		if not assignment:
			return

		self.revised_ctc = assignment.ctc
		frequency = frappe.get_cached_value("Salary Structure", self.salary_structure, "payroll_frequency")
		periods = PERIODS_PER_YEAR.get(frequency, 12)
		self.set("ctc_breakup", get_breakup_rows(assignment, periods, assignment.ctc))

	def revised_base_follows_ctc(self) -> bool:
		if not self.revised_ctc:
			return False
		if not self.revised_base:
			return True
		# both are new on a first save, so the base wins
		return self.has_value_changed("revised_ctc") and not self.has_value_changed("revised_base")

	def solve_revised_base_on_save(self):
		target_ctc = flt(self.revised_ctc)
		self.revised_base, self.revised_ctc = self.solve_revised_base()
		if abs(self.revised_ctc - target_ctc) > CTC_SOLVER_TOLERANCE:
			frappe.msgprint(
				_("Revised CTC set to {0}, the closest this salary structure can produce.").format(
					fmt_money(self.revised_ctc, currency=self.salary_currency)
				),
				alert=True,
				indicator="orange",
			)

	def get_revised_ctc(self) -> float:
		assignment = self.get_revised_assignment()
		return assignment.ctc if assignment else 0.0

	def solve_revised_base(self) -> tuple[float, float]:
		return solve_base_for_ctc(self.new_revised_assignment(), self.revised_ctc)

	def get_revised_assignment(self) -> Document | None:
		if not (self.salary_structure and self.revised_base):
			return None

		assignment = self.new_revised_assignment()
		assignment.base = self.revised_base
		assignment.calculate_ctc_and_gross()
		return assignment

	def new_revised_assignment(self) -> Document:
		assignment = frappe.new_doc("Salary Structure Assignment")
		assignment.employee = self.get_promoted_employee()
		assignment.salary_structure = self.salary_structure
		assignment.company = self.company
		assignment.currency = frappe.get_cached_value("Salary Structure", self.salary_structure, "currency")
		assignment.from_date = self.promotion_date
		if self.current_salary_structure_assignment:
			assignment.variable = frappe.db.get_value(
				"Salary Structure Assignment", self.current_salary_structure_assignment, "variable"
			)

		return assignment

	def get_promoted_employee(self) -> Document:
		employee = frappe.get_doc("Employee", self.employee)
		meta = frappe.get_meta("Employee")
		for row in self.promotion_details:
			if field := meta.get_field(row.fieldname):
				employee.set(row.fieldname, get_formatted_value(row.new, field.fieldtype))

		return employee
>>>>>>> 55f77e6 (feat(promotion): show the revised CTC break-up)

	def before_submit(self):
		if getdate(self.promotion_date) > getdate():
			frappe.throw(
				_("Employee Promotion cannot be submitted before Promotion Date"),
				frappe.DocstatusTransitionError,
			)

	def on_submit(self):
		employee = frappe.get_doc("Employee", self.employee)
		employee = update_employee_work_history(employee, self.promotion_details, date=self.promotion_date)

		if self.revised_ctc:
			employee.ctc = self.revised_ctc

		employee.save()

	def on_cancel(self):
		employee = frappe.get_doc("Employee", self.employee)
		employee = update_employee_work_history(employee, self.promotion_details, cancel=True)

		if self.revised_ctc:
			employee.ctc = self.current_ctc

		employee.save()
