# Copyright (c) 2020, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from datetime import date
from itertools import pairwise

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cstr, flt, get_first_day, get_last_day, getdate

import erpnext

import hrms
from hrms.hr.utils import calculate_tax_with_marginal_relief


class IncomeTaxSlab(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from hrms.payroll.doctype.income_tax_slab_other_charges.income_tax_slab_other_charges import (
			IncomeTaxSlabOtherCharges,
		)
		from hrms.payroll.doctype.taxable_salary_slab.taxable_salary_slab import TaxableSalarySlab

		allow_tax_exemption: DF.Check
		amended_from: DF.Link | None
		company: DF.Link | None
		currency: DF.Link
		disabled: DF.Check
		effective_from: DF.Date
		other_taxes_and_charges: DF.Table[IncomeTaxSlabOtherCharges]
		slabs: DF.Table[TaxableSalarySlab]
		standard_tax_exemption_amount: DF.Currency
		tax_relief_limit: DF.Currency
	# end: auto-generated types

	def validate(self):
		if self.company and not self.currency:
			self.currency = erpnext.get_company_currency(self.company)
		self.validate_slabs()

	def validate_slabs(self):
		for slab in self.slabs:
			if flt(slab.percent_deduction) < 0:
				frappe.throw(_("Row #{0}: Percent Deduction cannot be negative").format(slab.idx))
			if flt(slab.to_amount) and flt(slab.to_amount) <= flt(slab.from_amount):
				frappe.throw(_("Row #{0}: To Amount must be greater than From Amount").format(slab.idx))

		unconditional = sorted(
			(d for d in self.slabs if not cstr(d.condition).strip()), key=lambda d: flt(d.from_amount)
		)
		for prev, slab in pairwise(unconditional):
			if not flt(prev.to_amount) or flt(slab.from_amount) < flt(prev.to_amount):
				frappe.throw(
					_("Row #{0}: Slab overlaps with row #{1}").format(slab.idx, prev.idx),
					title=_("Overlapping Slabs"),
				)


def calculate_tax_by_tax_slab(annual_taxable_earning, tax_slab, eval_globals=None, eval_locals=None):
	eval_globals = eval_globals or {}
	eval_locals = eval_locals or {}

	if annual_taxable_earning <= tax_slab.tax_relief_limit:
		return 0, 0

	tax_amount = calculate_base_tax_from_tax_slabs(
		annual_taxable_earning, tax_slab, eval_globals, eval_locals
	)

	with hrms.use_company_region(tax_slab.company):
		if tax_with_marginal_relief := calculate_tax_with_marginal_relief(
			tax_slab, tax_amount, annual_taxable_earning
		):
			tax_amount = tax_with_marginal_relief

		tax_amount, surcharge = apply_surcharge_with_marginal_relief(
			tax_amount, annual_taxable_earning, tax_slab, eval_globals, eval_locals
		)

	tax_amount, other_taxes = calculate_other_charges(tax_amount, annual_taxable_earning, tax_slab)
	return tax_amount, surcharge + other_taxes


def calculate_base_tax_from_tax_slabs(annual_taxable_earning, tax_slab, eval_globals, eval_locals):
	tax_amount = 0
	eval_locals.update({"annual_taxable_earning": annual_taxable_earning})

	previous_to_amount = None
	for slab in sorted(tax_slab.slabs, key=lambda slab: flt(slab.from_amount)):
		cond = cstr(slab.condition).strip()
		if cond and not eval_tax_slab_condition(cond, eval_globals, eval_locals):
			continue

		start = flt(slab.from_amount)
		# slabs written as 0-250000, 250001-400000 continue from the previous slab's end
		if previous_to_amount is not None and start == previous_to_amount + 1:
			start = previous_to_amount

		end = flt(slab.to_amount) or annual_taxable_earning
		if annual_taxable_earning > start:
			tax_amount += (min(annual_taxable_earning, end) - start) * flt(slab.percent_deduction) * 0.01

		previous_to_amount = flt(slab.to_amount) if slab.to_amount else None
	return tax_amount


def calculate_other_charges(tax_amount, annual_taxable_earning, tax_slab):
	total_other_taxes_and_charges = 0
	for d in tax_slab.other_taxes_and_charges:
		if flt(d.min_taxable_income) and flt(d.min_taxable_income) > annual_taxable_earning:
			continue

		if flt(d.max_taxable_income) and flt(d.max_taxable_income) < annual_taxable_earning:
			continue
		other_taxes_and_charges = tax_amount * flt(d.percent) / 100
		tax_amount += other_taxes_and_charges
		total_other_taxes_and_charges += other_taxes_and_charges

	return tax_amount, total_other_taxes_and_charges


def eval_tax_slab_condition(condition, eval_globals=None, eval_locals=None):
	if not eval_globals:
		eval_globals = {
			"int": int,
			"float": float,
			"long": int,
			"round": round,
			"date": date,
			"getdate": getdate,
			"get_first_day": get_first_day,
			"get_last_day": get_last_day,
		}
	try:
		condition = condition.strip()
		if condition:
			return frappe.safe_eval(condition, eval_globals, eval_locals)
	except NameError as err:
		frappe.throw(
			_("{0} <br> This error can be due to missing or deleted field.").format(str(err)),
			title=_("Name error"),
		)
	except SyntaxError as err:
		frappe.throw(_("Syntax error in condition: {0} in Income Tax Slab").format(str(err)))
	except Exception as e:
		frappe.throw(_("Error in formula or condition: {0} in Income Tax Slab").format(str(e)))
		raise


@erpnext.allow_regional
def apply_surcharge_with_marginal_relief(
	tax_amount, annual_taxable_earning, tax_slab, eval_globals, eval_locals
):
	return tax_amount, 0
