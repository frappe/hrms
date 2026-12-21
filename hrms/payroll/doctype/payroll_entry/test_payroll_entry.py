# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

from unittest.mock import patch

from dateutil.relativedelta import relativedelta

import frappe
from frappe.query_builder.functions import Coalesce, Sum
from frappe.utils import add_days, add_months, cstr, date_diff, flt, get_first_day, get_last_day

import erpnext
from erpnext.accounts.utils import get_fiscal_year, getdate, nowdate
from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.employee_advance.employee_advance import (
	create_return_through_additional_salary,
)
from hrms.payroll.doctype.payroll_entry.payroll_entry import (
	PayrollEntry,
	employee_query,
	get_end_date,
	get_payroll_entries_for_jv,
	get_start_end_dates,
	set_match_conditions,
)
from hrms.payroll.doctype.salary_component.test_salary_component import create_salary_component
from hrms.payroll.doctype.salary_slip.salary_slip_loan_utils import if_lending_app_installed
from hrms.payroll.doctype.salary_slip.test_salary_slip import (
	create_account,
	make_deduction_salary_component,
	make_earning_salary_component,
	mark_attendance,
	set_salary_component_account,
)
from hrms.payroll.doctype.salary_structure.test_salary_structure import (
	create_salary_structure_assignment,
	make_salary_structure,
)
from hrms.tests.test_utils import create_department
from hrms.tests.utils import HRMSTestSuite, make_user
from hrms.utils import get_date_range


class TestPayrollEntry(HRMSTestSuite):
	def setUp(self):
		make_earning_salary_component(setup=True, company_list=["_Test Company"])
		make_deduction_salary_component(setup=True, test_tax=False, company_list=["_Test Company"])

		frappe.db.set_value("Company", "_Test Company", "default_holiday_list", "_Test Holiday List")
		frappe.db.set_single_value("Payroll Settings", "email_salary_slip_to_employee", 0)
		frappe.db.set_value("Account", "Employee Advances - _TC", "account_type", "Receivable")
		# set default payable account
		default_account = frappe.db.get_value("Company", "_Test Company", "default_payroll_payable_account")
		if not default_account or default_account != "_Test Payroll Payable - _TC":
			create_account(
				account_name="_Test Payroll Payable",
				company="_Test Company",
				parent_account="Current Liabilities - _TC",
				account_type="Payable",
			)
			frappe.db.set_value(
				"Company", "_Test Company", "default_payroll_payable_account", "_Test Payroll Payable - _TC"
			)

		payroll_account = frappe.get_doc("Account", "_Test Payroll Payable - _TC")
		if payroll_account and payroll_account.account_type != "Payable":
			frappe.db.set_value("Account", "_Test Payroll Payable - _TC", "account_type", "Payable")

		if "lending" in frappe.get_installed_apps():
			frappe.db.set_value("Company", "_Test Company", "loan_accrual_frequency", "Monthly")

	def test_payroll_entry(self):
		company = frappe.get_doc("Company", "_Test Company")
		employee = frappe.db.get_value("Employee", {"company": "_Test Company"})
		setup_salary_structure(employee, company)

		dates = get_start_end_dates("Monthly", nowdate())
		make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company.default_payroll_payable_account,
			currency=company.default_currency,
			company=company.name,
			cost_center="Main - _TC",
		)

	def test_multi_currency_payroll_entry(self):
		company = frappe.get_doc("Company", "_Test Company")
		create_department("Accounts")
		employee = make_employee(
			"test_muti_currency_employee@payroll.com", company=company.name, department="Accounts - _TC"
		)
		salary_structure = "_Test Multi Currency Salary Structure"
		setup_salary_structure(employee, company, "USD", salary_structure)

		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company.default_payroll_payable_account,
			currency="USD",
			exchange_rate=70,
			company=company.name,
			cost_center="Main - _TC",
		)
		payroll_entry.make_bank_entry()

		salary_slip = frappe.db.get_value("Salary Slip", {"payroll_entry": payroll_entry.name}, "name")
		salary_slip = frappe.get_doc("Salary Slip", salary_slip)

		payroll_entry.reload()
		payroll_je = salary_slip.journal_entry
		if payroll_je:
			payroll_je_doc = frappe.get_doc("Journal Entry", payroll_je)
			self.assertEqual(salary_slip.base_gross_pay, payroll_je_doc.total_debit)
			self.assertEqual(salary_slip.base_gross_pay, payroll_je_doc.total_credit)

		je = frappe.qb.DocType("Journal Entry")
		jea = frappe.qb.DocType("Journal Entry Account")
		payment_entry = (
			frappe.qb.from_(je)
			.from_(jea)
			.select(
				Coalesce(Sum(je.total_debit), 0).as_("total_debit"),
				Coalesce(Sum(je.total_credit), 0).as_("total_credit"),
			)
			.where(je.name == jea.parent)
			.where((je.voucher_type == "Bank Entry") | (je.voucher_type == "Cash Entry"))
			.where(jea.reference_name == payroll_entry.name)
		).run(as_dict=1)
		self.assertEqual(salary_slip.base_net_pay, payment_entry[0].total_debit)
		self.assertEqual(salary_slip.base_net_pay, payment_entry[0].total_credit)

	@HRMSTestSuite.change_settings(
		"Payroll Settings", {"process_payroll_accounting_entry_based_on_employee": 0}
	)
	def test_payroll_entry_with_employee_cost_center(self):
		department = create_department("Cost Center Test")

		employee1 = make_employee(
			"test_emp1@example.com",
			payroll_cost_center="_Test Cost Center - _TC",
			department=department,
			company="_Test Company",
		)
		employee2 = make_employee("test_emp2@example.com", department=department, company="_Test Company")

		create_assignments_with_cost_centers(employee1, employee2)

		dates = get_start_end_dates("Monthly", nowdate())
		pe = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account="_Test Payroll Payable - _TC",
			currency="INR",
			department=department,
			company="_Test Company",
			payment_account="Cash - _TC",
			cost_center="Main - _TC",
		)
		je = frappe.db.get_value("Salary Slip", {"payroll_entry": pe.name}, "journal_entry")
		jea = frappe.qb.DocType("Journal Entry Account")
		je_entries = (
			frappe.qb.from_(jea)
			.select(jea.account, jea.cost_center, jea.debit, jea.credit)
			.where(jea.parent == je)
			.orderby(jea.account)
			.orderby(jea.cost_center)
		).run()
		expected_je = (
			("_Test Payroll Payable - _TC", "Main - _TC", 0.0, 155600.0),
			("Salary - _TC", "_Test Cost Center - _TC", 124800.0, 0.0),
			("Salary - _TC", "_Test Cost Center 2 - _TC", 31200.0, 0.0),
			("Salary Deductions - _TC", "_Test Cost Center - _TC", 0.0, 320.0),
			("Salary Deductions - _TC", "_Test Cost Center 2 - _TC", 0.0, 80.0),
		)

		self.assertEqual(je_entries, expected_je)

	@HRMSTestSuite.change_settings(
		"Payroll Settings", {"process_payroll_accounting_entry_based_on_employee": 0}
	)
	def test_employee_cost_center_breakup(self):
		"""Test only the latest salary structure assignment is considered for cost center breakup"""
		COMPANY = "_Test Company"
		COST_CENTERS = {"_Test Cost Center - _TC": 60, "_Test Cost Center 2 - _TC": 40}
		department = create_department("Cost Center Test")
		employee = make_employee("test_emp1@example.com", department=department, company=COMPANY)
		salary_structure = make_salary_structure(
			"_Test Salary Structure 2",
			"Monthly",
			employee,
			company=COMPANY,
		)

		# update cost centers in salary structure assignment for employee
		new_assignment = frappe.db.get_value(
			"Salary Structure Assignment",
			{"employee": employee, "salary_structure": salary_structure.name, "docstatus": 1},
			"name",
		)
		new_assignment = frappe.get_doc("Salary Structure Assignment", new_assignment)
		new_assignment.payroll_cost_centers = []
		for cost_center, percentage in COST_CENTERS.items():
			new_assignment.append(
				"payroll_cost_centers", {"cost_center": cost_center, "percentage": percentage}
			)
		new_assignment.save()

		# make an old salary structure assignment to test and ensure old cost center mapping is excluded
		old_assignment = frappe.copy_doc(new_assignment)
		old_assignment.from_date = add_months(new_assignment.from_date, -1)
		old_assignment.payroll_cost_centers = []
		old_assignment.append("payroll_cost_centers", {"cost_center": "Main - _TC", "percentage": 100})
		old_assignment.submit()

		dates = get_start_end_dates("Monthly", nowdate())
		pe = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account="_Test Payroll Payable - _TC",
			currency="INR",
			department=department,
			company="_Test Company",
			payment_account="Cash - _TC",
			cost_center="Main - _TC",
		)

		# only new cost center breakup is considered
		cost_centers = pe.get_payroll_cost_centers_for_employee(employee, "_Test Salary Structure 2")
		self.assertEqual(cost_centers, COST_CENTERS)

	def test_get_end_date(self):
		self.assertEqual(get_end_date("2017-01-01", "monthly"), {"end_date": "2017-01-31"})
		self.assertEqual(get_end_date("2017-02-01", "monthly"), {"end_date": "2017-02-28"})
		self.assertEqual(get_end_date("2017-02-01", "fortnightly"), {"end_date": "2017-02-14"})
		self.assertEqual(get_end_date("2017-02-01", "bimonthly"), {"end_date": ""})
		self.assertEqual(get_end_date("2017-01-01", "bimonthly"), {"end_date": ""})
		self.assertEqual(get_end_date("2020-02-15", "bimonthly"), {"end_date": ""})
		self.assertEqual(get_end_date("2017-02-15", "monthly"), {"end_date": "2017-03-14"})
		self.assertEqual(get_end_date("2017-02-15", "daily"), {"end_date": "2017-02-15"})

	def test_get_payroll_entries_for_jv_filters_docstatus(self):
		from hrms.payroll.doctype.payroll_entry.payroll_entry import get_payroll_entries_for_jv

		draft_pe = frappe.new_doc("Payroll Entry")
		draft_pe.company = "_Test Company"
		draft_pe.currency = "INR"
		draft_pe.payroll_frequency = "Monthly"
		draft_pe.start_date = "2026-07-06"
		draft_pe.end_date = "2026-07-31"
		draft_pe.flags.ignore_mandatory = True
		draft_pe.insert(ignore_permissions=True)

		res = get_payroll_entries_for_jv("Payroll Entry", "%", "name", 0, 100, {})
		entry_names = [d[0] for d in res]
		self.assertNotIn(draft_pe.name, entry_names)

	@if_lending_app_installed
	@HRMSTestSuite.change_settings(
		"Payroll Settings", {"process_payroll_accounting_entry_based_on_employee": 1}
	)
	def test_loan_with_settings_enabled(self):
		from lending.tests.test_utils import make_loan_disbursement_entry

		frappe.db.delete("Loan")

		[applicant, branch, currency, payroll_payable_account] = setup_lending()
		loan = create_loan_for_employee(applicant)
		dates = frappe._dict({"start_date": add_months(getdate(), -1), "end_date": getdate()})

		make_loan_disbursement_entry(
			loan.name,
			loan.loan_amount,
			disbursement_date=dates.start_date,
			repayment_start_date=dates.end_date,
		)
		make_payroll_entry(
			company="_Test Company",
			start_date=dates.start_date,
			payable_account=payroll_payable_account,
			currency=currency,
			end_date=dates.end_date,
			branch=branch,
			cost_center="Main - _TC",
			payment_account="Cash - _TC",
		)

		name = frappe.db.get_value(
			"Salary Slip", {"posting_date": dates.end_date, "employee": applicant}, "name"
		)

		salary_slip = frappe.get_doc("Salary Slip", name)
		for row in salary_slip.loans:
			if row.loan == loan.name:
				interest_amount = flt(
					(280000) * 8.4 / 100 * (date_diff(dates.end_date, dates.start_date)) / 365, 2
				)
				self.assertEqual(row.interest_amount, interest_amount)
				self.assertEqual(row.total_payment, interest_amount + row.principal_amount)

		[party_type, party] = get_repayment_party_type(loan.name)

		self.assertEqual(party_type, "Employee")
		self.assertEqual(party, applicant)

	@if_lending_app_installed
	@HRMSTestSuite.change_settings(
		"Payroll Settings", {"process_payroll_accounting_entry_based_on_employee": 0}
	)
	def test_loan_with_settings_disabled(self):
		from lending.tests.test_utils import make_loan_disbursement_entry

		frappe.db.delete("Loan")

		[applicant, branch, currency, payroll_payable_account] = setup_lending()
		loan = create_loan_for_employee(applicant)
		dates = frappe._dict({"start_date": add_months(getdate(), -1), "end_date": getdate()})

		make_loan_disbursement_entry(
			loan.name,
			loan.loan_amount,
			disbursement_date=dates.start_date,
			repayment_start_date=dates.end_date,
		)
		make_payroll_entry(
			company="_Test Company",
			start_date=dates.start_date,
			payable_account=payroll_payable_account,
			currency=currency,
			end_date=dates.end_date,
			branch=branch,
			cost_center="Main - _TC",
			payment_account="Cash - _TC",
		)

		[party_type, party] = get_repayment_party_type(loan.name)

		self.assertEqual(cstr(party_type), "")
		self.assertEqual(cstr(party), "")

	def test_salary_slip_operation_queueing(self):
		company = "_Test Company"
		company_doc = frappe.get_doc("Company", company)
		employee = make_employee("test_employee@payroll.com", company=company)
		setup_salary_structure(employee, company_doc)

		# enqueue salary slip creation via payroll entry
		# Payroll Entry status should change to Queued
		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = get_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company_doc.default_payroll_payable_account,
			currency=company_doc.default_currency,
			company=company_doc.name,
			cost_center="Main - _TC",
		)
		frappe.flags.enqueue_payroll_entry = True
		payroll_entry.submit()
		payroll_entry.reload()

		self.assertEqual(payroll_entry.status, "Queued")
		frappe.flags.enqueue_payroll_entry = False

	def test_salary_slip_operation_failure(self):
		company = "_Test Company"
		company_doc = frappe.get_doc("Company", company)
		employee = make_employee("test_employee@payroll.com", company=company)

		salary_structure = make_salary_structure(
			"_Test Salary Structure",
			"Monthly",
			employee,
			company=company,
			currency=company_doc.default_currency,
		)

		# reset account in component to test submission failure
		component = frappe.get_doc("Salary Component", salary_structure.earnings[0].salary_component)
		component.accounts = []
		component.save()

		# salary slip submission via payroll entry
		# Payroll Entry status should change to Failed because of the missing account setup
		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = get_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company_doc.default_payroll_payable_account,
			currency=company_doc.default_currency,
			company=company_doc.name,
			cost_center="Main - _TC",
		)

		# set employee as Inactive to check creation failure
		frappe.db.set_value("Employee", employee, "status", "Inactive")
		payroll_entry.submit()
		payroll_entry.reload()
		self.assertEqual(payroll_entry.status, "Failed")
		self.assertIsNotNone(payroll_entry.error_message)

		frappe.db.set_value("Employee", employee, "status", "Active")

		payroll_entry.create_salary_slips()
		payroll_entry.submit()
		payroll_entry.submit_salary_slips()
		payroll_entry.reload()
		self.assertEqual(payroll_entry.status, "Failed")
		self.assertIsNotNone(payroll_entry.error_message)

		# set accounts
		for data in frappe.get_all("Salary Component", pluck="name"):
			set_salary_component_account(data, company_list=[company])

		# Payroll Entry successful, status should change to Submitted

		payroll_entry.create_salary_slips()
		payroll_entry.submit()
		payroll_entry.submit_salary_slips()
		payroll_entry.reload()

		self.assertEqual(payroll_entry.status, "Submitted")
		self.assertEqual(payroll_entry.error_message, "")

	def test_salary_slip_that_fails_to_submit_stays_draft(self):
		company = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("test_submitted_slip@payroll.com", company=company.name)
		failing_employee = make_employee("test_failed_slip@payroll.com", company=company.name)
		setup_salary_structure(employee, company)
		setup_salary_structure(failing_employee, company)

		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = get_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company.default_payroll_payable_account,
			currency=company.default_currency,
			company=company.name,
			cost_center="Main - _TC",
		)
		payroll_entry.submit()

		def reject_loan_repayment(salary_slip):
			if salary_slip.employee == failing_employee:
				raise frappe.ValidationError

		with patch(
			"hrms.payroll.doctype.salary_slip.salary_slip.make_loan_repayment_entry",
			side_effect=reject_loan_repayment,
		):
			payroll_entry.submit_salary_slips()

		docstatus_by_employee = dict(
			frappe.get_all(
				"Salary Slip", {"payroll_entry": payroll_entry.name}, ["employee", "docstatus"], as_list=True
			)
		)
		self.assertEqual(docstatus_by_employee[failing_employee], 0)
		self.assertEqual(docstatus_by_employee[employee], 1)

	def test_payroll_entry_cancellation(self):
		company_doc = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("test_employee@payroll.com", company=company_doc.name)

		setup_salary_structure(employee, company_doc)
		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company_doc.default_payroll_payable_account,
			currency=company_doc.default_currency,
			company=company_doc.name,
			cost_center="Main - _TC",
			payment_account="Cash - _TC",
		)
		payroll_entry.make_bank_entry()
		submit_bank_entry(payroll_entry.name)

		salary_slip = frappe.db.get_value("Salary Slip", {"payroll_entry": payroll_entry.name}, "name")
		self.assertIsNotNone(salary_slip)

		# 2 submitted JVs
		journal_entries = get_linked_journal_entries(payroll_entry.name, docstatus=1)
		self.assertEqual(len(journal_entries), 2)

		frappe.flags.enqueue_payroll_entry = True
		payroll_entry.cancel()
		frappe.flags.enqueue_payroll_entry = False
		self.assertEqual(payroll_entry.status, "Cancelled")

		salary_slip = frappe.db.get_value("Salary Slip", {"payroll_entry": payroll_entry.name}, "name")
		self.assertIsNone(salary_slip)

		# 2 cancelled JVs
		journal_entries = get_linked_journal_entries(payroll_entry.name, docstatus=2)
		self.assertEqual(len(journal_entries), 2)

	def test_payroll_entry_cancellation_with_hr_manager(self):
		company_doc = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("test_hr_manager_employee@payroll.com", company=company_doc.name)

		setup_salary_structure(employee, company_doc)
		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company_doc.default_payroll_payable_account,
			currency=company_doc.default_currency,
			company=company_doc.name,
			cost_center="Main - _TC",
			payment_account="Cash - _TC",
		)

		hr_user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "test_hr_manager@payroll.com",
				"first_name": "Test HR Manager",
				"enabled": 1,
			}
		).insert(ignore_if_duplicate=True)
		hr_user.add_roles("HR Manager")
		frappe.set_user(hr_user.name)

		payroll_entry.submit()
		self.assertEqual(payroll_entry.status, "Submitted")

		payroll_entry.cancel()
		self.assertEqual(payroll_entry.status, "Cancelled")

		frappe.set_user("Administrator")

	def test_payroll_entry_status(self):
		company_doc = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("test_employee@payroll.com", company=company_doc.name)

		setup_salary_structure(employee, company_doc)
		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = get_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company_doc.default_payroll_payable_account,
			currency=company_doc.default_currency,
			company=company_doc.name,
			cost_center="Main - _TC",
		)
		payroll_entry.submit()
		self.assertEqual(payroll_entry.status, "Submitted")

		payroll_entry.cancel()
		self.assertEqual(payroll_entry.status, "Cancelled")

	def test_payroll_entry_cancellation_against_cancelled_journal_entry(self):
		company_doc = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("test_pe_cancellation@payroll.com", company=company_doc.name)

		setup_salary_structure(employee, company_doc)
		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company_doc.default_payroll_payable_account,
			currency=company_doc.default_currency,
			company=company_doc.name,
			cost_center="Main - _TC",
			payment_account="Cash - _TC",
		)

		payroll_entry.make_bank_entry()
		submit_bank_entry(payroll_entry.name)

		# cancel the salary slip
		salary_slip = frappe.db.get_value("Salary Slip", {"payroll_entry": payroll_entry.name}, "name")
		salary_slip = frappe.get_doc("Salary Slip", salary_slip)
		salary_slip.cancel()

		# cancel the journal entries
		jvs = get_linked_journal_entries(payroll_entry.name)

		for jv in jvs:
			jv_doc = frappe.get_doc("Journal Entry", jv.parent)
			self.assertEqual(jv_doc.accounts[0].cost_center, payroll_entry.cost_center)
			jv_doc.cancel()

		payroll_entry.cancel()
		self.assertEqual(payroll_entry.status, "Cancelled")

	@HRMSTestSuite.change_settings(
		"Payroll Settings", {"process_payroll_accounting_entry_based_on_employee": 1}
	)
	def test_payroll_accrual_journal_entry_with_employee_tagging(self):
		company_doc = frappe.get_doc("Company", "_Test Company")
		employee = make_employee(
			"test_payroll_accrual_journal_entry_with_employee_tagging@payroll.com", company=company_doc.name
		)

		setup_salary_structure(employee, company_doc)

		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company_doc.default_payroll_payable_account,
			currency=company_doc.default_currency,
			company=company_doc.name,
			cost_center="Main - _TC",
		)

		salary_slip = frappe.db.get_value("Salary Slip", {"payroll_entry": payroll_entry.name}, "name")
		salary_slip = frappe.get_doc("Salary Slip", salary_slip)
		payroll_entry.reload()
		payroll_je = salary_slip.journal_entry

		if payroll_je:
			payroll_je_doc = frappe.get_doc("Journal Entry", payroll_je)
			for account in payroll_je_doc.accounts:
				if account.account == company_doc.default_payroll_payable_account:
					self.assertEqual(account.party_type, "Employee")
					self.assertEqual(account.party, employee)

	@HRMSTestSuite.change_settings(
		"Payroll Settings", {"process_payroll_accounting_entry_based_on_employee": 0}
	)
	def test_payroll_accrual_journal_entry_without_employee_tagging(self):
		company_doc = frappe.get_doc("Company", "_Test Company")
		employee = make_employee(
			"test_payroll_accrual_journal_entry_without_employee_tagging@payroll.com",
			company=company_doc.name,
		)

		setup_salary_structure(employee, company_doc)

		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company_doc.default_payroll_payable_account,
			currency=company_doc.default_currency,
			company=company_doc.name,
			cost_center="Main - _TC",
		)

		salary_slip = frappe.db.get_value("Salary Slip", {"payroll_entry": payroll_entry.name}, "name")
		salary_slip = frappe.get_doc("Salary Slip", salary_slip)
		payroll_entry.reload()
		payroll_je = salary_slip.journal_entry

		if payroll_je:
			payroll_je_doc = frappe.get_doc("Journal Entry", payroll_je)
			for account in payroll_je_doc.accounts:
				if account.account == company_doc.default_payroll_payable_account:
					self.assertEqual(account.party_type, None)
					self.assertEqual(account.party, None)

	def test_advance_deduction_in_accrual_journal_entry(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			make_employee_advance,
			make_payment_entry,
		)

		company_doc = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("test_employee@payroll.com", company=company_doc.name)

		setup_salary_structure(employee, company_doc)

		# create employee advance
		advance = make_employee_advance(employee, {"repay_unclaimed_amount_from_salary": 1})
		make_payment_entry(advance)
		advance.reload()

		# return advance through additional salary (deduction)
		component = create_salary_component("Advance Salary - Deduction", **{"type": "Deduction"})
		component.append(
			"accounts",
			{"company": company_doc.name, "account": "Employee Advances - _TC"},
		)
		component.save()

		additional_salary = create_return_through_additional_salary(advance)
		additional_salary.salary_component = component.name
		additional_salary.payroll_date = nowdate()
		additional_salary.amount = advance.paid_amount
		additional_salary.submit()

		# payroll entry
		dates = get_start_end_dates("Monthly", nowdate())
		make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company_doc.default_payroll_payable_account,
			currency=company_doc.default_currency,
			company=company_doc.name,
			cost_center="Main - _TC",
		)

		# check advance deduction entry correctly mapped in accrual entry
		deduction_entry = frappe.get_all(
			"Journal Entry Account",
			fields=["account", "party", "debit", "credit"],
			filters={
				"reference_type": "Employee Advance",
				"reference_name": advance.name,
				"is_advance": "Yes",
			},
		)[0]

		expected_entry = {
			"account": advance.advance_account,
			"party": employee,
			"debit": 0.0,
			"credit": advance.paid_amount,
		}

		self.assertEqual(deduction_entry, expected_entry)

	@HRMSTestSuite.change_settings(
		"Payroll Settings", {"process_payroll_accounting_entry_based_on_employee": 1}
	)
	def test_employee_wise_bank_entry_with_cost_centers(self):
		department = create_department("Cost Center Test")
		employee1 = make_employee(
			"test_emp1@example.com",
			payroll_cost_center="_Test Cost Center - _TC",
			department=department,
			company="_Test Company",
		)
		employee2 = make_employee("test_emp2@example.com", department=department, company="_Test Company")

		create_assignments_with_cost_centers(employee1, employee2)

		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account="_Test Payroll Payable - _TC",
			currency="INR",
			department=department,
			company="_Test Company",
			payment_account="Cash - _TC",
			cost_center="Main - _TC",
		)
		payroll_entry.reload()
		payroll_entry.make_bank_entry()

		debit_entries = frappe.db.get_all(
			"Journal Entry Account",
			fields=["party", "account", "cost_center", "debit", "credit"],
			filters={
				"reference_type": "Payroll Entry",
				"reference_name": payroll_entry.name,
				"docstatus": 0,
			},
			order_by="party, cost_center",
		)

		expected_entries = [
			# 100% in a single cost center
			{
				"party": employee1,
				"account": "_Test Payroll Payable - _TC",
				"cost_center": "_Test Cost Center - _TC",
				"debit": 77800.0,
				"credit": 0.0,
			},
			# 60% of 77800.0
			{
				"party": employee2,
				"account": "_Test Payroll Payable - _TC",
				"cost_center": "_Test Cost Center - _TC",
				"debit": 46680.0,
				"credit": 0.0,
			},
			# 40% of 77800.0
			{
				"party": employee2,
				"account": "_Test Payroll Payable - _TC",
				"cost_center": "_Test Cost Center 2 - _TC",
				"debit": 31120.0,
				"credit": 0.0,
			},
		]

		self.assertEqual(debit_entries, expected_entries)

	def test_validate_attendance(self):
		company = frappe.get_doc("Company", "_Test Company")
		employee = frappe.db.get_value("Employee", {"company": "_Test Company"})
		setup_salary_structure(employee, company)

		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = get_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company.default_payroll_payable_account,
			currency=company.default_currency,
			company=company.name,
			cost_center="Main - _TC",
		)

		# case 1: validate unmarked attendance
		payroll_entry.validate_attendance = True
		employees = payroll_entry.get_employees_with_unmarked_attendance()
		self.assertEqual(employees[0]["employee"], employee)

		# case 2: employee should not be flagged for remaining payroll days for a mid-month relieving date
		relieving_date = add_days(payroll_entry.start_date, 15)
		frappe.db.set_value("Employee", employee, "relieving_date", relieving_date)

		for date in get_date_range(payroll_entry.start_date, relieving_date):
			mark_attendance(employee, date, "Present", ignore_validate=True)

		employees = payroll_entry.get_employees_with_unmarked_attendance()
		self.assertFalse(employees)

		# case 3: employee should not flagged for remaining payroll days
		frappe.db.set_value("Employee", employee, "relieving_date", None)

		for date in get_date_range(add_days(relieving_date, 1), payroll_entry.end_date):
			mark_attendance(employee, date, "Present", ignore_validate=True)

		employees = payroll_entry.get_employees_with_unmarked_attendance()
		self.assertFalse(employees)

	def test_validate_attendance_with_holiday_list_assignment(self):
		from hrms.hr.doctype.holiday_list_assignment.test_holiday_list_assignment import (
			create_holiday_list_assignment,
		)
		from hrms.payroll.doctype.salary_slip.test_salary_slip import make_holiday_list

		company = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("test_validate_attendance_hla@payroll.com", company=company.name)
		setup_salary_structure(employee, company)

		dates = get_start_end_dates("Monthly", nowdate())
		weekend_off_list = make_holiday_list(
			"Test Payroll Entry Weekend Off",
			dates.start_date,
			dates.end_date,
			weekly_off_days=["Saturday", "Sunday"],
		)
		create_holiday_list_assignment("Employee", employee, weekend_off_list, from_date=dates.start_date)

		payroll_entry = get_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company.default_payroll_payable_account,
			currency=company.default_currency,
			company=company.name,
			cost_center="Main - _TC",
		)
		payroll_entry.validate_attendance = True

		unmarked = next(
			d for d in payroll_entry.get_employees_with_unmarked_attendance() if d["employee"] == employee
		)
		weekend_days = len(
			[d for d in get_date_range(dates.start_date, dates.end_date) if getdate(d).weekday() >= 5]
		)
		payroll_days = date_diff(dates.end_date, dates.start_date) + 1
		self.assertEqual(unmarked["unmarked_days"], payroll_days - weekend_days)

	@HRMSTestSuite.change_settings(
		"Payroll Settings",
		{
			"payroll_based_on": "Attendance",
			"consider_unmarked_attendance_as": "Absent",
			"include_holidays_in_total_working_days": 1,
			"consider_marked_attendance_on_holidays": 1,
			"process_payroll_accounting_entry_based_on_employee": 1,
		},
	)
	def test_skip_bank_entry_for_employees_with_zero_amount(self):
		company_doc = frappe.get_doc("Company", "_Test Company")
		employee1 = make_employee("test_employee11@payroll.com", company=company_doc.name)
		employee2 = make_employee("test_employee12@payroll.com", company=company_doc.name)

		setup_salary_structure(employee1, company_doc)
		setup_salary_structure(employee2, company_doc)

		dates = get_start_end_dates("Monthly", nowdate())
		for date in get_date_range(dates.start_date, dates.end_date):
			mark_attendance(employee1, date, "Present", ignore_validate=True)

		payroll_entry = get_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company_doc.default_payroll_payable_account,
			currency=company_doc.default_currency,
			company=company_doc.name,
			cost_center="Main - _TC",
		)
		payroll_entry.submit()
		payroll_entry.submit_salary_slips()
		journal_entry = get_linked_journal_entries(payroll_entry.name, docstatus=1)

		self.assertTrue(journal_entry)

	def test_accrual_for_manually_submitted_salary_slips(self):
		payroll_entry = make_payroll_entry_for_manual_submission()
		salary_slips = frappe.get_all("Salary Slip", {"payroll_entry": payroll_entry.name}, pluck="name")
		for salary_slip in salary_slips:
			frappe.get_doc("Salary Slip", salary_slip).submit()

		# all slips are submitted but not accrued, so "Make Bank Entry" should not be shown yet
		payroll_entry.reload()
		payroll_entry.onload()
		self.assertFalse(payroll_entry.get_onload().get("submitted_ss"))

		payroll_entry.submit_salary_slips()
		payroll_entry.reload()
		self.assertEqual(payroll_entry.salary_slips_submitted, 1)
		assert_salary_slips_accrued(self, payroll_entry)

	def test_accrual_for_partially_manually_submitted_salary_slips(self):
		payroll_entry = make_payroll_entry_for_manual_submission()
		salary_slip = frappe.get_all("Salary Slip", {"payroll_entry": payroll_entry.name}, pluck="name")[0]
		frappe.get_doc("Salary Slip", salary_slip).submit()

		payroll_entry.submit_salary_slips()
		assert_salary_slips_accrued(self, payroll_entry)

	def test_bank_entry_without_payment_account(self):
		company_doc = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("test_employee13@payroll.com", company=company_doc.name)
		setup_salary_structure(employee, company_doc)

		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = get_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company_doc.default_payroll_payable_account,
			currency=company_doc.default_currency,
			company=company_doc.name,
			cost_center="Main - _TC",
		)
		payroll_entry.submit()
		payroll_entry.submit_salary_slips()

		payroll_entry.db_set("payment_account", None)
		payroll_entry.reload()

		self.assertRaises(frappe.ValidationError, payroll_entry.make_bank_entry)

	@if_lending_app_installed
	@HRMSTestSuite.change_settings(
		"Payroll Settings", {"process_payroll_accounting_entry_based_on_employee": 0}
	)
	def test_loan_repayment_from_salary(self):
		self.run_test_for_loan_repayment_from_salary()

	@if_lending_app_installed
	@HRMSTestSuite.change_settings(
		"Payroll Settings", {"process_payroll_accounting_entry_based_on_employee": 1}
	)
	def test_loan_repayment_from_salary_with_employee_tagging(self):
		self.run_test_for_loan_repayment_from_salary()

	def run_test_for_loan_repayment_from_salary(self):
		from lending.tests.test_utils import make_loan_disbursement_entry

		frappe.db.delete("Loan")
		applicant, branch, currency, payroll_payable_account = setup_lending()

		loan = create_loan_for_employee(applicant)
		loan_doc = frappe.get_doc("Loan", loan.name)
		loan_doc.repay_from_salary = 1
		loan_doc.save()

		dates = frappe._dict({"start_date": add_months(getdate(), -1), "end_date": getdate()})
		make_loan_disbursement_entry(
			loan.name,
			loan.loan_amount,
			disbursement_date=dates.start_date,
			repayment_start_date=dates.end_date,
		)

		payroll_entry = make_payroll_entry(
			company="_Test Company",
			start_date=dates.start_date,
			payable_account=payroll_payable_account,
			currency=currency,
			end_date=dates.end_date,
			branch=branch,
			cost_center="Main - _TC",
			payment_account="Cash - _TC",
		)

		salary_slip_name = frappe.db.get_value("Salary Slip", {"payroll_entry": payroll_entry.name}, "name")
		salary_slip = frappe.get_doc("Salary Slip", salary_slip_name)
		payroll_entry.reload()

		initial_gross_pay = flt(salary_slip.gross_pay) - flt(salary_slip.total_deduction)
		loan_repayment_amount = flt(salary_slip.total_loan_repayment)
		expected_bank_entry_amount = initial_gross_pay - loan_repayment_amount

		payroll_entry.make_bank_entry()
		submit_bank_entry(payroll_entry.name)

		je = frappe.qb.DocType("Journal Entry")
		jea = frappe.qb.DocType("Journal Entry Account")
		bank_entry = (
			frappe.qb.from_(je)
			.inner_join(jea)
			.on(je.name == jea.parent)
			.select(je.total_debit, je.total_credit)
			.where((je.voucher_type == "Bank Entry") | (je.voucher_type == "Cash Entry"))
			.where(jea.reference_type == "Payroll Entry")
			.where(jea.reference_name == payroll_entry.name)
			.limit(1)
		).run(as_dict=True)

		total_debit = bank_entry[0].get("total_debit", 0)
		total_credit = bank_entry[0].get("total_credit", 0)
		self.assertEqual(total_debit, expected_bank_entry_amount)
		self.assertEqual(total_credit, expected_bank_entry_amount)

	@if_lending_app_installed
	@HRMSTestSuite.change_settings(
		"Payroll Settings", {"process_payroll_accounting_entry_based_on_employee": 0}
	)
	def test_loan_repayment_value_date_for_future_payroll(self):
		from lending.tests.test_utils import create_loan, make_loan_disbursement_entry

		frappe.db.delete("Loan")
		applicant, branch, currency, payroll_payable_account = setup_lending()

		today = getdate()
		payroll_start_date = get_first_day(today)
		payroll_end_date = get_last_day(today)
		loan_posting_date = get_first_day(add_months(today, -1))
		repayment_start_date = add_days(payroll_start_date, 4)

		loan = create_loan(
			applicant,
			"Car Loan",
			280000,
			"Repay Over Number of Periods",
			20,
			applicant_type="Employee",
			posting_date=loan_posting_date,
			repayment_start_date=repayment_start_date,
		)
		loan.repay_from_salary = 1
		loan.submit()

		make_loan_disbursement_entry(
			loan.name,
			loan.loan_amount,
			disbursement_date=loan_posting_date,
			repayment_start_date=repayment_start_date,
		)

		payroll_entry = make_payroll_entry(
			company="_Test Company",
			start_date=payroll_start_date,
			end_date=payroll_end_date,
			payable_account=payroll_payable_account,
			currency=currency,
			branch=branch,
			cost_center="Main - _TC",
			payment_account="Cash - _TC",
		)

		salary_slip_name = frappe.db.get_value(
			"Salary Slip", {"payroll_entry": payroll_entry.name, "employee": applicant}, "name"
		)
		loan_repayment_name = frappe.db.get_value(
			"Salary Slip Loan", {"parent": salary_slip_name}, "loan_repayment_entry"
		)

		lr_value_date, lr_interest_payable = frappe.db.get_value(
			"Loan Repayment", loan_repayment_name, ["value_date", "interest_payable"]
		)

		self.assertEqual(getdate(lr_value_date), payroll_end_date)
		self.assertGreater(flt(lr_interest_payable), 0)

	@HRMSTestSuite.change_settings(
		"Payroll Settings", {"process_payroll_accounting_entry_based_on_employee": 0}
	)
	def test_component_exclusion_from_accounting_entries(self):
		company = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("exclude_component_test@payroll.com", company=company.name)

		# Create Salary Components
		basic = create_salary_component("Basic", **{"type": "Earning"})
		basic.append("accounts", {"company": company.name, "account": "Salary - _TC"})
		basic.save()

		esi = create_salary_component(
			"ESI", **{"type": "Deduction", "do_not_include_in_total": 1, "do_not_include_in_accounts": 1}
		)
		esi.append("accounts", {"company": company.name, "account": "Salary - _TC"})
		esi.save()

		# Create Salary structure with both components
		make_salary_structure(
			"Test Salary Structure",
			"Monthly",
			employee,
			company=company.name,
			other_details={
				"earnings": [{"salary_component": basic.name, "amount": 20000}],
				"deductions": [
					{
						"salary_component": esi.name,
						"amount": 200,
						"do_not_include_in_total": 1,
						"do_not_include_in_accounts": 1,
					}
				],
			},
		)

		# Create Payroll entry
		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company.default_payroll_payable_account,
			currency=company.default_currency,
			company=company.name,
			cost_center="Main - _TC",
		)

		# Get and verify salary slip & jv
		salary_slip = frappe.get_doc("Salary Slip", {"payroll_entry": payroll_entry.name})

		self.assertAlmostEqual(salary_slip.gross_pay, 20000.0, places=2)

		# Deductions table should include ESI
		self.assertTrue(any(row.salary_component == esi.name for row in salary_slip.deductions))

		# verify jv & accounts
		journal_entry = frappe.get_doc("Journal Entry", salary_slip.journal_entry)
		self.assertTrue(journal_entry, "Journal Entry not created")
		self.assertEqual(salary_slip.gross_pay, journal_entry.total_debit)

		accounts = [d.account for d in journal_entry.accounts]
		self.assertIn("Salary - _TC", accounts)
		self.assertIn(company.default_payroll_payable_account, accounts)
		self.assertNotIn("ESIC Payable - _TC", accounts, "ESIC component wrongly included in JE")

	def setup_employer_contribution_component(self):
		create_account("Employer PF Contribution", "_Test Company", "Indirect Expenses - _TC")
		create_account("Employer PF Payable", "_Test Company", "Current Liabilities - _TC")
		expense_account = "Employer PF Contribution - _TC"
		liability_account = "Employer PF Payable - _TC"

		employer_pf = create_salary_component("Test Employer PF", **{"type": "Employer Contribution"})
		employer_pf.accounts = []
		employer_pf.append(
			"accounts",
			{
				"company": "_Test Company",
				"account": expense_account,
				"liability_account": liability_account,
			},
		)
		employer_pf.save()

		return employer_pf, expense_account, liability_account

	@HRMSTestSuite.change_settings(
		"Payroll Settings", {"process_payroll_accounting_entry_based_on_employee": 0}
	)
	def test_employer_contribution_journal_entry(self):
		company = frappe.get_doc("Company", "_Test Company")
		department = create_department("EC JV Test")
		employee = make_employee(
			"employer_contribution_jv@payroll.com", company=company.name, department=department
		)

		employer_pf, expense_account, liability_account = self.setup_employer_contribution_component()

		make_salary_structure(
			"Test Salary Structure Employer Contribution",
			"Monthly",
			employee,
			company=company.name,
			currency=company.default_currency,
			other_details={
				"employer_contributions": [{"salary_component": employer_pf.name, "amount": 5000}]
			},
		)

		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company.default_payroll_payable_account,
			currency=company.default_currency,
			company=company.name,
			cost_center="Main - _TC",
			department=department,
		)

		employer_contribution_je = frappe.db.get_value(
			"Journal Entry Account",
			{"account": liability_account, "reference_name": payroll_entry.name, "docstatus": 1},
			"parent",
		)
		self.assertTrue(employer_contribution_je, "Employer contribution Journal Entry not created")

		je_doc = frappe.get_doc("Journal Entry", employer_contribution_je)
		self.assertEqual(je_doc.total_debit, 5000)
		self.assertEqual(je_doc.total_credit, 5000)

		debit_row = next(d for d in je_doc.accounts if d.account == expense_account)
		self.assertEqual(debit_row.debit, 5000)

		credit_row = next(d for d in je_doc.accounts if d.account == liability_account)
		self.assertEqual(credit_row.credit, 5000)
		self.assertEqual(credit_row.reference_type, "Payroll Entry")
		self.assertFalse(credit_row.party)

		# employer contribution accounts should not leak into the salary accrual JV
		salary_slip = frappe.get_doc("Salary Slip", {"payroll_entry": payroll_entry.name})
		self.assertNotEqual(salary_slip.journal_entry, employer_contribution_je)

		accrual_accounts = [
			d.account for d in frappe.get_doc("Journal Entry", salary_slip.journal_entry).accounts
		]
		self.assertNotIn(expense_account, accrual_accounts)
		self.assertNotIn(liability_account, accrual_accounts)

		# cancelling the payroll entry should cancel the employer contribution JV
		payroll_entry.reload()
		payroll_entry.cancel()
		self.assertEqual(frappe.db.get_value("Journal Entry", employer_contribution_je, "docstatus"), 2)

	@HRMSTestSuite.change_settings(
		"Payroll Settings", {"process_payroll_accounting_entry_based_on_employee": 1}
	)
	def test_employer_contribution_journal_entry_with_employee_tagging(self):
		company = frappe.get_doc("Company", "_Test Company")
		department = create_department("EC Tagging Test")
		emp1 = make_employee("ec_jv_tagging1@payroll.com", company=company.name, department=department)
		emp2 = make_employee("ec_jv_tagging2@payroll.com", company=company.name, department=department)

		employer_pf, expense_account, liability_account = self.setup_employer_contribution_component()

		structure = make_salary_structure(
			"Test Salary Structure EC Tagging",
			"Monthly",
			emp1,
			company=company.name,
			currency=company.default_currency,
			other_details={
				"employer_contributions": [{"salary_component": employer_pf.name, "amount": 5000}]
			},
		)
		create_salary_structure_assignment(
			emp2, structure.name, company=company.name, currency=company.default_currency
		)

		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company.default_payroll_payable_account,
			currency=company.default_currency,
			company=company.name,
			cost_center="Main - _TC",
			department=department,
		)

		credit_rows = frappe.get_all(
			"Journal Entry Account",
			filters={
				"account": liability_account,
				"reference_name": payroll_entry.name,
				"docstatus": 1,
			},
			fields=["parent", "party_type", "party", "credit_in_account_currency"],
		)

		self.assertEqual(len(credit_rows), 2)
		self.assertEqual({row.party for row in credit_rows}, {emp1, emp2})
		for row in credit_rows:
			self.assertEqual(row.party_type, "Employee")
			self.assertEqual(row.credit_in_account_currency, 5000)

		je_doc = frappe.get_doc("Journal Entry", credit_rows[0].parent)
		self.assertEqual(je_doc.total_debit, 10000)
		self.assertEqual(je_doc.total_credit, 10000)

		debit_row = next(d for d in je_doc.accounts if d.account == expense_account)
		self.assertEqual(debit_row.debit, 10000)
		self.assertFalse(debit_row.party)

	def test_employer_contribution_jv_balances_with_cost_center_split_rounding(self):
		company = frappe.get_doc("Company", "_Test Company")
		department = create_department("EC Rounding Test")
		employee = make_employee("ec_jv_rounding@payroll.com", company=company.name, department=department)

		employer_pf, expense_account, liability_account = self.setup_employer_contribution_component()

		structure = make_salary_structure(
			"Test Salary Structure EC Rounding",
			"Monthly",
			employee,
			company=company.name,
			currency=company.default_currency,
			other_details={
				"employer_contributions": [{"salary_component": employer_pf.name, "amount": 0.01}]
			},
		)

		ssa = frappe.db.get_value(
			"Salary Structure Assignment",
			{"employee": employee, "salary_structure": structure.name, "docstatus": 1},
			"name",
		)
		ssa_doc = frappe.get_doc("Salary Structure Assignment", ssa)
		ssa_doc.payroll_cost_centers = []
		ssa_doc.append("payroll_cost_centers", {"cost_center": "_Test Cost Center - _TC", "percentage": 50})
		ssa_doc.append("payroll_cost_centers", {"cost_center": "_Test Cost Center 2 - _TC", "percentage": 50})
		ssa_doc.save()

		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company.default_payroll_payable_account,
			currency=company.default_currency,
			company=company.name,
			cost_center="Main - _TC",
			department=department,
		)

		# 0.005 + 0.005 rounded per row would not equal the 0.01 credit,
		# making the JE unbalanced and failing submission
		employer_contribution_je = frappe.db.get_value(
			"Journal Entry Account",
			{"account": liability_account, "reference_name": payroll_entry.name, "docstatus": 1},
			"parent",
		)
		self.assertTrue(employer_contribution_je, "Employer contribution Journal Entry not created")

		je_doc = frappe.get_doc("Journal Entry", employer_contribution_je)
		self.assertEqual(flt(je_doc.total_debit, 2), 0.01)
		self.assertEqual(flt(je_doc.total_credit, 2), 0.01)

	def test_employee_benefits_accruals_in_salary_slip(self):
		"""Test to verify
		- employee flexible benefits of accrual payout methods are fetched into salary slip
		- employee benefit ledger entries are created for each component
		- accrual earning components are excluded from earnings and added to accrued_benefts instead
		- additional salary for accrual component is included in totals and benefit ledger entries are created
		- unclaimed benefits and benefit type of "Accrue and Payout at end of Payroll Perod" are paid out in final month of payroll period
		"""
		from hrms.payroll.doctype.salary_slip.test_salary_slip import (
			create_salary_slips_for_payroll_period,
			make_payroll_period,
		)

		frappe.db.set_value("Company", "_Test Company", "default_holiday_list", "_Test Holiday List")

		make_payroll_period(company="_Test Company")
		emp = make_employee(
			"test_employee_benefits@salary.com",
			company="_Test Company",
			date_of_joining="2021-01-01",
		)
		payroll_period = frappe.get_last_doc("Payroll Period", filters={"company": "_Test Company"})

		make_salary_structure(
			"Test Benefit Accrual",
			"Monthly",
			company="_Test Company",
			employee=emp,
			payroll_period=payroll_period,
			base=65000,
			include_flexi_benefits=True,
			test_accrual_component=True,
			test_tax=True,
		)

		# Create and submit payroll entry for first month of payroll period
		first_month_start = payroll_period.start_date
		first_month_end = add_months(first_month_start, 1)
		company_doc = frappe.get_doc("Company", "_Test Company")

		payroll_entry = make_payroll_entry(
			start_date=first_month_start,
			end_date=first_month_end,
			payable_account=company_doc.default_payroll_payable_account,
			currency=company_doc.default_currency,
			company="_Test Company",
			cost_center="Main - _TC",
		)
		salary_slip = frappe.get_doc("Salary Slip", {"payroll_entry": payroll_entry.name})

		# Check if employee benefits have been fetched to accrued benefits table
		self.assertTrue(salary_slip.accrued_benefits)
		accrual_payout_methods = [
			"Accrue and payout at end of payroll period",
			"Accrue per cycle, pay only on claim",
		]
		for benefit in salary_slip.accrued_benefits:
			if benefit.salary_component != "Accrued Earnings":
				payout_method = frappe.db.get_value(
					"Salary Component", benefit.salary_component, "payout_method"
				)
				self.assertIn(payout_method, accrual_payout_methods)
			else:
				self.assertEqual(benefit.amount, 1000)

		# Check if employee benefit ledger entries have been created for each component
		for benefit_row in salary_slip.accrued_benefits:
			self.assertTrue(
				frappe.db.exists(
					"Employee Benefit Ledger",
					{"salary_slip": salary_slip.name, "salary_component": benefit_row.salary_component},
				)
			)

		earnings_list = [earning.salary_component for earning in salary_slip.earnings]
		self.assertNotIn(
			"Accrued Earnings", earnings_list
		)  # "Accrued Earnings component should not be in earnings table but in accrued benefits")

		# Check if Employee Benefit Ledger exists for Accrued Earnings Component
		self.assertTrue(
			frappe.db.exists(
				"Employee Benefit Ledger",
				{"salary_slip": salary_slip.name, "salary_component": "Accrued Earnings"},
			)
		)

		# Create additional salary for accrual component for second month of payroll period
		second_month_start = add_months(first_month_start, 1)
		second_month_end = add_months(first_month_start, 2)

		additional_salary = frappe.get_doc(
			{
				"doctype": "Additional Salary",
				"employee": emp,
				"salary_component": "Accrued Earnings",
				"amount": 1000,
				"payroll_date": second_month_end,
				"company": "_Test Company",
				"overwrite_salary_structure_amount": 0,
			}
		)
		additional_salary.insert()
		additional_salary.submit()

		next_month_payroll_entry = make_payroll_entry(
			start_date=second_month_start,
			end_date=second_month_end,
			payable_account=company_doc.default_payroll_payable_account,
			currency=company_doc.default_currency,
			company="_Test Company",
			cost_center="Main - _TC",
		)
		next_salary_slip = frappe.get_doc("Salary Slip", {"payroll_entry": next_month_payroll_entry.name})

		# Payout against accrual component as additional salary is recorded in Employee Benefit Ledger
		self.assertTrue(
			frappe.db.exists(
				"Employee Benefit Ledger",
				{
					"salary_slip": next_salary_slip.name,
					"salary_component": "Accrued Earnings",
					"transaction_type": "Payout",
				},
			)
		)

		frappe.db.delete("Salary Slip", {"employee": emp})
		frappe.db.delete("Employee Benefit Ledger")

		# check if unclaimed benefits and benefit type of "Accrue and Payout at end of Payroll Perod" are paid out in final month of payroll period
		create_salary_slips_for_payroll_period(emp, "Test Benefit Accrual", payroll_period)

		salary_slip = frappe.get_all(
			"Salary Slip", filters={"employee": emp}, order_by="posting_date desc", limit=1, pluck="name"
		)
		salary_slip = frappe.get_doc("Salary Slip", salary_slip[0])
		earnings_components = {earning.salary_component: earning.amount for earning in salary_slip.earnings}

		self.assertEqual(
			earnings_components.get("Internet Reimbursement"),
			12000,
		)
		self.assertEqual(
			earnings_components.get("Mediclaim Allowance"),
			24000,
		)

	def test_status_on_discard(self):
		company = frappe.get_doc("Company", "_Test Company")
		employee = frappe.db.get_value("Employee", {"company": "_Test Company"})
		setup_salary_structure(employee, company)

		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = get_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company.default_payroll_payable_account,
			currency=company.default_currency,
			company=company.name,
			cost_center="Main - _TC",
		)
		payroll_entry.discard()
		payroll_entry.reload()
		self.assertEqual(payroll_entry.status, "Cancelled")

	def test_set_match_conditions_maps_permission_doctype_to_employee_field(self):
		employee = frappe.qb.DocType("Employee")
		query = frappe.qb.from_(employee).select(employee.name)

		with patch(
			"hrms.payroll.doctype.payroll_entry.payroll_entry.get_match_cond",
			return_value=[{"Employee Grade": ["A"], "Unknown Doctype": ["Ignored"]}],
		):
			query = set_match_conditions(query, employee)

		query_sql = query.get_sql()
		self.assertIn("grade", query_sql)
		self.assertIn("'A'", query_sql)
		self.assertNotIn("Employee Grade", query_sql)
		self.assertNotIn("Unknown Doctype", query_sql)

	def _make_department_payroll_entry(self, department, submit=True):
		company = frappe.get_doc("Company", "_Test Company")
		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = get_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company.default_payroll_payable_account,
			currency=company.default_currency,
			company=company.name,
			cost_center="Main - _TC",
			department=department,
		)
		if submit:
			payroll_entry.submit()
		return payroll_entry

	def test_bank_entry_only_pays_accrued_salary_slips(self):
		department = create_department("Unaccrued Slips Test")
		company = frappe.get_doc("Company", "_Test Company")
		employees = [
			make_employee(f"test_unaccrued_slip{i}@payroll.com", company=company.name, department=department)
			for i in range(2)
		]
		for employee in employees:
			setup_salary_structure(employee, company)

		payroll_entry = self._make_department_payroll_entry(department)
		salary_slips = frappe.get_all("Salary Slip", {"payroll_entry": payroll_entry.name}, pluck="name")
		frappe.get_doc("Salary Slip", salary_slips[0]).submit()

		# a slip submitted outside the payroll entry is not accrued yet, so it must not be paid
		self.assertIsNone(payroll_entry.make_bank_entry())

		payroll_entry.submit_salary_slips()
		accrual_entries = {frappe.db.get_value("Salary Slip", slip, "journal_entry") for slip in salary_slips}
		self.assertEqual(len(accrual_entries), 1)
		self.assertTrue(all(accrual_entries))

		accrual_entry = frappe.get_doc("Journal Entry", accrual_entries.pop())
		payable_credit = sum(
			row.credit
			for row in accrual_entry.accounts
			if row.account == company.default_payroll_payable_account
		)
		payroll_entry.reload()
		bank_entry = payroll_entry.make_bank_entry()
		self.assertEqual(bank_entry.total_credit, payable_credit)
		self.assertEqual(bank_entry.total_debit, payable_credit)

	def test_failed_salary_slip_submission_is_rolled_back(self):
		from hrms.payroll.doctype.salary_slip.salary_slip import SalarySlip

		department = create_department("Failed Slip Submission Test")
		company = frappe.get_doc("Company", "_Test Company")
		employees = [
			make_employee(f"test_failed_slip{i}@payroll.com", company=company.name, department=department)
			for i in range(2)
		]
		for employee in employees:
			setup_salary_structure(employee, company)

		payroll_entry = self._make_department_payroll_entry(department)
		failing_slip = frappe.db.get_value(
			"Salary Slip", {"payroll_entry": payroll_entry.name, "employee": employees[1]}
		)
		create_benefits_ledger_entry = SalarySlip.create_benefits_ledger_entry

		def fail_on_submit(salary_slip):
			if salary_slip.name == failing_slip:
				raise frappe.ValidationError("Failed on submit")
			return create_benefits_ledger_entry(salary_slip)

		with patch.object(SalarySlip, "create_benefits_ledger_entry", fail_on_submit):
			payroll_entry.submit_salary_slips()

		self.assertEqual(frappe.db.get_value("Salary Slip", failing_slip, "docstatus"), 0)
		payroll_entry.reload()
		bank_entry = payroll_entry.make_bank_entry()
		self.assertNotIn(employees[1], [row.party for row in bank_entry.accounts])
		self.assertEqual(
			bank_entry.total_credit,
			frappe.db.get_value(
				"Salary Slip", {"payroll_entry": payroll_entry.name, "employee": employees[0]}, "net_pay"
			),
		)

	def test_bank_entry_guards(self):
		department = create_department("Bank Entry Guard Test")
		company = frappe.get_doc("Company", "_Test Company")
		employee = make_employee(
			"test_bank_entry_guard@payroll.com", company=company.name, department=department
		)
		setup_salary_structure(employee, company)

		payroll_entry = self._make_department_payroll_entry(department)
		payroll_entry.submit_salary_slips()
		payroll_entry.reload()
		bank_entry = payroll_entry.make_bank_entry()
		self.assertRaises(frappe.ValidationError, payroll_entry.make_bank_entry)

		bank_entry.cheque_no = "123456"
		bank_entry.cheque_date = nowdate()
		bank_entry.submit()
		self.assertNotIn(
			payroll_entry.name,
			[
				d[0]
				for d in get_payroll_entries_for_jv("Payroll Entry", payroll_entry.name, "name", 0, 20, {})
			],
		)

		bank_entry.cancel()
		self.assertFalse(payroll_entry.has_bank_entries()["has_bank_entries"])
		self.assertIn(
			payroll_entry.name,
			[
				d[0]
				for d in get_payroll_entries_for_jv("Payroll Entry", payroll_entry.name, "name", 0, 20, {})
			],
		)
		self.assertTrue(payroll_entry.make_bank_entry())

	@HRMSTestSuite.change_settings(
		"Payroll Settings", {"process_payroll_accounting_entry_based_on_employee": 1}
	)
	def test_employee_wise_accrual_with_fractional_cost_center_split(self):
		department = create_department("Fractional Cost Center Split Test")
		company = frappe.get_doc("Company", "_Test Company")
		employee = make_employee(
			"test_fractional_split@payroll.com", company=company.name, department=department
		)

		component = "Fractional Fixed Pay"
		if not frappe.db.exists("Salary Component", component):
			frappe.get_doc(
				{
					"doctype": "Salary Component",
					"salary_component": component,
					"salary_component_abbr": "FFP",
					"type": "Earning",
					"depends_on_payment_days": 0,
					"accounts": [{"company": company.name, "account": "Salary - _TC"}],
				}
			).insert()

		structure = make_salary_structure(
			"Test Fractional Cost Center Split",
			"Monthly",
			employee,
			company=company.name,
			currency=company.default_currency,
			earnings=[{"salary_component": component, "abbr": "FFP", "amount": 10000.05}],
			deductions=[],
		)
		ssa = frappe.get_doc(
			"Salary Structure Assignment",
			{"employee": employee, "salary_structure": structure.name, "docstatus": 1},
		)
		ssa.payroll_cost_centers = []
		ssa.append("payroll_cost_centers", {"cost_center": "_Test Cost Center - _TC", "percentage": 50})
		ssa.append("payroll_cost_centers", {"cost_center": "_Test Cost Center 2 - _TC", "percentage": 50})
		ssa.save()

		payroll_entry = self._make_department_payroll_entry(department)
		payroll_entry.submit_salary_slips()
		payroll_entry.reload()
		self.assertNotEqual(payroll_entry.status, "Failed")

		accrual_entry = frappe.db.get_value(
			"Salary Slip", {"payroll_entry": payroll_entry.name}, "journal_entry"
		)
		self.assertEqual(frappe.db.get_value("Journal Entry", accrual_entry, "total_credit"), 10000.05)

		bank_entry = payroll_entry.make_bank_entry()
		self.assertEqual(bank_entry.total_debit, 10000.05)
		self.assertEqual(bank_entry.total_credit, 10000.05)

	def test_get_employees_uses_salary_structure_assignment_in_force(self):
		department = create_department("Current Assignment Test")
		company = frappe.get_doc("Company", "_Test Company")
		dates = get_start_end_dates("Monthly", nowdate())
		monthly_employee = make_employee(
			"test_current_ssa_monthly@payroll.com", company=company.name, department=department
		)
		moved_employee = make_employee(
			"test_current_ssa_weekly@payroll.com", company=company.name, department=department
		)
		for employee in (monthly_employee, moved_employee):
			make_salary_structure(
				"Test Current Assignment Monthly",
				"Monthly",
				employee,
				from_date=add_months(dates.start_date, -2),
				company=company.name,
				currency=company.default_currency,
			)
		make_salary_structure(
			"Test Current Assignment Weekly",
			"Weekly",
			moved_employee,
			from_date=add_months(dates.start_date, -1),
			company=company.name,
			currency=company.default_currency,
		)

		payroll_entry = self._make_department_payroll_entry(department, submit=False)
		self.assertEqual([row.employee for row in payroll_entry.employees], [monthly_employee])

	def test_get_employees_applies_user_permissions(self):
		allowed_department = create_department("Allowed Payroll Department")
		other_department = create_department("Other Payroll Department")
		company = frappe.get_doc("Company", "_Test Company")
		for department in (allowed_department, other_department):
			employee = make_employee(
				f"test_{frappe.scrub(department)}@payroll.com", company=company.name, department=department
			)
			setup_salary_structure(employee, company)

		user = "test_payroll_user_permission@payroll.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "Payroll User"}).insert()
		frappe.get_doc("User", user).add_roles("HR Manager", "HR User", "Accounts User")
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user,
				"allow": "Department",
				"for_value": allowed_department,
			}
		).insert()

		dates = get_start_end_dates("Monthly", nowdate())
		payroll_entry = frappe.get_doc(
			{
				"doctype": "Payroll Entry",
				"company": company.name,
				"start_date": dates.start_date,
				"end_date": dates.end_date,
				"posting_date": nowdate(),
				"payroll_frequency": "Monthly",
				"payroll_payable_account": company.default_payroll_payable_account,
				"currency": company.default_currency,
				"exchange_rate": 1,
				"salary_slip_based_on_timesheet": 0,
			}
		)
		frappe.set_user(user)
		try:
			payroll_entry.fill_employee_details()
		finally:
			frappe.set_user("Administrator")

		departments = {row.department for row in payroll_entry.employees}
		self.assertEqual(departments, {allowed_department})

	def test_employee_query_searches_only_permitted_employee_fields(self):
		company = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("employee_query_search@payroll.com", company=company.name)
		frappe.db.set_value("Employee", employee, "ctc", 424242)
		setup_salary_structure(employee, company)
		dates = get_start_end_dates("Monthly", nowdate())
		filters = {
			"company": company.name,
			"currency": company.default_currency,
			"payroll_frequency": "Monthly",
			"salary_slip_based_on_timesheet": 0,
			"payroll_payable_account": company.default_payroll_payable_account,
			"start_date": dates.start_date,
			"end_date": dates.end_date,
		}

		employees = employee_query("Employee", "employee_query_search", "name", 0, 20, filters)
		self.assertIn(employee, [row[0] for row in employees])
		self.assertEqual(employee_query("Employee", "424242", "ctc", 0, 20, filters), [])

		with self.set_user(make_user("employee_query_outsider@example.com", "Website Manager")):
			self.assertRaises(frappe.PermissionError, employee_query, "Employee", "", "name", 0, 20, filters)


def get_payroll_entry(**args):
	args = frappe._dict(args)

	payroll_entry: PayrollEntry = frappe.new_doc("Payroll Entry")
	payroll_entry.company = args.company or "_Test Company"
	payroll_entry.start_date = args.start_date or "2016-11-01"
	payroll_entry.end_date = args.end_date or "2016-11-30"
	payroll_entry.payment_account = get_payment_account()
	payroll_entry.posting_date = nowdate()
	payroll_entry.payroll_frequency = "Monthly"
	payroll_entry.branch = args.branch or None
	payroll_entry.department = args.department or None
	payroll_entry.payroll_payable_account = args.payable_account
	payroll_entry.currency = args.currency
	payroll_entry.exchange_rate = args.exchange_rate or 1

	if args.cost_center:
		payroll_entry.cost_center = args.cost_center

	if args.payment_account:
		payroll_entry.payment_account = args.payment_account

	payroll_entry.fill_employee_details()
	payroll_entry.insert()

	return payroll_entry


def make_payroll_entry(**args):
	payroll_entry = get_payroll_entry(**args)
	payroll_entry.submit()
	payroll_entry.submit_salary_slips()
	if payroll_entry.get_sal_slip_list(ss_status=1):
		payroll_entry.make_bank_entry()

	return payroll_entry


def make_payroll_entry_for_manual_submission():
	company_doc = frappe.get_doc("Company", "_Test Company")
	department = create_department("Manual Submission Test")
	for email in ("test_manual_ss1@payroll.com", "test_manual_ss2@payroll.com"):
		employee = make_employee(email, company=company_doc.name, department=department)
		setup_salary_structure(employee, company_doc)

	dates = get_start_end_dates("Monthly", nowdate())
	payroll_entry = get_payroll_entry(
		start_date=dates.start_date,
		end_date=dates.end_date,
		payable_account=company_doc.default_payroll_payable_account,
		currency=company_doc.default_currency,
		company=company_doc.name,
		department=department,
		cost_center="Main - _TC",
	)
	payroll_entry.submit()
	return payroll_entry


def assert_salary_slips_accrued(test, payroll_entry):
	salary_slips = frappe.get_all(
		"Salary Slip",
		{"payroll_entry": payroll_entry.name},
		["docstatus", "journal_entry", "net_pay"],
	)
	test.assertEqual(len(salary_slips), 2)
	test.assertTrue(all(slip.docstatus == 1 for slip in salary_slips))

	# every slip should be linked to the same accrual entry
	journal_entries = {slip.journal_entry for slip in salary_slips}
	test.assertEqual(len(journal_entries), 1)
	journal_entry = journal_entries.pop()
	test.assertTrue(journal_entry)

	jea = frappe.qb.DocType("Journal Entry Account")
	payable_credit = (
		frappe.qb.from_(jea)
		.select(Sum(jea.credit))
		.where((jea.parent == journal_entry) & (jea.account == payroll_entry.payroll_payable_account))
	).run()[0][0]
	test.assertEqual(flt(payable_credit, 2), flt(sum(slip.net_pay for slip in salary_slips), 2))


def get_payment_account():
	return frappe.get_value(
		"Account",
		{"account_type": "Cash", "company": "_Test Company" or "_Test Company", "is_group": 0},
		"name",
	)


def setup_salary_structure(employee, company_doc, currency=None, salary_structure=None):
	for data in frappe.get_all("Salary Component", pluck="name"):
		if not frappe.db.get_value(
			"Salary Component Account", {"parent": data, "company": company_doc.name}, "name"
		):
			set_salary_component_account(data)

	return make_salary_structure(
		salary_structure or "_Test Salary Structure",
		"Monthly",
		employee,
		company=company_doc.name,
		currency=(currency or company_doc.default_currency),
	)


def create_assignments_with_cost_centers(employee1, employee2):
	company = frappe.get_doc("Company", "_Test Company")
	setup_salary_structure(employee1, company)
	ss = setup_salary_structure(employee2, company, salary_structure="_Test Salary Structure 2")

	# update cost centers in salary structure assignment for employee2
	ssa = frappe.db.get_value(
		"Salary Structure Assignment",
		{"employee": employee2, "salary_structure": ss.name, "docstatus": 1},
		"name",
	)

	ssa_doc = frappe.get_doc("Salary Structure Assignment", ssa)
	ssa_doc.payroll_cost_centers = []
	ssa_doc.append("payroll_cost_centers", {"cost_center": "_Test Cost Center - _TC", "percentage": 60})
	ssa_doc.append("payroll_cost_centers", {"cost_center": "_Test Cost Center 2 - _TC", "percentage": 40})
	ssa_doc.save()


def setup_lending():
	from lending.tests.test_utils import (
		create_demand_offset_order,
		create_loan_accounts,
		create_loan_product,
		set_loan_settings_in_company,
	)

	create_demand_offset_order(
		"Test EMI Based Standard Loan Demand Offset Order",
		["EMI (Principal + Interest)", "Penalty", "Charges"],
	)

	company = "_Test Company"
	branch = "Test Employee Branch"

	if not frappe.db.exists("Branch", branch):
		frappe.get_doc({"doctype": "Branch", "branch": branch}).insert()

	set_loan_settings_in_company(company)
	applicant = make_employee("test_employee@loan.com", company="_Test Company", branch=branch)
	company_doc = frappe.get_doc("Company", company)

	make_salary_structure(
		"Test Salary Structure for Loan",
		"Monthly",
		employee=applicant,
		from_date=add_months(getdate(), -1),
		company="_Test Company",
		currency=company_doc.default_currency,
	)

	if not frappe.db.exists("Loan Product", "Car Loan"):
		create_loan_accounts()
		create_loan_product(
			"Car Loan",
			"Car Loan",
			500000,
			8.4,
			is_term_loan=1,
			disbursement_account="Disbursement Account - _TC",
			payment_account="Payment Account - _TC",
			loan_account="Loan Account - _TC",
			interest_income_account="Interest Income Account - _TC",
			penalty_income_account="Penalty Income Account - _TC",
			repayment_schedule_type="Monthly as per repayment start date",
			collection_offset_sequence_for_standard_asset="Test EMI Based Standard Loan Demand Offset Order",
			collection_offset_sequence_for_sub_standard_asset="Test EMI Based Standard Loan Demand Offset Order",
		)

	return (
		applicant,
		branch,
		company_doc.default_currency,
		company_doc.default_payroll_payable_account,
	)


def create_loan_for_employee(applicant):
	from lending.tests.test_utils import create_loan

	dates = frappe._dict({"start_date": add_months(getdate(), -1), "end_date": getdate()})

	loan = create_loan(
		applicant,
		"Car Loan",
		280000,
		"Repay Over Number of Periods",
		20,
		applicant_type="Employee",
		posting_date=dates.start_date,
		repayment_start_date=dates.end_date,
	)
	loan.repay_from_salary = 1
	loan.submit()

	return loan


def get_repayment_party_type(loan):
	loan_repayment = frappe.db.get_value(
		"Loan Repayment", {"against_loan": loan}, ["name", "payroll_payable_account"], as_dict=True
	)
	if not loan_repayment:
		return "", ""

	return frappe.db.get_value(
		"GL Entry",
		{
			"voucher_no": loan_repayment.name,
			"account": loan_repayment.payroll_payable_account,
			"is_cancelled": 0,
		},
		["party_type", "party"],
	) or ("", "")


def submit_bank_entry(payroll_entry_id):
	# submit the bank entry journal voucher
	jv = get_linked_journal_entries(payroll_entry_id, docstatus=0)[0].parent

	jv_doc = frappe.get_doc("Journal Entry", jv)
	jv_doc.cheque_no = "123456"
	jv_doc.cheque_date = nowdate()
	jv_doc.submit()


def get_linked_journal_entries(payroll_entry_id, docstatus=None):
	filters = {"reference_type": "Payroll Entry", "reference_name": payroll_entry_id}
	if docstatus is not None:
		filters["docstatus"] = docstatus

	return frappe.get_all(
		"Journal Entry Account",
		filters,
		"parent",
		distinct=True,
	)
