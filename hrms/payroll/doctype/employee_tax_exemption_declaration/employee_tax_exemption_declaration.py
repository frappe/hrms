# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe.model.document import Document
from frappe.model.mapper import get_mapped_doc
from frappe.utils import flt

import hrms
from hrms.hr.utils import (
	calculate_annual_eligible_hra_exemption,
	get_total_exemption_amount,
	validate_active_employee,
	validate_duplicate_exemption_for_payroll_period,
	validate_payroll_period_company,
	validate_tax_declaration,
)


class EmployeeTaxExemptionDeclaration(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from hrms.payroll.doctype.employee_tax_exemption_declaration_category.employee_tax_exemption_declaration_category import (
			EmployeeTaxExemptionDeclarationCategory,
		)

		amended_from: DF.Link | None
		company: DF.Link | None
		currency: DF.Link
		declarations: DF.Table[EmployeeTaxExemptionDeclarationCategory]
		department: DF.Link | None
		employee: DF.Link
		employee_name: DF.Data | None
		payroll_period: DF.Link
		total_declared_amount: DF.Currency
		total_exemption_amount: DF.Currency
	# end: auto-generated types

	def validate(self):
		validate_active_employee(self.employee)
		validate_tax_declaration(self.declarations, self.is_new())
		validate_payroll_period_company(self)
		validate_duplicate_exemption_for_payroll_period(
			self.doctype, self.name, self.payroll_period, self.employee
		)
		self.set_total_declared_amount()
		self.set_total_exemption_amount()
		self.calculate_hra_exemption()

	def set_total_declared_amount(self):
		self.total_declared_amount = 0.0
		for d in self.declarations:
			self.total_declared_amount += flt(d.amount)

	def set_total_exemption_amount(self):
		self.total_exemption_amount = flt(
			get_total_exemption_amount(self.declarations), self.precision("total_exemption_amount")
		)

	def calculate_hra_exemption(self):
		self.salary_structure_hra, self.annual_hra_exemption, self.monthly_hra_exemption = 0, 0, 0
		if self.get("monthly_house_rent"):
			with hrms.use_company_region(self.company):
				hra_exemption = calculate_annual_eligible_hra_exemption(self)
			if hra_exemption:
				self.total_exemption_amount += hra_exemption["annual_exemption"]
				self.total_exemption_amount = flt(
					self.total_exemption_amount, self.precision("total_exemption_amount")
				)
				self.salary_structure_hra = flt(
					hra_exemption["hra_amount"], self.precision("salary_structure_hra")
				)
				self.annual_hra_exemption = flt(
					hra_exemption["annual_exemption"], self.precision("annual_hra_exemption")
				)
				self.monthly_hra_exemption = flt(
					hra_exemption["monthly_exemption"], self.precision("monthly_hra_exemption")
				)


@frappe.whitelist()
def make_proof_submission(source_name: str, target_doc: str | Document | None = None) -> Document:
	doclist = get_mapped_doc(
		"Employee Tax Exemption Declaration",
		source_name,
		{
			"Employee Tax Exemption Declaration": {
				"doctype": "Employee Tax Exemption Proof Submission",
				"field_no_map": ["monthly_house_rent", "monthly_hra_exemption"],
			},
			"Employee Tax Exemption Declaration Category": {
				"doctype": "Employee Tax Exemption Proof Submission Detail",
				"add_if_empty": True,
			},
		},
		target_doc,
	)

	return doclist
