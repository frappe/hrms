import frappe
from frappe.utils import nowdate

from erpnext.accounts.doctype.account.test_account import create_account
from erpnext.setup.doctype.employee.test_employee import make_employee
from erpnext.tests.utils import ERPNextTestSuite

from hrms.overrides.employee_payment_entry import get_payment_reference_details


class TestEmployeePaymentEntry(ERPNextTestSuite):
	def test_journal_entry_reference_details_filtered_by_account(self):
		employee = make_employee("test_pe_reference_details@example.com", company="_Test Company")
		advance_account = create_account(
			account_name="Advance to Employee",
			account_type="Receivable",
			parent_account="Accounts Receivable - _TC",
			company="_Test Company",
		)
		payable_account = "Creditors - _TC"
		journal = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"company": "_Test Company",
				"posting_date": nowdate(),
				"accounts": [
					{
						"account": advance_account,
						"party_type": "Employee",
						"party": employee,
						"debit_in_account_currency": 20000,
						"cost_center": "_Test Cost Center - _TC",
					},
					{
						"account": "Cost of Goods Sold - _TC",
						"debit_in_account_currency": 25000,
						"cost_center": "_Test Cost Center - _TC",
					},
					{
						"account": payable_account,
						"party_type": "Employee",
						"party": employee,
						"credit_in_account_currency": 45000,
						"cost_center": "_Test Cost Center - _TC",
					},
				],
			}
		).submit()

		details = get_payment_reference_details(
			"Journal Entry", journal.name, "INR", "Employee", employee, payable_account
		)
		self.assertEqual(details.outstanding_amount, 45000)
		self.assertEqual(details.total_amount, 45000)

		unfiltered = get_payment_reference_details("Journal Entry", journal.name, "INR", "Employee", employee)
		self.assertEqual(unfiltered.outstanding_amount, 65000)
