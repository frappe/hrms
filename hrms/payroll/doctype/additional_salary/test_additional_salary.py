# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.utils import add_days, add_months, get_first_day, nowdate

import erpnext
from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.payroll.doctype.salary_component.test_salary_component import create_salary_component
from hrms.payroll.doctype.salary_slip.test_salary_slip import make_employee_salary_slip
from hrms.payroll.doctype.salary_structure.test_salary_structure import (
	make_salary_slip,
	make_salary_structure,
)
from hrms.tests.utils import HRMSTestSuite


class TestAdditionalSalary(HRMSTestSuite):
	def test_recurring_additional_salary(self):
		amount = 0
		salary_component = None
		emp_id = make_employee("test_additional@salary.com", company="_Test Company")
		frappe.db.set_value("Employee", emp_id, "relieving_date", add_days(nowdate(), 1800))
		salary_structure = make_salary_structure(
			"Test Salary Structure Additional Salary",
			"Monthly",
			employee=emp_id,
			from_date=add_days(nowdate(), -50),
			company="_Test Company",
		)
		add_sal = get_additional_salary(emp_id)

		ss = make_employee_salary_slip(emp_id, "Monthly", salary_structure=salary_structure.name)
		for earning in ss.earnings:
			if earning.salary_component == "Recurring Salary Component":
				amount = earning.amount
				salary_component = earning.salary_component
				break

		self.assertEqual(amount, add_sal.amount)
		self.assertEqual(salary_component, add_sal.salary_component)

	def test_disabled_recurring_additional_salary(self):
		emp_id = make_employee("test_additional@salary.com", company="_Test Company")

		salary_structure = make_salary_structure(
			"Test Salary Structure Additional Salary",
			"Monthly",
			employee=emp_id,
			from_date=add_days(nowdate(), -50),
			company="_Test Company",
		)
		add_sal = get_additional_salary(emp_id)
		ss = make_employee_salary_slip(emp_id, "Monthly", salary_structure=salary_structure.name)
		salary_componets = [earning.salary_component for earning in ss.earnings]
		self.assertIn("Recurring Salary Component", salary_componets)

		# Test disabling recurring additional salary
		posting_date = add_months(ss.posting_date, 1)
		frappe.db.set_value("Additional Salary", add_sal.name, "disabled", 1)

		ss = make_salary_slip(salary_structure.name, employee=emp_id, posting_date=posting_date)

		salary_components = [earning.salary_component for earning in ss.earnings]
		self.assertNotIn("Recurring Salary Component", salary_components)

	def test_non_recurring_additional_salary(self):
		amount = 0
		salary_component = None
		date = nowdate()

		emp_id = make_employee("test_additional@salary.com", company="_Test Company")
		frappe.db.set_value("Employee", emp_id, "relieving_date", add_days(date, 1800))
		salary_structure = make_salary_structure(
			"Test Salary Structure Additional Salary",
			"Monthly",
			employee=emp_id,
			company="_Test Company",
		)
		add_sal = get_additional_salary(emp_id, recurring=False, payroll_date=date)

		ss = make_employee_salary_slip(emp_id, "Monthly", salary_structure=salary_structure.name)

		amount, salary_component = None, None
		for earning in ss.earnings:
			if earning.salary_component == "Recurring Salary Component":
				amount = earning.amount
				salary_component = earning.salary_component
				break

		self.assertEqual(amount, add_sal.amount)
		self.assertEqual(salary_component, add_sal.salary_component)

		# should not show up in next months
		ss.posting_date = add_months(date, 1)
		ss.start_date = ss.end_date = None
		ss.earnings = []
		ss.deductions = []
		ss.save()

		amount, salary_component = None, None
		for earning in ss.earnings:
			if earning.salary_component == "Recurring Salary Component":
				amount = earning.amount
				salary_component = earning.salary_component
				break

		self.assertIsNone(amount)
		self.assertIsNone(salary_component)

	def test_overwrite_salary_structure_amount(self):
		emp_id = make_employee("test_additional@salary.com", company="_Test Company")

		# Salary Structure created with HRA Salary Component amount as 3000
		salary_structure = make_salary_structure(
			"Test Salary Structure Additional Salary",
			"Monthly",
			employee=emp_id,
			company="_Test Company",
		)
		self.assertEqual(salary_structure.earnings[1].amount, 3000)

		date = nowdate()

		# this will overwrite HRA Salary Component amount as 5000
		get_additional_salary(
			emp_id, recurring=False, payroll_date=date, salary_component="HRA", overwrite_salary_structure=1
		)
		salary_slip = make_salary_slip(salary_structure.name, employee=emp_id, posting_date=date)
		self.assertEqual(salary_slip.earnings[1].amount, 5000)

	def test_zero_overwrite_sets_structure_amount_to_zero(self):
		emp_id = make_employee("test_additional@salary.com", company="_Test Company")
		salary_structure = make_salary_structure(
			"Test Salary Structure Additional Salary",
			"Monthly",
			employee=emp_id,
			company="_Test Company",
		)
		frappe.db.set_value("Salary Component", "HRA", "remove_if_zero_valued", 0)

		date = nowdate()
		get_additional_salary(
			emp_id,
			recurring=False,
			payroll_date=date,
			salary_component="HRA",
			overwrite_salary_structure=1,
			amount=0,
		)
		salary_slip = make_salary_slip(salary_structure.name, employee=emp_id, posting_date=date)

		hra = next(row for row in salary_slip.earnings if row.salary_component == "HRA")
		self.assertEqual(hra.amount, 0)

	def test_zero_overwrite_removes_zero_valued_component(self):
		emp_id = make_employee("test_additional@salary.com", company="_Test Company")
		salary_structure = make_salary_structure(
			"Test Salary Structure Additional Salary",
			"Monthly",
			employee=emp_id,
			company="_Test Company",
		)

		date = nowdate()
		get_additional_salary(
			emp_id,
			recurring=False,
			payroll_date=date,
			salary_component="HRA",
			overwrite_salary_structure=1,
			amount=0,
		)
		salary_slip = make_salary_slip(salary_structure.name, employee=emp_id, posting_date=date)

		self.assertNotIn("HRA", [row.salary_component for row in salary_slip.earnings])

	def test_zero_overwrite_of_tax_component_is_kept(self):
		emp_id = make_employee("test_additional@salary.com", company="_Test Company")
		salary_structure = make_salary_structure(
			"Test Salary Structure Additional Salary",
			"Monthly",
			employee=emp_id,
			test_tax=True,
			company="_Test Company",
		)

		date = nowdate()
		additional_salary = get_additional_salary(
			emp_id,
			recurring=False,
			payroll_date=date,
			salary_component="TDS",
			overwrite_salary_structure=1,
			amount=0,
		)
		salary_slip = make_salary_slip(salary_structure.name, employee=emp_id, posting_date=date)

		tds = next(row for row in salary_slip.deductions if row.salary_component == "TDS")
		self.assertEqual(tds.additional_salary, additional_salary.name)

	def test_zero_overwrite_of_accrual_component_records_no_payout(self):
		emp_id = make_employee("test_additional@salary.com", company="_Test Company")
		salary_structure = make_salary_structure(
			"Test Salary Structure Additional Salary",
			"Monthly",
			employee=emp_id,
			test_accrual_component=True,
			company="_Test Company",
		)

		date = nowdate()
		get_additional_salary(
			emp_id,
			recurring=False,
			payroll_date=date,
			salary_component="Accrued Earnings",
			overwrite_salary_structure=1,
			amount=0,
		)
		salary_slip = make_salary_slip(salary_structure.name, employee=emp_id, posting_date=date)

		payouts = [
			entry
			for entry in salary_slip.benefit_ledger_components
			if entry["salary_component"] == "Accrued Earnings" and entry.get("transaction_type") == "Payout"
		]
		self.assertEqual(payouts, [])

	def test_overwrite_tax_component(self):
		def _get_tds_component(doc) -> dict:
			return next(
				(d for d in salary_slip.get("deductions") if d.salary_component == "TDS"), frappe._dict()
			)

		emp_id = make_employee("test_additional@salary.com", company="_Test Company")
		salary_structure = make_salary_structure(
			"Test Salary Structure Additional Salary",
			"Monthly",
			employee=emp_id,
			test_tax=True,
			company="_Test Company",
		)
		date = nowdate()

		# Overwrites TDS Salary Component amount as 5000
		additional_salary = get_additional_salary(
			emp_id, recurring=False, payroll_date=date, salary_component="TDS", overwrite_salary_structure=1
		)
		salary_slip = make_salary_slip(salary_structure.name, employee=emp_id, posting_date=date)
		tds_component = _get_tds_component(salary_slip)
		self.assertEqual(tds_component.additional_salary, additional_salary.name)
		self.assertEqual(tds_component.amount, 5000)

		# Calculates TDS as per tax slabs
		additional_salary.cancel()
		salary_slip = make_salary_slip(salary_structure.name, employee=emp_id, posting_date=date)
		tds_component = _get_tds_component(salary_slip)
		self.assertIsNone(tds_component.additional_salary)
		self.assertNotEqual(tds_component.amount, 5000)

	def test_validate_duplicate_or_overlapping_additional_salary(self):
		emp_id = make_employee("test_additional@salary.com", company="_Test Company")
		date = nowdate()
		make_salary_structure(
			"Test Salary Structure Additional Salary",
			"Monthly",
			employee=emp_id,
			from_date=add_days(date, -50),
			company="_Test Company",
		)
		get_additional_salary(emp_id, overwrite_salary_structure=1)
		additional_salary_doc = frappe.get_doc(
			{
				"doctype": "Additional Salary",
				"employee": emp_id,
				"salary_component": "Recurring Salary Component",
				"payroll_date": date,
				"amount": 5000,
				"overwrite_salary_structure_amount": 1,
			}
		)
		with self.assertRaises(frappe.ValidationError):
			additional_salary_doc.save()

	def test_recurring_additional_salary_ending_mid_period(self):
		emp_id = make_employee("test_additional@salary.com", company="_Test Company")
		salary_structure = make_salary_structure(
			"Test Salary Structure Additional Salary",
			"Monthly",
			employee=emp_id,
			from_date=add_months(get_first_day(nowdate()), -2),
			company="_Test Company",
		)
		create_salary_component("Recurring Salary Component")
		recurring = frappe.get_doc(
			{
				"doctype": "Additional Salary",
				"employee": emp_id,
				"company": "_Test Company",
				"currency": "INR",
				"salary_component": "Recurring Salary Component",
				"amount": 5000,
				"is_recurring": 1,
				"from_date": add_months(get_first_day(nowdate()), -1),
				"to_date": add_days(get_first_day(nowdate()), 9),
			}
		).insert()
		recurring.submit()

		ss = make_employee_salary_slip(emp_id, "Monthly", salary_structure=salary_structure.name)
		self.assertIn(
			recurring.name,
			[earning.additional_salary for earning in ss.earnings if earning.additional_salary],
		)

	def test_duplicate_overwrite_additional_salary_in_same_period(self):
		emp_id = make_employee("test_additional@salary.com", company="_Test Company")
		make_salary_structure(
			"Test Salary Structure Additional Salary",
			"Monthly",
			employee=emp_id,
			from_date=add_months(get_first_day(nowdate()), -2),
			company="_Test Company",
		)
		month_start = get_first_day(nowdate())
		get_additional_salary(emp_id, recurring=False, payroll_date=month_start, overwrite_salary_structure=1)

		def additional_salary(**kwargs):
			return frappe.get_doc(
				{
					"doctype": "Additional Salary",
					"employee": emp_id,
					"company": "_Test Company",
					"currency": "INR",
					"salary_component": "Recurring Salary Component",
					"amount": 3000,
					"overwrite_salary_structure_amount": 1,
					**kwargs,
				}
			)

		self.assertRaises(
			frappe.ValidationError, additional_salary(payroll_date=add_days(month_start, 19)).save
		)
		self.assertRaises(
			frappe.ValidationError,
			additional_salary(
				is_recurring=1, from_date=add_months(month_start, -1), to_date=add_months(month_start, 1)
			).save,
		)

	def test_currency_must_match_salary_structure_assignment(self):
		emp_id = make_employee("test_additional@salary.com", company="_Test Company")
		make_salary_structure(
			"Test Salary Structure Additional Salary",
			"Monthly",
			employee=emp_id,
			from_date=add_days(nowdate(), -50),
			company="_Test Company",
		)
		create_salary_component("Recurring Salary Component")
		additional_salary = frappe.get_doc(
			{
				"doctype": "Additional Salary",
				"employee": emp_id,
				"company": "_Test Company",
				"currency": "USD",
				"salary_component": "Recurring Salary Component",
				"amount": 100,
				"payroll_date": nowdate(),
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, "Currency", additional_salary.save)


def get_additional_salary(
	emp_id,
	recurring=True,
	payroll_date=None,
	salary_component=None,
	overwrite_salary_structure=0,
	amount=5000,
):
	create_salary_component("Recurring Salary Component")
	add_sal = frappe.new_doc("Additional Salary")
	add_sal.company = "_Test Company"
	add_sal.employee = emp_id
	add_sal.salary_component = salary_component or "Recurring Salary Component"

	add_sal.is_recurring = 1 if recurring else 0
	add_sal.from_date = add_days(nowdate(), -50)
	add_sal.to_date = add_days(nowdate(), 180)
	add_sal.payroll_date = payroll_date
	add_sal.overwrite_salary_structure_amount = overwrite_salary_structure

	add_sal.amount = amount
	add_sal.currency = "INR"
	add_sal.save()
	add_sal.submit()

	return add_sal
