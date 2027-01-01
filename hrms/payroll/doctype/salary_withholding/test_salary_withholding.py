# Copyright (c) 2024, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.utils import add_days, add_months, getdate

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.payroll.doctype.payroll_entry.payroll_entry import get_start_end_dates
from hrms.payroll.doctype.payroll_entry.test_payroll_entry import make_payroll_entry
from hrms.payroll.doctype.salary_structure.test_salary_structure import make_salary_structure
from hrms.tests.test_utils import create_department
from hrms.tests.utils import HRMSTestSuite

COMPANY_NAME = "_Test Company"
MONTH_1_START = getdate("2024-01-01")
MONTH_1_END = getdate("2024-01-31")
MONTH_2_START = getdate("2024-02-01")
MONTH_2_END = getdate("2024-02-29")


class TestSalaryWithholding(HRMSTestSuite):
	def setUp(self):
		self.company = frappe.get_doc("Company", COMPANY_NAME)
		default_payroll_payble_account = frappe.get_value(
			"Company", self.company.name, "default_payroll_payable_account"
		)
		frappe.db.set_value("Account", default_payroll_payble_account, "account_type", "Payable")
		self.employee1 = make_employee("employee1@example.com", company=COMPANY_NAME, designation="Engineer")
		self.employee2 = make_employee("employee2@example.com", company=COMPANY_NAME, designation="Engineer")

		make_salary_structure(
			"Test Withholding",
			"Monthly",
			company=COMPANY_NAME,
			employee=self.employee1,
			from_date=MONTH_1_START,
		)
		make_salary_structure(
			"Test Withholding",
			"Monthly",
			company=COMPANY_NAME,
			employee=self.employee2,
			from_date=MONTH_1_START,
		)

	def test_set_withholding_cycles_and_to_date(self):
		withholding = create_salary_withholding(self.employee1, MONTH_1_START, 2)

		self.assertEqual(withholding.to_date, MONTH_2_END)
		self.assertEqual(withholding.cycles[0].from_date, MONTH_1_START)
		self.assertEqual(withholding.cycles[0].to_date, MONTH_1_END)
		self.assertEqual(withholding.cycles[1].from_date, MONTH_2_START)
		self.assertEqual(withholding.cycles[1].to_date, MONTH_2_END)

	def test_salary_withholding(self):
		withholding = create_salary_withholding(self.employee1, MONTH_1_START, 2)
		withholding.submit()
		payroll_entry = self._make_payroll_entry()

		payroll_employee = self._get_payroll_employee_row(payroll_entry)
		self.assertEqual(payroll_employee.is_salary_withheld, 1)

		salary_slip = get_salary_slip_details(payroll_entry.name, self.employee1)
		self.assertEqual(salary_slip.salary_withholding, withholding.name)
		self.assertEqual(salary_slip.salary_withholding_cycle, withholding.cycles[0].name)
		self.assertEqual(salary_slip.status, "Withheld")
		self.assertEqual(withholding.status, "Withheld")

	def test_release_withheld_salaries(self):
		withholding = create_salary_withholding(self.employee1, MONTH_1_START, 2)
		withholding.submit()

		def test_run_payroll_for_cycle(withholding_cycle):
			# bank entry should skip withheld salaries
			payroll_entry = self._make_payroll_entry(withholding_cycle.from_date)
			bank_entry = payroll_entry.make_bank_entry()
			self._submit_bank_entry(bank_entry)
			has_withheld_salary = any(row.party == self.employee1 for row in bank_entry.accounts)
			self.assertFalse(has_withheld_salary)

			# separate bank entry for withheld salaries
			# test Bank Entry linking
			bank_entry_for_withheld_salaries = payroll_entry.make_bank_entry(for_withheld_salaries=1)
			withholding_cycle.reload()
			self.assertEqual(withholding_cycle.journal_entry, bank_entry_for_withheld_salaries.name)

			# test released salary on bank entry submission
			self._submit_bank_entry(bank_entry_for_withheld_salaries)
			withholding_cycle.reload()
			self.assertEqual(withholding_cycle.is_salary_released, 1)
			salary_slip = get_salary_slip_details(payroll_entry.name, self.employee1)
			self.assertEqual(salary_slip.status, "Submitted")
			payroll_employee = self._get_payroll_employee_row(payroll_entry)
			self.assertEqual(payroll_employee.is_salary_withheld, 0)

			return payroll_entry, bank_entry_for_withheld_salaries

		# run payroll for each withholding cycle
		for cycle in withholding.cycles:
			payroll_entry, bank_entry = test_run_payroll_for_cycle(cycle)
		withholding.reload()
		self.assertEqual(withholding.status, "Released")

		# test payment cancellation for withheld salaries
		bank_entry.cancel()
		withholding.reload()

		self.assertEqual(withholding.cycles[-1].is_salary_released, 0)
		salary_slip = get_salary_slip_details(payroll_entry.name, self.employee1)
		self.assertEqual(salary_slip.status, "Withheld")
		payroll_employee = self._get_payroll_employee_row(payroll_entry)
		self.assertEqual(payroll_employee.is_salary_withheld, 1)

	def test_bimonthly_withholding_cycles(self):
		withholding = frappe.new_doc("Salary Withholding")
		withholding.update(
			{
				"employee": self.employee1,
				"from_date": MONTH_1_START,
				"payroll_frequency": "Bimonthly",
				"number_of_withholding_cycles": 2,
			}
		)
		withholding.set_withholding_cycles_and_to_date()

		self.assertEqual(
			[(cycle.from_date, cycle.to_date) for cycle in withholding.cycles],
			[(MONTH_1_START, getdate("2024-01-15")), (getdate("2024-01-16"), MONTH_1_END)],
		)
		self.assertEqual(withholding.to_date, MONTH_1_END)

	def test_release_withheld_salaries_once_per_payroll(self):
		withholding = create_salary_withholding(self.employee1, MONTH_1_START, 2)
		withholding.submit()
		payroll_entries = [self._make_payroll_entry(cycle.from_date) for cycle in withholding.cycles]
		for payroll_entry in payroll_entries:
			self.assertEqual(self._get_payroll_employee_row(payroll_entry).is_salary_withheld, 1)

		release_entry = payroll_entries[0].make_bank_entry(for_withheld_salaries=1)
		self.assertRaises(frappe.ValidationError, payroll_entries[0].make_bank_entry, for_withheld_salaries=1)

		self._submit_bank_entry(release_entry)
		self.assertEqual(self._get_payroll_employee_row(payroll_entries[0]).is_salary_withheld, 0)
		self.assertEqual(self._get_payroll_employee_row(payroll_entries[1]).is_salary_withheld, 1)

		release_entry.cancel()
		self.assertEqual(self._get_payroll_employee_row(payroll_entries[0]).is_salary_withheld, 1)
		self.assertEqual(self._get_payroll_employee_row(payroll_entries[1]).is_salary_withheld, 1)

		release_entry = payroll_entries[0].make_bank_entry(for_withheld_salaries=1)
		self.assertTrue(release_entry)

	def test_release_when_all_salaries_withheld(self):
		department = create_department("Salary Withholding Test")
		frappe.db.set_value("Employee", self.employee1, "department", department)
		create_salary_withholding(self.employee1, MONTH_1_START, 1).submit()

		dates = get_start_end_dates("Monthly", MONTH_1_START)
		payroll_entry = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=self.company.default_payroll_payable_account,
			currency=self.company.default_currency,
			company=self.company.name,
			cost_center="Main - _TC",
			department=department,
		)
		self.assertEqual([row.is_salary_withheld for row in payroll_entry.employees], [1])

		# the bank entry for salaries skips withheld ones, so none is made
		self.assertIsNone(payroll_entry.make_bank_entry())
		bank_entries = payroll_entry.has_bank_entries()
		self.assertFalse(bank_entries["has_bank_entries"])
		self.assertTrue(bank_entries["all_salaries_withheld"])

		# withheld salaries can still be released without it
		release_entry = payroll_entry.make_bank_entry(for_withheld_salaries=1)
		self._submit_bank_entry(release_entry)
		self.assertEqual(self._get_payroll_employee_row(payroll_entry).is_salary_withheld, 0)
		self.assertFalse(payroll_entry.has_bank_entries()["all_salaries_withheld"])

	def test_withholding_cycles_not_aligned_to_payroll_period(self):
		withholding = create_salary_withholding(self.employee1, add_days(MONTH_1_START, 9), 2)
		withholding.submit()

		slips = [
			get_salary_slip_details(self._make_payroll_entry(date).name, self.employee1)
			for date in (MONTH_1_START, MONTH_2_START, add_months(MONTH_2_START, 1))
		]

		self.assertEqual(slips[0].salary_withholding_cycle, withholding.cycles[0].name)
		self.assertEqual(slips[1].salary_withholding_cycle, withholding.cycles[1].name)
		self.assertEqual(slips[0].status, "Withheld")
		self.assertEqual(slips[1].status, "Withheld")
		self.assertFalse(slips[2].salary_withholding_cycle)
		self.assertNotEqual(slips[2].status, "Withheld")

	def _make_payroll_entry(self, date: str | None = None):
		dates = get_start_end_dates("Monthly", date or MONTH_1_START)

		return make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=self.company.default_payroll_payable_account,
			currency=self.company.default_currency,
			company=self.company.name,
			cost_center="Main - _TC",
		)

	def _submit_bank_entry(self, bank_entry: dict):
		bank_entry.cheque_no = "123456"
		bank_entry.cheque_date = MONTH_1_START
		bank_entry.submit()

	def _get_payroll_employee_row(self, payroll_entry: dict) -> dict | None:
		payroll_entry.reload()
		return next(employee for employee in payroll_entry.employees if employee.employee == self.employee1)

	def test_status_on_discard(self):
		salary_withholding = create_salary_withholding(self.employee1, getdate())
		salary_withholding.discard()
		salary_withholding.reload()
		self.assertEqual(salary_withholding.status, "Cancelled")


def create_salary_withholding(employee: str, from_date: str, number_of_withholding_cycles: int = 0):
	doc = frappe.new_doc("Salary Withholding")
	doc.update(
		{
			"employee": employee,
			"from_date": from_date,
			"number_of_withholding_cycles": number_of_withholding_cycles,
		}
	)
	doc.insert()

	return doc


def get_salary_slip_details(payroll_entry: str, employee: str) -> dict:
	return frappe.db.get_value(
		"Salary Slip",
		{"payroll_entry": payroll_entry, "employee": employee},
		["status", "salary_withholding", "salary_withholding_cycle"],
		as_dict=1,
	)
