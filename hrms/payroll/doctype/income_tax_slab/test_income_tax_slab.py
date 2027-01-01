# Copyright (c) 2020, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.payroll.doctype.employee_tax_exemption_declaration.test_employee_tax_exemption_declaration import (
	create_payroll_period,
)
from hrms.payroll.doctype.income_tax_slab.income_tax_slab import (
	calculate_base_tax_from_tax_slabs,
	calculate_other_charges,
	calculate_tax_by_tax_slab,
)
from hrms.payroll.doctype.salary_structure.salary_structure import make_salary_slip
from hrms.payroll.doctype.salary_structure.test_salary_structure import make_salary_structure
from hrms.tests.utils import HRMSTestSuite

SIMPLE_SLABS = [
	{"from_amount": 0, "to_amount": 300000, "percent_deduction": 0, "condition": ""},
	{"from_amount": 300000, "to_amount": 700000, "percent_deduction": 5, "condition": ""},
	{"from_amount": 700000, "to_amount": 1000000, "percent_deduction": 10, "condition": ""},
	{"from_amount": 1000000, "to_amount": 0, "percent_deduction": 30, "condition": ""},
]

PLUS_ONE_SLABS = [
	{"from_amount": 0, "to_amount": 300000, "percent_deduction": 0, "condition": ""},
	{"from_amount": 300001, "to_amount": 700000, "percent_deduction": 5, "condition": ""},
	{"from_amount": 700001, "to_amount": 1000000, "percent_deduction": 10, "condition": ""},
	{"from_amount": 1000001, "to_amount": 0, "percent_deduction": 30, "condition": ""},
]


class TestIncomeTaxSlab(HRMSTestSuite):
	def setUp(self):
		self.slab = make_income_tax_slab(SIMPLE_SLABS)
		self.slab_with_cess = make_income_tax_slab(
			SIMPLE_SLABS,
			other_taxes_and_charges=[
				{"description": "cess", "percent": 4, "min_taxable_income": 0, "max_taxable_income": 0}
			],
		)

	# calculate_base_tax_from_tax_slabs

	def test_shared_boundaries_do_not_tax_the_boundary_twice(self):
		self.assertAlmostEqual(calculate_base_tax_from_tax_slabs(300000, self.slab, None, {}), 0)
		self.assertAlmostEqual(calculate_base_tax_from_tax_slabs(500000, self.slab, None, {}), 10000)
		self.assertAlmostEqual(calculate_base_tax_from_tax_slabs(1200000, self.slab, None, {}), 110000)

	def test_plus_one_boundaries_match_shared_boundaries(self):
		slab = make_income_tax_slab(PLUS_ONE_SLABS)

		for income in (300000, 500000, 700000, 1200000):
			self.assertAlmostEqual(
				calculate_base_tax_from_tax_slabs(income, slab, None, {}),
				calculate_base_tax_from_tax_slabs(income, self.slab, None, {}),
			)

	def test_fractional_income_is_taxed_in_plus_one_gap(self):
		slab = make_income_tax_slab(PLUS_ONE_SLABS)

		self.assertAlmostEqual(calculate_base_tax_from_tax_slabs(300000.5, slab, None, {}), 0.025)
		self.assertAlmostEqual(calculate_base_tax_from_tax_slabs(300000.5, self.slab, None, {}), 0.025)

	def test_slabs_are_applied_in_amount_order_after_conditions(self):
		slab = make_income_tax_slab(
			[
				{"from_amount": 700001, "to_amount": 0, "percent_deduction": 10, "condition": ""},
				{"from_amount": 300001, "to_amount": 700000, "percent_deduction": 5, "condition": ""},
				{
					"from_amount": 300001,
					"to_amount": 700000,
					"percent_deduction": 50,
					"condition": "annual_taxable_earning < 0",
				},
				{"from_amount": 0, "to_amount": 300000, "percent_deduction": 0, "condition": ""},
			]
		)

		self.assertAlmostEqual(calculate_base_tax_from_tax_slabs(800000, slab, None, {}), 30000)

	# calculate_other_charges

	def test_other_charges_applied_as_flat_rate(self):
		"""Charges in other_taxes_and_charges are a flat percentage — no marginal relief logic."""
		base_tax = calculate_base_tax_from_tax_slabs(1500000, self.slab_with_cess, None, {})

		_, cess = calculate_other_charges(base_tax, 1500000, self.slab_with_cess)

		self.assertEqual(cess, base_tax * 4 / 100)

	def test_other_charges_no_marginal_relief_at_threshold(self):
		"""A surcharge row in other_taxes_and_charges at an income where marginal relief
		would normally apply is still computed as a plain percentage — no relief reduction."""
		# Income just above 50L — where marginal relief would apply if using surcharge_slabs
		income = 5100000
		slab = make_income_tax_slab(
			SIMPLE_SLABS,
			other_taxes_and_charges=[
				{
					"description": "Surcharge 10%",
					"percent": 10,
					"min_taxable_income": 0,
					"max_taxable_income": 0,
				}
			],
		)
		base_tax = calculate_base_tax_from_tax_slabs(income, slab, None, {})

		_, surcharge = calculate_other_charges(base_tax, income, slab)

		self.assertEqual(surcharge, base_tax * 10 / 100)

	def test_other_charges_skipped_outside_income_range(self):
		"""Charges with min/max taxable income bounds are skipped when income is outside the range."""
		slab = make_income_tax_slab(
			SIMPLE_SLABS,
			other_taxes_and_charges=[
				{
					"description": "High income cess",
					"percent": 4,
					"min_taxable_income": 10000000,
					"max_taxable_income": 0,
				}
			],
		)
		base_tax = calculate_base_tax_from_tax_slabs(1500000, slab, None, {})

		_, charge = calculate_other_charges(base_tax, 1500000, slab)

		self.assertEqual(charge, 0)

	# calculate_tax_by_tax_slab

	def test_zero_tax_below_relief_limit(self):
		"""Income at or below tax_relief_limit returns zero tax."""
		slab = make_income_tax_slab(SIMPLE_SLABS, tax_relief_limit=700000)

		tax, _ = calculate_tax_by_tax_slab(700000, slab, None, {})

		self.assertEqual(tax, 0)

	def test_tax_calculated_above_relief_limit(self):
		"""Income above tax_relief_limit produces non-zero tax."""
		slab = make_income_tax_slab(SIMPLE_SLABS, tax_relief_limit=700000)

		tax, _ = calculate_tax_by_tax_slab(800000, slab, None, {})

		self.assertGreater(tax, 0)

	def test_marginal_relief_follows_the_slab_company_country(self):
		"""On a site whose country is not India, a slab of an Indian company still gets marginal relief."""
		self.addCleanup(setattr, frappe.flags, "country", frappe.flags.country)
		frappe.flags.country = "United Kingdom"

		slab = make_income_tax_slab(SIMPLE_SLABS, tax_relief_limit=700000)
		slab.marginal_relief_limit = 800000

		# India: tax is limited to the 10,000 earned above the relief limit
		slab.company = "_Test Company"
		tax, _ = calculate_tax_by_tax_slab(710000, slab, None, {})
		self.assertEqual(tax, 10000)

		# United States: full slab tax, 20,000 at 5% + 1,000 at 10%
		slab.company = "_Test Company 1"
		tax, _ = calculate_tax_by_tax_slab(710000, slab, None, {})
		self.assertEqual(tax, 21000)

	def test_cess_computed_on_base_tax(self):
		"""other_taxes_and_charges (cess) is computed on the running tax total passed in."""
		base_tax = calculate_base_tax_from_tax_slabs(1500000, self.slab_with_cess, None, {})
		total_tax, charges = calculate_tax_by_tax_slab(1500000, self.slab_with_cess, None, {})

		expected_cess = base_tax * 4 / 100
		self.assertEqual(charges, expected_cess)
		self.assertEqual(total_tax, base_tax + expected_cess)

	def test_surcharge_then_cess_reflected_in_salary_slip_tds(self):
		"""Integration: TDS on a salary slip equals (base_tax + 10% surcharge + 4% cess) / 12.
		Surcharge is applied first, so cess base is base_tax + surcharge — not base_tax alone."""
		income_tax_slab = frappe.get_doc(
			{
				"doctype": "Income Tax Slab",
				"name": "_Test Slab Surcharge Cess",
				"effective_from": "2024-04-01",
				"currency": "INR",
				"tax_relief_limit": 0,
				"slabs": [
					{"from_amount": 0, "to_amount": 300000, "percent_deduction": 0},
					{"from_amount": 300000, "to_amount": 700000, "percent_deduction": 5},
					{"from_amount": 700000, "to_amount": 1000000, "percent_deduction": 10},
					{"from_amount": 1000000, "to_amount": 0, "percent_deduction": 30},
				],
				"other_taxes_and_charges": [
					{
						"description": "Surcharge 10%",
						"percent": 10,
						"min_taxable_income": 5000000,
						"max_taxable_income": 0,
					},
					{
						"description": "Cess 4%",
						"percent": 4,
						"min_taxable_income": 0,
						"max_taxable_income": 0,
					},
				],
			}
		)
		income_tax_slab.insert(ignore_permissions=True)
		income_tax_slab.submit()

		payroll_period = create_payroll_period(
			name="_Test Payroll Period Surcharge Cess", company="_Test Company"
		)
		employee = make_employee("test_surcharge_cess@salary.slip", company="_Test Company")

		salary_structure = make_salary_structure(
			"Structure for Surcharge Cess Test",
			"Monthly",
			test_tax=True,
			employee=employee,
			payroll_period=payroll_period,
			company="_Test Company",
			base=600000,  # ₹7.2 M annual — in 10% surcharge band (min_taxable_income: 50L)
		)

		ssa_name = frappe.db.get_value("Salary Structure Assignment", {"employee": employee, "docstatus": 1})
		frappe.db.set_value("Salary Structure Assignment", ssa_name, "income_tax_slab", income_tax_slab.name)

		# Post on the first day of the payroll period → remaining_sub_periods = 12
		salary_slip = make_salary_slip(
			salary_structure.name,
			employee=employee,
			posting_date=payroll_period.start_date,
		)

		tds = next((d.amount for d in salary_slip.deductions if d.salary_component == "TDS"), 0)

		annual_income = salary_slip.annual_taxable_amount
		base_tax = calculate_base_tax_from_tax_slabs(annual_income, income_tax_slab, None, {})
		surcharge = base_tax * 10 / 100
		cess = (base_tax + surcharge) * 4 / 100
		expected_tds = round((base_tax + surcharge + cess) / 12)

		self.assertEqual(tds, expected_tds)

	def test_invalid_slab_rows_rejected(self):
		def new_slab(rows):
			return frappe.get_doc(
				{
					"doctype": "Income Tax Slab",
					"name": "_Test Slab Row Validation",
					"effective_from": "2024-04-01",
					"currency": "INR",
					"slabs": [{"from_amount": a, "to_amount": b, "percent_deduction": c} for a, b, c in rows],
				}
			)

		for rows in (
			((0, 0, 10), (500000, 250000, 10)),
			((0, 300000, 0), (200000, 0, 10)),
			((0, 0, 10), (500000, 0, 20)),
			((0, 0, -5),),
		):
			with self.subTest(rows=rows):
				self.assertRaises(frappe.ValidationError, new_slab(rows).validate)

		new_slab(((0, 250000, 0), (250000, 500000, 5), (500001, 0, 20))).validate()

	def test_both_slab_boundary_conventions_tax_exactly(self):
		shared = make_income_tax_slab(
			[
				{"from_amount": 0, "to_amount": 250000, "percent_deduction": 0},
				{"from_amount": 250000, "to_amount": 500000, "percent_deduction": 5},
				{"from_amount": 500000, "to_amount": 0, "percent_deduction": 20},
			]
		)
		plus_one = make_income_tax_slab(
			[
				{"from_amount": 0, "to_amount": 250000, "percent_deduction": 0},
				{"from_amount": 250001, "to_amount": 500000, "percent_deduction": 5},
				{"from_amount": 500001, "to_amount": 0, "percent_deduction": 20},
			]
		)
		flat = make_income_tax_slab([{"from_amount": 0, "to_amount": 0, "percent_deduction": 10}])

		for slab in (shared, plus_one):
			self.assertAlmostEqual(calculate_base_tax_from_tax_slabs(800000, slab, None, {}), 72500)
			self.assertAlmostEqual(calculate_base_tax_from_tax_slabs(250000.5, slab, None, {}), 0.025)
			self.assertAlmostEqual(calculate_base_tax_from_tax_slabs(250000, slab, None, {}), 0)
		self.assertAlmostEqual(calculate_base_tax_from_tax_slabs(600000, flat, None, {}), 60000)


def make_income_tax_slab(slabs, other_taxes_and_charges=None, tax_relief_limit=0):
	return frappe._dict(
		slabs=[frappe._dict(**s) for s in slabs],
		surcharge_slabs=[],
		other_taxes_and_charges=[frappe._dict(**c) for c in (other_taxes_and_charges or [])],
		tax_relief_limit=tax_relief_limit,
	)
