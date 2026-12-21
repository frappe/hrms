import frappe
from frappe.utils import getdate

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.payroll.doctype.employee_tax_exemption_declaration.test_employee_tax_exemption_declaration import (
	create_payroll_period,
)
from hrms.payroll.doctype.salary_slip.test_salary_slip import (
	create_salary_slips_for_payroll_period,
)
from hrms.payroll.doctype.salary_structure.test_salary_structure import make_salary_structure
from hrms.payroll.report.income_tax_deductions.income_tax_deductions import execute
from hrms.tests.utils import HRMSTestSuite, make_company_restricted_user


class TestIncomeTaxDeductions(HRMSTestSuite):
	def setUp(self):
		self.create_records()

	def create_records(self):
		self.employee = make_employee(
			"test_tax_deductions@example.com",
			company="_Test Company",
			date_of_joining=getdate("01-10-2021"),
		)

		self.payroll_period = create_payroll_period(name="_Test Payroll Period 1", company="_Test Company")
		frappe.db.set_single_value("Payroll Settings", "consider_unmarked_attendance_as", "Present")
		salary_structure = make_salary_structure(
			"Monthly Salary Structure Test Income Tax Deduction",
			"Monthly",
			employee=self.employee,
			company="_Test Company",
			currency="INR",
			payroll_period=self.payroll_period,
			test_tax=True,
		)

		create_salary_slips_for_payroll_period(
			self.employee, salary_structure.name, self.payroll_period, num=1
		)

	def test_report(self):
		filters = frappe._dict({"company": "_Test Company"})

		result = execute(filters)
		posting_date = frappe.db.get_value("Salary Slip", {"employee": self.employee}, "posting_date")
		expected_data = {
			"employee": self.employee,
			"employee_name": "test_tax_deductions@example.com",
			"it_comp": "TDS",
			"posting_date": posting_date,
			"it_amount": 7732.0,
			"gross_pay": 78000.0,
			"pan_number": None,
		}

		self.assertEqual(result[1][0], expected_data)

	def test_report_shows_only_permitted_salary_slips(self):
		filters = frappe._dict({"company": "_Test Company"})
		user = make_company_restricted_user(
			"test_tax_deductions_hr@example.com", "_Test Company with perpetual inventory", "HR User"
		)

		with self.set_user(user):
			self.assertEqual(execute(filters)[1], [])

		self.assertTrue(execute(filters)[1])
