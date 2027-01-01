# Copyright (c) 2017, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe import _dict
from frappe.utils import add_months, flt, get_last_day, nowdate

import erpnext
from erpnext.accounts.default_accounts import (
	EXCHANGE_GAIN_LOSS,
	INVENTORY,
	SERVICE_EXPENSE,
	get_default_account,
	set_default_account,
)
from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.employee_advance.employee_advance import (
	EmployeeAdvanceOverPayment,
	create_return_through_additional_salary,
	get_employee_advance_return,
	get_same_currency_bank_cash_account,
	make_return_entry,
)
from hrms.hr.doctype.expense_claim.expense_claim import get_advances, get_expense_claim
from hrms.hr.doctype.expense_claim.test_expense_claim import (
	get_payable_account,
	make_expense_claim,
)
from hrms.payroll.doctype.payroll_entry.payroll_entry import get_start_end_dates
from hrms.payroll.doctype.payroll_entry.test_payroll_entry import make_payroll_entry, setup_salary_structure
from hrms.payroll.doctype.salary_component.test_salary_component import create_salary_component
from hrms.payroll.doctype.salary_structure.test_salary_structure import make_salary_structure
from hrms.tests.test_utils import create_account
from hrms.tests.utils import HRMSTestSuite, make_user


class TestEmployeeAdvance(HRMSTestSuite):
	def setUp(self):
		frappe.db.delete("Employee Advance")
		self.update_company_in_fiscal_year()
		frappe.db.set_value("Account", "Employee Advances - _TC", "account_type", "Receivable")
		frappe.db.set_value("Account", "_Test Employee Advance - _TC", "account_type", "Receivable")
		frappe.db.set_value("Account", "Payroll Payable - _TC", "account_type", "Payable")
		frappe.db.set_single_value("HR Settings", "expense_approver_mandatory_in_expense_claim", 0)

	def test_paid_amount_and_status(self):
		employee_name = make_employee("_T@employee.advance", "_Test Company")
		advance = make_employee_advance(employee_name)

		journal_entry = manual_journal_entry_for_advance(advance)
		journal_entry.submit()

		advance.reload()

		self.assertEqual(advance.paid_amount, 1000)
		self.assertEqual(advance.status, "Paid")

		# try making over payment
		journal_entry1 = manual_journal_entry_for_advance(advance)
		self.assertRaises(EmployeeAdvanceOverPayment, journal_entry1.submit)

	def test_paid_amount_on_pe_cancellation(self):
		employee_name = make_employee("_T@employee.advance", "_Test Company")
		advance = make_employee_advance(employee_name)
		payment_entry = make_payment_entry(advance)
		advance.reload()

		self.assertEqual(advance.paid_amount, 1000)
		self.assertEqual(advance.status, "Paid")

		payment_entry.cancel()
		advance.reload()

		self.assertEqual(advance.paid_amount, 0)
		self.assertEqual(advance.status, "Unpaid")

		advance.cancel()
		advance.reload()
		self.assertEqual(advance.status, "Cancelled")

	def test_claimed_status(self):
		# CLAIMED Status check, full amount claimed
		payable_account = get_payable_account("_Test Company")
		claim = make_expense_claim(
			payable_account, 1000, 1000, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)

		advance = make_employee_advance(claim.employee)
		make_payment_entry(advance)

		claim = get_advances_for_claim(claim, advance.name)
		claim.save()
		claim.submit()

		advance.reload()
		self.assertEqual(advance.claimed_amount, 1000)
		self.assertEqual(advance.status, "Claimed")

		# advance should not be shown in claims
		advances = get_advances(claim)
		advances = [entry.employee_advance for entry in advances]
		self.assertTrue(advance.name not in advances)

		# cancel claim; status should be Paid
		claim.reload()
		claim.cancel()
		advance.reload()
		self.assertEqual(advance.claimed_amount, 0)
		self.assertEqual(advance.status, "Paid")

	def test_partly_claimed_and_returned_status(self):
		payable_account = get_payable_account("_Test Company")
		claim = make_expense_claim(
			payable_account, 1000, 1000, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)

		advance = make_employee_advance(claim.employee)
		make_payment_entry(advance)

		# PARTLY CLAIMED AND RETURNED status check
		# 500 Claimed, 500 Returned
		claim = make_expense_claim(
			payable_account, 500, 500, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)

		advance = make_employee_advance(claim.employee)
		make_payment_entry(advance)

		claim = get_advances_for_claim(claim, advance.name, amount=500)
		claim.save()
		claim.submit()

		advance.reload()
		self.assertEqual(advance.claimed_amount, 500)
		self.assertEqual(advance.status, "Paid")

		entry = make_return_entry(
			employee=advance.employee,
			company=advance.company,
			employee_advance_name=advance.name,
			return_amount=flt(advance.paid_amount - advance.claimed_amount),
			advance_account=advance.advance_account,
			mode_of_payment=advance.mode_of_payment,
			currency=advance.currency,
		)

		entry = frappe.get_doc(entry)
		entry.insert()
		entry.submit()

		advance.reload()
		self.assertEqual(advance.return_amount, 500)
		self.assertEqual(advance.status, "Partly Claimed and Returned")

		# advance should not be shown in claims
		advances = get_advances(claim)
		advances = [entry.employee_advance for entry in advances]
		self.assertTrue(advance.name not in advances)

		# Cancel return entry; status should change to PAID
		entry.cancel()
		advance.reload()
		self.assertEqual(advance.return_amount, 0)
		self.assertEqual(advance.status, "Paid")

		# advance should be shown in claims
		advances = get_advances(claim)
		advances = [entry.employee_advance for entry in advances]
		self.assertTrue(advance.name in advances)

	def test_additional_salary_based_advance_repayment_flow(self):
		employee_name = make_employee("_T@employee.advance", "_Test Company")
		advance = make_employee_advance(employee_name, {"repay_unclaimed_amount_from_salary": 1})
		make_payment_entry(advance)

		args = {"type": "Deduction"}
		create_salary_component("Advance Salary - Deduction", **args)
		make_salary_structure(
			"Test Additional Salary for Advance Return",
			"Monthly",
			employee=employee_name,
			company="_Test Company",
		)

		# additional salary for 700 first
		advance.reload()
		additional_salary = create_return_through_additional_salary(advance)
		additional_salary.salary_component = "Advance Salary - Deduction"
		additional_salary.payroll_date = nowdate()
		additional_salary.amount = 700
		additional_salary.insert()
		additional_salary.submit()

		# additional salary for remaining 300
		additional_salary = create_return_through_additional_salary(advance)
		additional_salary.salary_component = "Advance Salary - Deduction"
		additional_salary.payroll_date = nowdate()
		additional_salary.amount = 300
		additional_salary.insert()
		additional_salary.submit()

		# Employee Advance should not be updated directly
		advance.reload()
		self.assertEqual(advance.return_amount, 0)
		self.assertEqual(advance.status, "Paid")

		# should not allow scheduling more than available amount
		additional_salary = create_return_through_additional_salary(advance)
		additional_salary.salary_component = "Advance Salary - Deduction"
		additional_salary.payroll_date = nowdate()
		additional_salary.amount = 100

		self.assertRaises(frappe.ValidationError, additional_salary.insert)

	def test_advance_return_on_payroll_submission(self):
		company_doc = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("test_repay_unclaimed_amount@payroll.com", company=company_doc.name)

		advance = make_employee_advance(
			employee,
			{"repay_unclaimed_amount_from_salary": 1},
		)
		make_payment_entry(advance)
		advance.reload()

		payroll_details = create_payroll_for_advance_return(employee, company_doc, advance)
		salary_slip_name = frappe.db.get_value(
			"Salary Slip",
			{
				"payroll_entry": payroll_details.payroll_entry,
				"employee": employee,
			},
			"name",
		)
		self.assertIsNotNone(salary_slip_name)
		salary_slip = frappe.get_doc("Salary Slip", salary_slip_name)

		# Verify advance deduction in salary slip
		deduction_row = next(
			(
				row
				for row in salary_slip.deductions
				if row.salary_component == payroll_details.advance_component
			),
			None,
		)
		self.assertIsNotNone(
			deduction_row,
			"Salary advance deduction not found",
		)
		self.assertEqual(flt(deduction_row.amount), flt(advance.paid_amount))
		self.assertEqual(deduction_row.additional_salary, payroll_details.additional_salary)
		advance.reload()
		self.assertEqual(advance.status, "Returned")

	def test_advance_return_posts_to_advance_account_when_component_account_differs(self):
		company_doc = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("test_advance_component_account@payroll.com", company=company_doc.name)

		advance = make_employee_advance(employee, {"repay_unclaimed_amount_from_salary": 1})
		make_payment_entry(advance)
		advance.reload()

		create_payroll_for_advance_return(employee, company_doc, advance, component_account="Salary - _TC")

		deduction_entry = frappe.get_all(
			"Journal Entry Account",
			fields=["account", "party", "credit"],
			filters={
				"reference_type": "Employee Advance",
				"reference_name": advance.name,
				"is_advance": "Yes",
			},
		)[0]
		self.assertEqual(
			deduction_entry,
			{"account": advance.advance_account, "party": employee, "credit": advance.paid_amount},
		)

		advance.reload()
		self.assertEqual(advance.return_amount, advance.paid_amount)
		self.assertEqual(advance.status, "Returned")

	def test_overlapping_recurring_returns_for_different_advances(self):
		company = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("test_overlapping_advance_returns@payroll.com", company=company.name)

		advance_1 = make_employee_advance(employee, {"repay_unclaimed_amount_from_salary": 1})
		make_payment_entry(advance_1)
		advance_1.reload()
		advance_2 = make_employee_advance(employee, {"repay_unclaimed_amount_from_salary": 1})
		make_payment_entry(advance_2)
		advance_2.reload()

		component = make_advance_deduction_component(company)
		setup_salary_structure(employee, company)

		dates = get_start_end_dates("Monthly", nowdate())
		to_date = get_last_day(add_months(dates.end_date, 2))

		# both advances are recovered through the same component over the same period
		return_1 = make_recurring_advance_return(advance_1, component, 400, dates.start_date, to_date)
		return_1.submit()
		return_2 = make_recurring_advance_return(advance_2, component, 300, dates.start_date, to_date)
		return_2.submit()

		payroll_entry = make_payroll_entry(
			start_date=dates.start_date,
			end_date=dates.end_date,
			payable_account=company.default_payroll_payable_account,
			currency=company.default_currency,
			company=company.name,
			cost_center="Main - _TC",
		)
		salary_slip = frappe.get_doc(
			"Salary Slip", {"payroll_entry": payroll_entry.name, "employee": employee}
		)

		# each return is deducted in its own row
		deductions = {
			row.additional_salary: flt(row.amount)
			for row in salary_slip.deductions
			if row.salary_component == component
		}
		self.assertEqual(deductions, {return_1.name: 400, return_2.name: 300})

		# and booked against its own advance
		self.assertEqual(frappe.db.get_value("Employee Advance", advance_1.name, "return_amount"), 400)
		self.assertEqual(frappe.db.get_value("Employee Advance", advance_2.name, "return_amount"), 300)

	def test_overlapping_recurring_returns_blocked_for_same_advance(self):
		company = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("test_blocked_advance_returns@payroll.com", company=company.name)

		advance_1 = make_employee_advance(employee, {"repay_unclaimed_amount_from_salary": 1})
		make_payment_entry(advance_1)
		advance_1.reload()
		advance_2 = make_employee_advance(employee, {"repay_unclaimed_amount_from_salary": 1})
		make_payment_entry(advance_2)
		advance_2.reload()

		component = make_advance_deduction_component(company)
		setup_salary_structure(employee, company)

		from_date = get_start_end_dates("Monthly", nowdate()).start_date
		to_date = get_last_day(add_months(from_date, 2))

		return_1 = make_recurring_advance_return(advance_1, component, 400, from_date, to_date)
		return_1.submit()

		# a second schedule for the same advance
		duplicate = make_recurring_advance_return(advance_1, component, 100, from_date, to_date)
		self.assertRaisesRegex(frappe.ValidationError, "already exist", duplicate.insert)

		# an existing return that overwrites the structure amount
		return_1.db_set("overwrite_salary_structure_amount", 1)
		overwritten = make_recurring_advance_return(advance_2, component, 100, from_date, to_date)
		self.assertRaisesRegex(frappe.ValidationError, "already exist", overwritten.insert)
		return_1.db_set("overwrite_salary_structure_amount", 0)

		# a deduction of the same component that is not an advance return
		additional_salary = frappe.new_doc("Additional Salary")
		additional_salary.update(
			{
				"employee": employee,
				"company": company.name,
				"currency": company.default_currency,
				"salary_component": component,
				"is_recurring": 1,
				"from_date": from_date,
				"to_date": to_date,
				"amount": 50,
				"overwrite_salary_structure_amount": 0,
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, "already exist", additional_salary.insert)

	def test_advance_return_blocked_for_another_employee(self):
		company = frappe.get_doc("Company", "_Test Company")
		employee = make_employee("test_advance_owner@payroll.com", company=company.name)
		other_employee = make_employee("test_advance_other@payroll.com", company=company.name)

		advance = make_employee_advance(employee, {"repay_unclaimed_amount_from_salary": 1})
		make_payment_entry(advance)
		advance.reload()

		component = make_advance_deduction_component(company)
		setup_salary_structure(other_employee, company)

		# deduct from another employee's salary against this employee's advance
		additional_salary = create_return_through_additional_salary(advance)
		additional_salary.employee = other_employee
		additional_salary.salary_component = component
		additional_salary.payroll_date = nowdate()
		additional_salary.amount = 100

		self.assertRaisesRegex(frappe.ValidationError, "belongs to", additional_salary.insert)

	def test_payment_entry_against_advance(self):
		employee_name = make_employee("_T@employee.advance", "_Test Company")
		advance = make_employee_advance(employee_name)

		pe = make_payment_entry(advance, 700)
		advance.reload()
		self.assertEqual(advance.status, "Partially Paid")
		self.assertEqual(advance.paid_amount, 700)

		pe = make_payment_entry(advance, 300)
		advance.reload()
		self.assertEqual(advance.status, "Paid")
		self.assertEqual(advance.paid_amount, 1000)

		pe.cancel()
		advance.reload()
		self.assertEqual(advance.status, "Partially Paid")
		self.assertEqual(advance.paid_amount, 700)

	def test_expense_claim_against_partially_paid_advance(self):
		employee_name = make_employee("_T@employee.advance", "_Test Company")
		advance = make_employee_advance(employee_name)
		make_payment_entry(advance, 700)
		advance.reload()

		self.assertEqual(advance.status, "Partially Paid")

		currency, cost_center = frappe.db.get_value(
			"Company", "_Test Company", ["default_currency", "cost_center"]
		)
		claim = get_expense_claim(advance.name)  # create claim from employee advance form
		claim.update(
			{
				"payable_account": get_payable_account("_Test Company"),
				"currency": currency,
				"exchange_rate": 1,
				"approval_status": "Approved",
			}
		)
		claim.append(
			"expenses",
			{
				"expense_type": "Travel",
				"default_account": "Travel Expenses - _TC",
				"amount": 1000,
				"sanctioned_amount": 1000,
				"cost_center": cost_center,
			},
		)
		claim.save()
		claim.submit()

		self.assertEqual(len(claim.advances), 1)
		self.assertEqual(claim.advances[0].employee_advance, advance.name)
		self.assertEqual(claim.advances[0].advance_paid, 700)
		self.assertEqual(claim.advances[0].allocated_amount, 700)
		self.assertEqual(claim.total_claimed_amount, 1000)
		self.assertEqual(claim.grand_total, 300)

		advance.reload()
		self.assertEqual(advance.claimed_amount, 700)
		self.assertEqual(advance.status, "Claimed")

	def test_precision(self):
		employee_name = make_employee("_T@employee.advance", "_Test Company")
		advance = make_employee_advance(employee_name)
		make_payment_entry(advance)

		# PARTLY CLAIMED AND RETURNED
		payable_account = get_payable_account("_Test Company")
		claim = make_expense_claim(
			payable_account, 650.35, 619.34, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)

		claim = get_advances_for_claim(claim, advance.name, amount=619.34)
		claim.save()
		claim.submit()

		advance.reload()
		self.assertEqual(advance.status, "Paid")

		entry = make_return_entry(
			employee=advance.employee,
			company=advance.company,
			employee_advance_name=advance.name,
			return_amount=advance.paid_amount - advance.claimed_amount,
			advance_account=advance.advance_account,
			mode_of_payment=advance.mode_of_payment,
			currency=advance.currency,
		)

		entry = frappe.get_doc(entry)
		entry.insert()
		entry.submit()

		advance.reload()
		# precision is respected
		self.assertEqual(advance.return_amount, 380.66)
		self.assertEqual(advance.status, "Partly Claimed and Returned")

	def test_pending_amount(self):
		employee_name = make_employee("_T@employee.advance", "_Test Company")

		advance1 = make_employee_advance(employee_name)
		make_payment_entry(advance1, 500)
		advance1.reload()
		self.assertEqual(advance1.status, "Partially Paid")

		advance2 = make_employee_advance(employee_name)
		# 1000 - 500
		self.assertEqual(advance2.pending_amount, 500)
		make_payment_entry(advance2, 700)

		advance3 = make_employee_advance(employee_name)
		# (1000 - 500) + (1000 - 700)
		self.assertEqual(advance3.pending_amount, 800)

	@HRMSTestSuite.change_settings(
		"HR Settings", {"unlink_payment_on_cancellation_of_employee_advance": True}
	)
	def test_unlink_payment_entries(self):
		employee_name = make_employee("_T@employee.advance", "_Test Company")
		self.assertTrue(frappe.db.exists("Employee", employee_name))

		advance = make_employee_advance(employee_name)
		self.assertTrue(advance)

		advance_payment = make_payment_entry(advance, 1000)
		self.assertTrue(advance_payment)
		self.assertEqual(advance_payment.total_allocated_amount, 1000)

		advance.reload()
		advance.cancel()
		advance_payment.reload()
		self.assertEqual(advance_payment.unallocated_amount, 1000)
		self.assertEqual(advance_payment.references, [])

	def test_employee_advance_when_different_company_currency(self):
		employee = make_employee("test_adv_in_company_currency@example.com", "_Test Company")

		advance_account = create_advance_account("Employee Advance (USD)", "USD")

		advance = make_employee_advance(
			employee, {"currency": "USD", "exchange_rate": 80, "advance_account": advance_account}
		)
		make_payment_entry(advance, 1000)
		advance.reload()

		self.assertEqual(advance.status, "Paid")
		self.assertEqual(advance.paid_amount, 1000)

	def test_employee_advance_when_different_account_currency(self):
		employee = make_employee("test_adv_in_account_currency@example.com", "_Test Company")
		advance_account = create_advance_account("Employee Advance (USD)", "USD")

		frappe.db.set_value("Company", "_Test Company", "default_employee_advance_account", advance_account)
		advance = make_employee_advance(employee, {"currency": "INR", "exchange_rate": 1})
		make_payment_entry(advance, 1000)
		advance.reload()

		self.assertEqual(advance.status, "Paid")
		self.assertEqual(advance.paid_amount, 1000)

	def test_employee_advance_when_different_advance_currency(self):
		employee = make_employee("test_adv_in_advance_currency@example.com", "_Test Company")
		advance = make_employee_advance(
			employee, {"currency": "USD", "exchange_rate": 80}, do_not_submit=True
		)
		self.assertRaises(frappe.ValidationError, advance.save)

	def update_company_in_fiscal_year(self):
		fy_entries = frappe.get_all("Fiscal Year")
		for fy_entry in fy_entries:
			fiscal_year = frappe.get_doc("Fiscal Year", fy_entry.name)
			company_list = [fy_c.company for fy_c in fiscal_year.companies if fy_c.company]
			if "_Test Company" not in company_list:
				fiscal_year.append("companies", {"company": "_Test Company"})
				fiscal_year.save()

	def test_multicurrency_advance(self):
		advance_account = create_advance_account("Employee Advance (USD)", "USD")
		employee = make_employee(
			"test_adv_in_multicurrency@example.com",
			"_Test Company",
			salary_currency="USD",
			employee_advance_account=advance_account,
		)
		advance = make_employee_advance(employee)
		self.assertEqual(advance.status, "Unpaid")

		payment_entry = make_payment_entry(advance, advance.advance_amount)
		advance.reload()
		self.assertEqual(advance.status, "Paid")
		self.assertEqual(payment_entry.received_amount, advance.paid_amount)

		expected_base_paid = flt(
			advance.paid_amount * payment_entry.transaction_exchange_rate,
			advance.precision("base_paid_amount"),
		)
		self.assertEqual(advance.base_paid_amount, expected_base_paid)
		self.assertEqual(payment_entry.paid_amount, expected_base_paid)

	def test_no_exchange_gain_loss_for_same_currency_advance_payment(self):
		from hrms.overrides.employee_payment_entry import get_payment_entry_for_employee

		gain_loss_account = get_default_account("_Test Company", EXCHANGE_GAIN_LOSS)
		set_default_account("_Test Company", EXCHANGE_GAIN_LOSS, None)

		try:
			employee_name = make_employee("_T@employee.advance", "_Test Company")
			advance = make_employee_advance(employee_name)

			# should not raise error even without an exchange gain/loss account set at time of payment
			pe = get_payment_entry_for_employee(advance.doctype, advance.name)

			self.assertEqual(flt(pe.source_exchange_rate), 1.0)
			self.assertEqual(flt(pe.target_exchange_rate), 1.0)
			self.assertFalse(any(d.is_exchange_gain_loss for d in pe.deductions))
		finally:
			set_default_account("_Test Company", EXCHANGE_GAIN_LOSS, gain_loss_account)

	def test_advance_amount_must_be_greater_than_zero(self):
		employee_name = make_employee("Test_zero_amount@employee.advance", "_Test Company")
		advance = make_employee_advance(employee_name, {"advance_amount": 0}, do_not_submit=True)
		self.assertRaises(frappe.ValidationError, advance.insert)

		advance.advance_amount = 1
		advance.insert()
		self.assertEqual(advance.status, "Draft")

	def test_status_on_discard(self):
		employee_name = make_employee("Test_status@employee.advance", "_Test Company")
		advance = make_employee_advance(employee_name, do_not_submit=True)
		advance.insert()
		advance.reload()
		self.assertEqual(advance.status, "Draft")
		advance.discard()
		advance.reload()
		self.assertEqual(advance.status, "Cancelled")

	def test_salary_deduction_excludes_amount_already_returned(self):
		employee_name = make_employee("_T@employee.advance", "_Test Company")
		advance = make_employee_advance(employee_name, {"repay_unclaimed_amount_from_salary": 1})
		make_payment_entry(advance)
		advance.reload()

		entry = frappe.get_doc(
			make_return_entry(
				employee=advance.employee,
				company=advance.company,
				employee_advance_name=advance.name,
				return_amount=400,
				advance_account=advance.advance_account,
				mode_of_payment=advance.mode_of_payment,
				currency=advance.currency,
			)
		)
		entry.insert()
		entry.submit()
		advance.reload()

		create_salary_component("Advance Salary - Deduction", **{"type": "Deduction"})
		make_salary_structure(
			"Test Additional Salary for Advance Return",
			"Monthly",
			employee=employee_name,
			company="_Test Company",
		)
		additional_salary = create_return_through_additional_salary(advance)
		self.assertEqual(additional_salary.amount, 600)

		additional_salary.salary_component = "Advance Salary - Deduction"
		additional_salary.payroll_date = nowdate()
		additional_salary.amount = 1000
		self.assertRaises(frappe.ValidationError, additional_salary.insert)

		additional_salary.amount = 600
		additional_salary.insert()
		additional_salary.submit()
		self.assertEqual(get_employee_advance_return(advance.name)["total_return_scheduled"], 600)

	def test_pending_amount_only_counts_same_company_and_currency(self):
		employee_name = make_employee("_T@employee.advance", "_Test Company")
		make_employee_advance(employee_name, {"advance_amount": 700})

		advance_account = create_advance_account("Employee Advance (USD)", "USD")
		usd_advance = make_employee_advance(
			employee_name, {"currency": "USD", "advance_account": advance_account, "advance_amount": 50}
		)
		self.assertEqual(usd_advance.pending_amount, 0)

	def test_return_entry_is_built_from_the_advance(self):
		employee_name = make_employee("_T@employee.advance", "_Test Company")
		advance = make_employee_advance(employee_name)
		make_payment_entry(advance)
		args = {
			"employee": advance.employee,
			"company": "_Test Company 1",
			"employee_advance_name": advance.name,
			"return_amount": advance.advance_amount,
			"advance_account": "Cash - _TC1",
			"currency": advance.currency,
		}

		with self.set_user(make_user("advance-desk-user@example.com", "Desk User")):
			self.assertRaises(frappe.PermissionError, make_return_entry, **args)

		self.assertRaises(frappe.ValidationError, make_return_entry, **args, bank_account="Cash - _TC1")

		entry = make_return_entry(**args)
		self.assertEqual(entry.company, "_Test Company")
		self.assertEqual(entry.accounts[0].account, advance.advance_account)

	def test_return_through_additional_salary_needs_read_access_to_the_advance(self):
		employee_name = make_employee("_T@employee.advance", "_Test Company")
		advance = make_employee_advance(employee_name)
		make_payment_entry(advance)
		doc = frappe.as_json({"name": advance.name, "paid_amount": 1000000})

		with self.set_user(make_user("advance-desk-user@example.com", "Desk User")):
			self.assertRaises(frappe.PermissionError, create_return_through_additional_salary, doc)

		self.assertEqual(create_return_through_additional_salary(doc).ref_docname, advance.name)

	def test_company_access_with_restricted_employee_advance_account(self):
		"""Tests that account user permissions skip the company's default employee advance account"""
		from frappe.core.doctype.user_permission.test_user_permission import create_user
		from frappe.permissions import add_user_permission

		user = create_user("test_advance_account_permission@example.com", "Accounts User").name
		frappe.db.set_value(
			"Company", "_Test Company", "default_employee_advance_account", "Employee Advances - _TC"
		)
		# erpnext account defaults that are also checked against account user permissions
		set_default_account("_Test Company", SERVICE_EXPENSE, None)
		set_default_account("_Test Company", INVENTORY, None)
		# the user is limited to an account other than the employee advance account
		add_user_permission("Account", "Payroll Payable - _TC", user)

		self.assertTrue(frappe.has_permission("Company", doc="_Test Company", user=user))


def manual_journal_entry_for_advance(advance) -> dict:
	doc = frappe.get_doc("Employee Advance", advance.name)
	payment_account = get_same_currency_bank_cash_account(doc.company, doc.currency, doc.mode_of_payment)

	je = frappe.new_doc("Journal Entry")
	je.posting_date = nowdate()
	je.voucher_type = "Bank Entry"
	je.company = doc.company
	je.remark = "Payment against Employee Advance: " + advance.name + "\n" + doc.purpose
	je.multi_currency = 1 if doc.currency != erpnext.get_company_currency(doc.company) else 0

	je.append(
		"accounts",
		{
			"account": doc.advance_account,
			"account_currency": doc.currency,
			"debit_in_account_currency": flt(doc.advance_amount),
			"reference_type": "Employee Advance",
			"reference_name": doc.name,
			"party_type": "Employee",
			"cost_center": erpnext.get_default_cost_center(doc.company),
			"party": doc.employee,
			"is_advance": "Yes",
		},
	)

	je.append(
		"accounts",
		{
			"account": payment_account.account or payment_account.name,
			"cost_center": erpnext.get_default_cost_center(doc.company),
			"credit_in_account_currency": flt(doc.advance_amount),
			"account_currency": doc.currency,
			"account_type": payment_account.account_type,
		},
	)
	je.cheque_no = "123123"
	je.cheque_date = nowdate()
	je.save()
	return je


def make_payment_entry(advance, amount=None):
	from hrms.overrides.employee_payment_entry import get_payment_entry_for_employee

	payment_entry = get_payment_entry_for_employee(advance.doctype, advance.name, party_amount=amount)

	payment_entry.reference_no = "1"
	payment_entry.reference_date = nowdate()
	payment_entry.submit()
	return payment_entry


def make_employee_advance(employee_name, args=None, do_not_submit=False):
	emp_details = frappe.db.get_value(
		"Employee", employee_name, ["salary_currency", "employee_advance_account"], as_dict=True
	)
	doc = frappe.new_doc("Employee Advance")
	doc.employee = employee_name
	doc.company = "_Test Company"
	doc.purpose = "For site visit"
	doc.currency = emp_details.salary_currency or erpnext.get_company_currency("_Test company")
	doc.advance_amount = 1000
	doc.posting_date = nowdate()
	doc.advance_account = emp_details.employee_advance_account or "_Test Employee Advance - _TC"
	account_type = frappe.db.get_value("Account", "_Test Employee Advance - _TC", "account_type")
	if not account_type:
		frappe.db.set_value("Account", "_Test Employee Advance - _TC", "account_type", "Receivable")

	if args:
		doc.update(args)

	if do_not_submit:
		return doc
	doc.insert()
	doc.submit()
	return doc


def get_advances_for_claim(claim, advance_name, amount=None):
	advances = get_advances(claim, advance_name)
	claim.advances = []
	for advance in advances:
		if amount:
			advance.allocated_amount = amount
		claim.append("advances", advance)
	return claim


def create_advance_account(account_name, account_currency):
	return create_account(
		account_name=account_name,
		parent_account="Accounts Receivable - _TC",
		company="_Test Company",
		account_currency=account_currency,
		account_type="Receivable",
	)


def make_advance_deduction_component(company, account="Employee Advances - _TC") -> str:
	component = create_salary_component(
		"Advance Salary",
		**{"type": "Deduction"},
	)
	component.set("accounts", [])
	component.append(
		"accounts",
		{
			"company": company.name,
			"account": account,
		},
	)
	component.save()
	return component.name


def make_recurring_advance_return(advance, component, amount, from_date, to_date):
	additional_salary = create_return_through_additional_salary(advance)
	additional_salary.salary_component = component
	additional_salary.is_recurring = 1
	additional_salary.from_date = from_date
	additional_salary.to_date = to_date
	additional_salary.amount = amount
	return additional_salary


def create_payroll_for_advance_return(
	employee, company, advance, return_amount=None, component_account="Employee Advances - _TC"
):
	component = make_advance_deduction_component(company, component_account)
	setup_salary_structure(employee, company)

	# Create Additional Salary for repayment
	additional_salary = create_return_through_additional_salary(advance)
	additional_salary.salary_component = component
	additional_salary.payroll_date = nowdate()
	additional_salary.amount = return_amount or advance.paid_amount
	additional_salary.submit()

	# Process payroll
	dates = get_start_end_dates("Monthly", nowdate())
	payroll_entry = make_payroll_entry(
		start_date=dates.start_date,
		end_date=dates.end_date,
		payable_account=company.default_payroll_payable_account,
		currency=company.default_currency,
		company=company.name,
		cost_center="Main - _TC",
	)
	return _dict(
		{
			"payroll_entry": payroll_entry.name,
			"advance_component": component,
			"additional_salary": additional_salary.name,
		}
	)
