import frappe

from hrms.payroll.doctype.payroll_entry import test_payroll_entry
from hrms.payroll.report.bank_remittance.bank_remittance import get_payroll_entries, get_salary_slips
from hrms.tests.utils import HRMSTestSuite, make_company_restricted_user


class TestBankRemittance(HRMSTestSuite):
	def setUp(self):
		test_payroll_entry.TestPayrollEntry.setUp(self)

	def test_report_shows_only_permitted_payroll(self):
		bank_account = frappe.get_value(
			"Account", {"account_type": "Bank", "company": "_Test Company", "is_group": 0}, "name"
		)
		payroll_entry = test_payroll_entry.make_payroll_entry_for_manual_submission()
		payroll_entry.db_set("payment_account", bank_account)
		filters = frappe._dict(company="_Test Company")

		entries = get_payroll_entries([bank_account], filters)
		self.assertIn(payroll_entry.name, [entry.name for entry in entries])
		self.assertTrue(get_salary_slips(entries))

		user = make_company_restricted_user(
			"test_bank_remittance_hr@example.com", "_Test Company with perpetual inventory", "HR Manager"
		)
		with self.set_user(user):
			self.assertEqual(get_payroll_entries([bank_account], filters), [])
			self.assertEqual(get_salary_slips(entries), [])
