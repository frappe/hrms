# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors and Contributors
# See license.txt

import frappe
from frappe.utils import flt, nowdate, random_string, today

import erpnext
from erpnext import get_company_currency
from erpnext.accounts.default_accounts import PAYABLE, get_default_account
from erpnext.setup.doctype.employee.test_employee import make_employee
from erpnext.setup.utils import get_exchange_rate

from hrms.hr.doctype.expense_claim.expense_claim import (
	MismatchError,
	get_advances,
	get_outstanding_amount_for_claim,
	make_expense_claim_for_delivery_trip,
)
from hrms.tests.test_utils import create_account
from hrms.tests.utils import HRMSTestSuite, make_user

company_name = "_Test Company 3"


class TestExpenseClaim(HRMSTestSuite):
	def setUp(self):
		if not frappe.db.get_value("Cost Center", {"company": company_name}):
			cost_center = frappe.new_doc("Cost Center")
			cost_center.update(
				{
					"doctype": "Cost Center",
					"cost_center_name": "_Test Cost Center 3",
					"parent_cost_center": "_Test Company 3 - _TC3",
					"is_group": 0,
					"company": company_name,
				}
			).insert()

			frappe.db.set_value("Company", company_name, "default_cost_center", cost_center)
		frappe.db.set_value("Account", "Employee Advances - _TC", "account_type", "Receivable")
		frappe.db.set_value("Account", "Payroll Payable - _TC", "account_type", "Payable")
		frappe.db.set_single_value("HR Settings", "expense_approver_mandatory_in_expense_claim", 0)
		frappe.set_user("Administrator")

	def test_total_expense_claim_for_project(self):
		project = create_project("_Test Project 1", company="_Test Company")

		task = frappe.new_doc("Task")
		task.update(
			dict(doctype="Task", subject="_Test Project Task 1", status="Open", project=project)
		).insert()
		task = task.name

		payable_account = get_payable_account(company_name)

		make_expense_claim(
			payable_account, 300, 200, company_name, "Travel Expenses - _TC3", project=project, task_name=task
		)

		self.assertEqual(frappe.db.get_value("Task", task, "total_expense_claim"), 200)
		self.assertEqual(frappe.db.get_value("Project", project, "total_expense_claim"), 200)

		expense_claim2 = make_expense_claim(
			payable_account, 600, 500, company_name, "Travel Expenses - _TC3", project=project, task_name=task
		)

		self.assertEqual(frappe.db.get_value("Task", task, "total_expense_claim"), 700)
		self.assertEqual(frappe.db.get_value("Project", project, "total_expense_claim"), 700)

		expense_claim2.cancel()

		self.assertEqual(frappe.db.get_value("Task", task, "total_expense_claim"), 200)
		self.assertEqual(frappe.db.get_value("Project", project, "total_expense_claim"), 200)

	def test_total_expense_claim_for_task_without_project(self):
		project = create_project("_Test Project Task Without Project", company="_Test Company")
		task = frappe.get_doc({"doctype": "Task", "subject": "_Test Task Without Project"}).insert().name
		payable_account = get_payable_account(company_name)

		make_expense_claim(payable_account, 300, 200, company_name, "Travel Expenses - _TC3", task_name=task)
		self.assertEqual(frappe.db.get_value("Task", task, "total_expense_claim"), 200)

		# claims of the same task are added up, whatever their project is
		expense_claim = make_expense_claim(
			payable_account, 600, 500, company_name, "Travel Expenses - _TC3", project=project, task_name=task
		)
		self.assertEqual(frappe.db.get_value("Task", task, "total_expense_claim"), 700)

		expense_claim.cancel()
		self.assertEqual(frappe.db.get_value("Task", task, "total_expense_claim"), 200)

	def test_total_expense_claim_for_project_set_on_expense_line(self):
		project = create_project("_Test Project Line 1", company="_Test Company")

		payable_account = get_payable_account(company_name)

		expense_claim = make_expense_claim(
			payable_account, 300, 200, company_name, "Travel Expenses - _TC3", do_not_submit=True
		)
		expense_claim.expenses[0].project = project
		expense_claim.submit()

		self.assertEqual(frappe.db.get_value("Project", project, "total_expense_claim"), 200)

		expense_claim.cancel()

		self.assertEqual(frappe.db.get_value("Project", project, "total_expense_claim"), 0)

	def test_total_expense_claim_for_project_at_document_and_line_level(self):
		document_project = create_project("_Test Project Doc Level", company="_Test Company")
		line_project = create_project("_Test Project Line 2", company="_Test Company")

		payable_account = get_payable_account(company_name)
		cost_center = frappe.db.get_value("Company", company_name, "cost_center")

		expense_claim = make_expense_claim(
			payable_account,
			300,
			200,
			company_name,
			"Travel Expenses - _TC3",
			project=document_project,
			do_not_submit=True,
		)
		expense_claim.append(
			"expenses",
			{
				"expense_type": "Travel",
				"default_account": "Travel Expenses - _TC3",
				"currency": expense_claim.currency,
				"amount": 500,
				"sanctioned_amount": 500,
				"cost_center": cost_center,
				"project": line_project,
			},
		)
		expense_claim.submit()

		self.assertEqual(frappe.db.get_value("Project", document_project, "total_expense_claim"), 200)
		self.assertEqual(frappe.db.get_value("Project", line_project, "total_expense_claim"), 500)

	def test_expense_claim_status_as_payment_from_journal_entry(self):
		# Via Journal Entry
		payable_account = get_payable_account(company_name)
		expense_claim = make_expense_claim(payable_account, 300, 200, company_name, "Travel Expenses - _TC3")

		je = make_journal_entry(expense_claim)

		expense_claim.load_from_db()
		self.assertEqual(expense_claim.status, "Paid")

		je.cancel()
		expense_claim.load_from_db()
		self.assertEqual(expense_claim.status, "Unpaid")

		# expense claim without any sanctioned amount should not have status as Paid
		claim = make_expense_claim(payable_account, 1000, 0, "_Test Company", "Travel Expenses - _TC")
		self.assertEqual(claim.total_sanctioned_amount, 0)
		self.assertEqual(claim.status, "Submitted")

		# no gl entries created
		gl_entry = frappe.get_all("GL Entry", {"voucher_type": "Expense Claim", "voucher_no": claim.name})
		self.assertEqual(len(gl_entry), 0)

	def test_expense_claim_status_as_payment_from_payment_entry(self):
		payable_account = get_payable_account(company_name)

		expense_claim = make_expense_claim(payable_account, 300, 200, company_name, "Travel Expenses - _TC3")

		pe = make_claim_payment_entry(expense_claim, 200)

		expense_claim.load_from_db()
		self.assertEqual(expense_claim.status, "Paid")

		pe.cancel()
		expense_claim.load_from_db()
		self.assertEqual(expense_claim.status, "Unpaid")

	def test_expense_claim_status_as_payment_allocation_using_pr(self):
		# Allocation via Payment Reconciliation Tool for mutiple employees using journal entry
		payable_account = get_payable_account(company_name)
		# Make employee
		employee = frappe.db.get_value(
			"Employee",
			{"status": "Active", "company": company_name, "first_name": "test_employee1@expenseclaim.com"},
			"name",
		)
		if not employee:
			employee = make_employee("test_employee1@expenseclaim.com", company=company_name)

		expense_claim1 = make_expense_claim(payable_account, 300, 200, company_name, "Travel Expenses - _TC3")

		expense_claim2 = make_expense_claim(
			payable_account, 300, 200, company_name, "Travel Expenses - _TC3", employee=employee
		)

		je = make_journal_entry(expense_claim1, do_not_submit=True)
		# Remove expense claim reference from journal entry
		for entry in je.get("accounts"):
			entry.reference_type = ""
			entry.reference_name = ""

			cost_center = entry.cost_center
			if entry.party:
				employee1 = entry.party

			if not entry.party_type:
				entry.credit = flt(entry.credit) + 200
				entry.credit_in_account_currency += 200

		je.append(
			"accounts",
			{
				"account": payable_account,
				"debit_in_account_currency": 200,
				"reference_type": "Expense Claim",
				"party_type": "Employee",
				"party": employee,
				"cost_center": cost_center,
			},
		)

		je.save()
		je.submit()

		allocate_using_payment_reconciliation(expense_claim1, employee1, je, payable_account)
		expense_claim1.load_from_db()
		self.assertEqual(expense_claim1.status, "Paid")

		allocate_using_payment_reconciliation(expense_claim2, employee, je, payable_account)
		expense_claim2.load_from_db()
		self.assertEqual(expense_claim2.status, "Paid")

	def test_other_employee_advances_link_with_claim(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import make_employee_advance

		payable_account = get_payable_account("_Test Company")

		employee = make_employee("test_employee@employee.advance", "_Test Company")
		advance = make_employee_advance(employee)

		employee_with_no_advance = make_employee("test_employee@not-employee.advance", "_Test Company")
		claim_with_no_advance = make_expense_claim(
			payable_account,
			1000,
			1000,
			"_Test Company",
			"Travel Expenses - _TC",
			do_not_submit=True,
			employee=employee_with_no_advance,
		)
		claim_with_no_advance.save()

		claim_with_no_advance.append(
			"advances",
			{
				"employee_advance": advance.name,
			},
		)
		self.assertRaises(frappe.ValidationError, claim_with_no_advance.save)

	def test_expense_claim_against_fully_paid_advances(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			get_advances_for_claim,
			make_employee_advance,
			make_payment_entry,
		)

		frappe.db.delete("Employee Advance")

		payable_account = get_payable_account("_Test Company")
		claim = make_expense_claim(
			payable_account, 1000, 1000, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)

		advance = make_employee_advance(claim.employee)
		pe = make_payment_entry(advance)

		# claim for already paid out advances
		claim = get_advances_for_claim(claim, advance.name)
		claim.save()
		claim.submit()

		self.assertEqual(claim.grand_total, 0)
		self.assertEqual(claim.status, "Paid")
		advance_row = claim.advances[0]
		self.assertEqual(advance_row.employee_advance, advance.name)
		self.assertEqual(advance_row.reference_type, "Payment Entry")
		self.assertEqual(advance_row.reference_name, pe.name)
		self.assertEqual(advance_row.advance_paid, 1000)
		self.assertEqual(advance_row.unclaimed_amount, 1000)
		self.assertEqual(advance_row.allocated_amount, 1000)

	def test_validate_advances_blocks_incompletely_linked_advance(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			make_employee_advance,
			make_payment_entry,
		)

		payable_account = get_payable_account("_Test Company")
		claim = make_expense_claim(
			payable_account, 1000, 1000, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)

		advance = make_employee_advance(claim.employee)
		make_payment_entry(advance)

		# advance_account / reference_type / reference_name are set by get_advances;
		# a row added without them cannot book its accounting entry
		claim.append(
			"advances",
			{"employee_advance": advance.name, "allocated_amount": 1000, "unclaimed_amount": 1000},
		)

		self.assertRaisesRegex(frappe.ValidationError, "required against advance", claim.save)

	def test_advance_with_non_receivable_account(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			make_employee_advance,
			make_payment_entry,
		)

		frappe.db.delete("Employee Advance")

		payable_advance_account = create_account(
			account_name="Payable Employee Advance",
			parent_account="Accounts Payable - _TC",
			company="_Test Company",
			account_currency=get_company_currency("_Test Company"),
			account_type="Payable",
		)

		payable_account = get_payable_account("_Test Company")
		claim = make_expense_claim(
			payable_account, 1000, 1000, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)

		# bypasses validate_advance_account_type, simulating an account that was
		# set to Payable after the advance was submitted
		advance = make_employee_advance(
			claim.employee, args={"advance_account": payable_advance_account}, do_not_submit=True
		)
		advance.flags.ignore_validate = True
		advance.insert()
		advance.submit()
		make_payment_entry(advance)

		self.assertRaises(frappe.ValidationError, get_advances, claim, advance.name)

	def test_advance_blocked_after_account_reverted_to_receivable(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			make_employee_advance,
			make_payment_entry,
		)

		frappe.db.delete("Employee Advance")

		payable_advance_account = create_account(
			account_name="Payable Employee Advance 3",
			parent_account="Accounts Payable - _TC",
			company="_Test Company",
			account_currency=get_company_currency("_Test Company"),
			account_type="Payable",
		)

		payable_account = get_payable_account("_Test Company")
		claim = make_expense_claim(
			payable_account, 1000, 1000, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)

		advance = make_employee_advance(
			claim.employee, args={"advance_account": payable_advance_account}, do_not_submit=True
		)
		advance.flags.ignore_validate = True
		advance.insert()
		advance.submit()
		make_payment_entry(advance)

		# account corrected back to Receivable without cancelling and redoing the payment
		# the existing ledger entry is still recorded as a negative amount
		frappe.db.set_value("Account", payable_advance_account, "account_type", "Receivable")

		self.assertRaises(frappe.ValidationError, get_advances, claim, advance.name)

	def test_validate_advances_blocks_non_receivable_advance(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			make_employee_advance,
			make_payment_entry,
		)

		frappe.db.delete("Employee Advance")

		payable_advance_account = create_account(
			account_name="Payable Employee Advance 2",
			parent_account="Accounts Payable - _TC",
			company="_Test Company",
			account_currency=get_company_currency("_Test Company"),
			account_type="Payable",
		)

		payable_account = get_payable_account("_Test Company")
		claim = make_expense_claim(
			payable_account, 1000, 1000, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)

		advance = make_employee_advance(
			claim.employee, args={"advance_account": payable_advance_account}, do_not_submit=True
		)
		advance.flags.ignore_validate = True
		advance.insert()
		advance.submit()
		make_payment_entry(advance)

		claim.append(
			"advances",
			{
				"employee_advance": advance.name,
				"advance_account": payable_advance_account,
				"advance_paid": 1000,
				"unclaimed_amount": 1000,
				"allocated_amount": 1000,
			},
		)

		self.assertRaises(frappe.ValidationError, claim.save)

	def test_advance_amount_allocation_against_claim_with_taxes(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			get_advances_for_claim,
			make_employee_advance,
			make_payment_entry,
		)

		frappe.db.delete("Employee Advance")

		payable_account = get_payable_account("_Test Company")
		taxes = generate_taxes("_Test Company")
		claim = make_expense_claim(
			payable_account,
			700,
			700,
			"_Test Company",
			"Travel Expenses - _TC",
			do_not_submit=True,
			taxes=taxes,
		)
		claim.save()

		advance = make_employee_advance(claim.employee)
		make_payment_entry(advance)

		# claim for already paid out advances
		claim = get_advances_for_claim(claim, advance.name, 763)
		claim.save()
		claim.submit()

		self.assertEqual(claim.grand_total, 0)
		self.assertEqual(claim.status, "Paid")

	def test_expense_claim_partially_paid_via_advance(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			make_employee_advance,
			make_payment_entry,
		)
		from hrms.hr.doctype.expense_claim.expense_claim import get_expense_claim

		frappe.db.delete("Employee Advance")

		employee = make_employee("test_partial_advance_claim@expenseclaim.com", "_Test Company")
		advance = make_employee_advance(employee, {"advance_amount": 500})
		make_payment_entry(advance)

		currency, cost_center = frappe.db.get_value(
			"Company", "_Test Company", ["default_currency", "cost_center"]
		)
		claim = get_expense_claim(advance.name)  # function call to create claim from employee advance form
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

		# assert is_paid to be checked true as claim is done via advance actions button
		self.assertTrue(claim.is_paid)
		claim.save()
		claim.submit()

		# assert is_paid to be checked false as claim amount is greater than advance
		self.assertFalse(claim.is_paid)
		self.assertEqual(claim.grand_total, 500)
		self.assertEqual(claim.status, "Unpaid")

		# reimburse remaning amount
		make_claim_payment_entry(claim, 500)
		claim.reload()

		self.assertEqual(claim.total_amount_reimbursed, 500)
		self.assertEqual(claim.status, "Paid")
		self.assertEqual(claim.total_claimed_amount, 1000)
		advance_row = claim.advances[0]
		self.assertEqual(advance_row.advance_paid, 500)
		self.assertEqual(advance_row.unclaimed_amount, 500)
		self.assertEqual(advance_row.allocated_amount, 500)

	def test_expense_claim_with_deducted_returned_advance(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			create_payroll_for_advance_return,
			get_advances_for_claim,
			make_employee_advance,
			make_payment_entry,
		)
		from hrms.hr.doctype.expense_claim.expense_claim import get_allocation_amount

		company_doc = frappe.get_doc("Company", "_Test Company")
		# create employee and employee advance
		employee_name = make_employee("_T@employee.advance", company_doc.name)
		advance = make_employee_advance(employee_name, {"repay_unclaimed_amount_from_salary": 1})
		make_payment_entry(advance)
		advance.reload()

		create_payroll_for_advance_return(employee_name, company_doc, advance, return_amount=400)
		advance.reload()
		self.assertEqual(advance.return_amount, 400)

		# create an expense claim
		payable_account = get_payable_account(company_doc.name)
		claim = make_expense_claim(
			payable_account,
			200,
			200,
			company_doc.name,
			"Travel Expenses - _TC",
			do_not_submit=True,
			employee=employee_name,
		)

		# link advance to the claim
		claim = get_advances_for_claim(claim, advance.name, amount=200)
		claim.save()
		claim.submit()

		# verify the allocation amount
		advance = claim.advances[0]
		self.assertEqual(
			get_allocation_amount(
				unclaimed_amount=advance.unclaimed_amount, return_amount=advance.return_amount
			),
			600,
		)
		advance_row = claim.advances[0]
		self.assertEqual(advance_row.advance_paid, 1000)
		self.assertEqual(advance_row.return_amount, 400)
		self.assertEqual(advance_row.allocated_amount, 200)

	def test_expense_claim_gl_entry(self):
		payable_account = get_payable_account(company_name)
		taxes = generate_taxes()
		expense_claim = make_expense_claim(
			payable_account,
			300,
			200,
			company_name,
			"Travel Expenses - _TC3",
			do_not_submit=True,
			taxes=taxes,
		)
		expense_claim.submit()

		gle = frappe.qb.DocType("GL Entry")
		gl_entries = (
			frappe.qb.from_(gle)
			.select(gle.account, gle.debit, gle.credit)
			.where((gle.voucher_type == "Expense Claim") & (gle.voucher_no == expense_claim.name))
			.orderby(gle.account, order=frappe.qb.asc)
		).run(as_dict=True)

		self.assertTrue(gl_entries)

		expected_values = dict(
			(d[0], d)
			for d in [
				["Output Tax CGST - _TC3", 18.0, 0.0],
				[payable_account, 0.0, 218.0],
				["Travel Expenses - _TC3", 200.0, 0.0],
			]
		)

		for gle in gl_entries:
			self.assertEqual(expected_values[gle.account][0], gle.account)
			self.assertEqual(expected_values[gle.account][1], gle.debit)
			self.assertEqual(expected_values[gle.account][2], gle.credit)

	def test_invalid_gain_loss_for_expense_claim(self):
		payable_account = get_payable_account(company_name)
		taxes = generate_taxes()
		expense_claim = make_expense_claim(
			payable_account,
			300,
			200,
			company_name,
			"Travel Expenses - _TC3",
			do_not_submit=True,
			taxes=taxes,
		)
		expense_claim.submit()

		from hrms.overrides.employee_payment_entry import get_payment_entry_for_employee

		pe = get_payment_entry_for_employee(expense_claim.doctype, expense_claim.name)
		pe.save()
		pe.submit()
		self.assertEqual(len(pe.references), 1)
		self.assertEqual(pe.references[0].exchange_gain_loss, 0.0)
		self.assertEqual(pe.references[0].exchange_rate, 1.0)
		# Invalid gain/loss JE shouldn't be created for base currency Expense Claims
		self.assertEqual(
			frappe.db.get_all(
				"Journal Entry Account",
				filters={
					"reference_type": expense_claim.doctype,
					"reference_name": expense_claim.name,
					"docstatus": 1,
				},
			),
			[],
		)

	def test_rejected_expense_claim(self):
		payable_account = get_payable_account(company_name)
		expense_claim = make_expense_claim(
			payable_account, 300, 200, company_name, "Travel Expenses - _TC3", approval_status="Rejected"
		)
		expense_claim.submit()

		self.assertEqual(expense_claim.status, "Rejected")
		self.assertEqual(expense_claim.total_sanctioned_amount, 0.0)

		gl_entry = frappe.get_all(
			"GL Entry", {"voucher_type": "Expense Claim", "voucher_no": expense_claim.name}
		)
		self.assertEqual(len(gl_entry), 0)

	def test_expense_approver_perms(self):
		user = "test_approver_perm_emp@example.com"
		make_employee(user, "_Test Company")

		# check doc shared
		payable_account = get_payable_account("_Test Company")
		expense_claim = make_expense_claim(
			payable_account, 300, 200, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)
		expense_claim.expense_approver = user
		expense_claim.save()
		self.assertTrue(expense_claim.name in frappe.share.get_shared("Expense Claim", user))

		# check shared doc revoked
		expense_claim.reload()
		expense_claim.expense_approver = "test@example.com"
		expense_claim.save()
		self.assertTrue(expense_claim.name not in frappe.share.get_shared("Expense Claim", user))

		expense_claim.reload()
		expense_claim.expense_approver = user
		expense_claim.save()

		frappe.set_user(user)
		expense_claim.reload()
		expense_claim.status = "Approved"
		expense_claim.submit()
		frappe.set_user("Administrator")

	def test_multiple_payment_entries_against_expense(self):
		# Creating expense claim
		payable_account = get_payable_account("_Test Company")
		employee = make_employee("test_multi_payment@expenseclaim.com", "_Test Company")
		expense_claim = make_expense_claim(
			payable_account, 5500, 5500, "_Test Company", "Travel Expenses - _TC", employee=employee
		)
		expense_claim.save()
		expense_claim.submit()

		# Payment entry 1: paying 500
		pe1 = make_claim_payment_entry(expense_claim, 500)
		pe1.reload()
		self.assertEqual(pe1.references[0].outstanding_amount, 5000)

		expense_claim.reload()
		outstanding_amount = get_outstanding_amount_for_claim(expense_claim)
		self.assertEqual(outstanding_amount, 5000)
		self.assertEqual(expense_claim.total_amount_reimbursed, 500)
		self.assertEqual(expense_claim.status, "Partially Paid")

		# Payment entry 2: paying 2000
		pe2 = make_claim_payment_entry(expense_claim, 2000)
		pe2.reload()
		self.assertEqual(pe2.references[0].outstanding_amount, 3000)

		expense_claim.reload()
		outstanding_amount = get_outstanding_amount_for_claim(expense_claim)
		self.assertEqual(outstanding_amount, 3000)
		self.assertEqual(expense_claim.total_amount_reimbursed, 2500)
		self.assertEqual(expense_claim.status, "Partially Paid")

		# Payment entry 3: paying 3000
		pe3 = make_claim_payment_entry(expense_claim, 3000)
		pe3.reload()
		self.assertEqual(pe3.references[0].outstanding_amount, 0)

		expense_claim.reload()
		outstanding_amount = get_outstanding_amount_for_claim(expense_claim)
		self.assertEqual(outstanding_amount, 0)
		self.assertEqual(expense_claim.total_amount_reimbursed, 5500)
		self.assertEqual(expense_claim.status, "Paid")

	def test_expense_claim_against_delivery_trip(self):
		from erpnext.stock.doctype.delivery_trip.test_delivery_trip import (
			create_address,
			create_delivery_trip,
			create_driver,
			create_vehicle,
		)

		driver = create_driver()
		create_vehicle()
		address = create_address(driver)

		delivery_trip = create_delivery_trip(driver, address, company="_Test Company")
		expense_claim = make_expense_claim_for_delivery_trip(delivery_trip.name)
		self.assertEqual(delivery_trip.name, expense_claim.delivery_trip)

	def test_journal_entry_against_expense_claim(self):
		payable_account = get_payable_account(company_name)
		taxes = generate_taxes()
		expense_claim = make_expense_claim(
			payable_account,
			300,
			200,
			company_name,
			"Travel Expenses - _TC3",
			do_not_submit=True,
			taxes=taxes,
		)
		expense_claim.submit()

		je = make_journal_entry(expense_claim)

		self.assertEqual(je.accounts[0].debit_in_account_currency, expense_claim.grand_total)

	def test_accounting_dimension_mapping(self):
		project = create_project("_Test Expense Project", company="_Test Company")
		payable_account = get_payable_account(company_name)

		expense_claim = make_expense_claim(
			payable_account,
			300,
			200,
			company_name,
			"Travel Expenses - _TC3",
			do_not_submit=True,
		)

		expense_claim.expenses[0].project = project
		expense_claim.submit()

		dimensions = frappe.db.get_value(
			"GL Entry",
			{
				"voucher_type": "Expense Claim",
				"voucher_no": expense_claim.name,
				"account": "Travel Expenses - _TC3",
			},
			["cost_center", "project"],
			as_dict=1,
		)

		self.assertEqual(dimensions.project, project)
		self.assertEqual(dimensions.cost_center, expense_claim.cost_center)

	def test_rounding(self):
		payable_account = get_payable_account(company_name)
		taxes = generate_taxes(rate=7)
		expense_claim = make_expense_claim(
			payable_account,
			130.84,
			130.84,
			company_name,
			"Travel Expenses - _TC3",
			taxes=taxes,
		)

		self.assertEqual(expense_claim.total_sanctioned_amount, 130.84)
		self.assertEqual(expense_claim.total_taxes_and_charges, 9.16)
		self.assertEqual(expense_claim.grand_total, 140)

		pe = make_claim_payment_entry(expense_claim, 140)

		expense_claim.reload()
		self.assertEqual(expense_claim.status, "Paid")

		pe.cancel()
		expense_claim.reload()
		self.assertEqual(expense_claim.status, "Unpaid")

	def test_repost(self):
		# Update repost settings
		allowed_types = ["Expense Claim"]
		accounts_settings = frappe.get_doc("Accounts Settings")
		for doctype in allowed_types:
			if doctype not in [x.document_type for x in accounts_settings.repost_allowed_types]:
				accounts_settings.append("repost_allowed_types", {"document_type": doctype})
		accounts_settings.save()

		payable_account = get_payable_account(company_name)
		taxes = generate_taxes(rate=10)
		expense_claim = make_expense_claim(
			payable_account,
			100,
			100,
			company_name,
			"Travel Expenses - _TC3",
			taxes=taxes,
		)
		expected_data = [{"total_debit": 110.0, "total_credit": 110.0}]

		# assert ledger entries
		ledger_balance = frappe.db.get_all(
			"GL Entry",
			filters={"voucher_no": expense_claim.name, "is_cancelled": 0},
			fields=[{"SUM": "debit", "as": "total_debit"}, {"SUM": "credit", "as": "total_credit"}],
		)
		self.assertEqual(ledger_balance, expected_data)

		gl_entries = frappe.db.get_all(
			"GL Entry", filters={"account": expense_claim.payable_account, "voucher_no": expense_claim.name}
		)
		self.assertEqual(len(gl_entries), 1)
		frappe.db.set_value("GL Entry", gl_entries[0].name, "credit", 0)

		ledger_balance = frappe.db.get_all(
			"GL Entry",
			filters={"voucher_no": expense_claim.name, "is_cancelled": 0},
			fields=[{"SUM": "debit", "as": "total_debit"}, {"SUM": "credit", "as": "total_credit"}],
		)
		self.assertNotEqual(ledger_balance, expected_data)

		# Do a repost
		repost_doc = frappe.new_doc("Repost Accounting Ledger")
		repost_doc.company = expense_claim.company
		repost_doc.append(
			"vouchers", {"voucher_type": expense_claim.doctype, "voucher_no": expense_claim.name}
		)
		repost_doc.save().submit()
		ledger_balance = frappe.db.get_all(
			"GL Entry",
			filters={"voucher_no": expense_claim.name, "is_cancelled": 0},
			fields=[{"SUM": "debit", "as": "total_debit"}, {"SUM": "credit", "as": "total_credit"}],
		)
		self.assertEqual(ledger_balance, expected_data)

	def test_company_department_validation(self):
		# validate company and department
		expense_claim = frappe.new_doc("Expense Claim")
		expense_claim.company = "_Test Company 3"
		expense_claim.department = "Accounts - _TC2"
		self.assertRaises(MismatchError, expense_claim.save)

	def test_company_must_match_employee_company(self):
		employee = make_employee("test_other_company_claim@example.com", company="_Test Company 3")
		payable_account = get_payable_account("_Test Company")
		expense_claim = make_expense_claim(
			payable_account,
			300,
			200,
			"_Test Company",
			"Travel Expenses - _TC",
			do_not_submit=True,
			employee=employee,
		)
		self.assertRaises(MismatchError, expense_claim.save)

	def test_employee_can_only_claim_for_self(self):
		employee = make_employee("test_self_claim@example.com", company="_Test Company")
		other_employee = make_employee("test_other_claim@example.com", company="_Test Company")
		hr_user = make_user("test_hr_claim@example.com", "HR User")
		payable_account = get_payable_account("_Test Company")

		def claim_for(claim_employee):
			return make_expense_claim(
				payable_account,
				300,
				200,
				"_Test Company",
				"Travel Expenses - _TC",
				do_not_submit=True,
				employee=claim_employee,
			)

		# user permissions are bypassed so that the controller check is what gets exercised
		frappe.db.delete("User Permission", {"user": "test_self_claim@example.com"})
		frappe.clear_cache(user="test_self_claim@example.com")

		frappe.set_user("test_self_claim@example.com")
		self.assertRaises(frappe.PermissionError, claim_for(other_employee).insert)

		own_claim = claim_for(employee).insert()
		own_claim.employee = other_employee
		self.assertRaises(frappe.PermissionError, own_claim.save)

		frappe.set_user(hr_user)
		claim_for(other_employee).insert()

		frappe.set_user("Administrator")

	def test_role_permission_allows_claim_for_others(self):
		from frappe.permissions import add_permission, update_permission_property

		employee = make_employee("test_accounts_claim@example.com", company="_Test Company")
		accounts_user = make_user("test_accounts_user_claim@example.com", "Accounts User")
		payable_account = get_payable_account("_Test Company")

		add_permission("Expense Claim", "Accounts User", 0, "create")
		update_permission_property("Expense Claim", "Accounts User", 0, "write", 1)
		self.addCleanup(frappe.clear_cache, doctype="Expense Claim")

		frappe.set_user(accounts_user)
		make_expense_claim(
			payable_account,
			300,
			200,
			"_Test Company",
			"Travel Expenses - _TC",
			do_not_submit=True,
			employee=employee,
		).insert()

		frappe.set_user("Administrator")

	def test_self_service_user_cannot_claim_for_others(self):
		make_employee("test_ess_claim@example.com", company="_Test Company")
		other_employee = make_employee("test_ess_other_claim@example.com", company="_Test Company")
		payable_account = get_payable_account("_Test Company")

		ess_user = frappe.get_doc("User", "test_ess_claim@example.com")
		ess_user.user_type = "Employee Self Service"
		ess_user.save()

		# user permissions are bypassed so that the controller check is what gets exercised
		frappe.db.delete("User Permission", {"user": ess_user.name})
		frappe.clear_cache(user=ess_user.name)

		frappe.set_user(ess_user.name)
		self.assertIn("Employee Self Service", frappe.get_roles())
		expense_claim = make_expense_claim(
			payable_account,
			300,
			200,
			"_Test Company",
			"Travel Expenses - _TC",
			do_not_submit=True,
			employee=other_employee,
		)
		self.assertRaises(frappe.PermissionError, expense_claim.insert)

		frappe.set_user("Administrator")

	def test_self_expense_approval(self):
		frappe.db.set_single_value("HR Settings", "prevent_self_expense_approval", 0)

		employee = frappe.get_doc(
			"Employee",
			make_employee("test_self_expense_approval@example.com", "_Test Company"),
		)

		from frappe.utils.user import add_role

		add_role(employee.user_id, "Expense Approver")

		payable_account = get_payable_account("_Test Company")
		expense_claim = make_expense_claim(
			payable_account,
			300,
			200,
			"_Test Company",
			"Travel Expenses - _TC",
			do_not_submit=True,
			employee=employee.name,
		)

		frappe.set_user(employee.user_id)
		expense_claim.submit()

		self.assertEqual(1, expense_claim.docstatus)

	@HRMSTestSuite.change_settings("HR Settings", {"expense_approver_mandatory_in_expense_claim": 1})
	def test_expense_approver_mandatory(self):
		expense_claim = make_expense_claim(
			get_payable_account("_Test Company"),
			300,
			200,
			"_Test Company",
			"Travel Expenses - _TC",
			do_not_submit=True,
		)
		expense_claim.expense_approver = None
		self.assertRaisesRegex(frappe.ValidationError, "Expense Approver is mandatory", expense_claim.save)

		expense_claim.expense_approver = "test@example.com"
		expense_claim.save()

		with self.change_settings("HR Settings", {"expense_approver_mandatory_in_expense_claim": 0}):
			expense_claim.expense_approver = None
			expense_claim.save()

	def test_self_expense_approval_not_allowed(self):
		frappe.db.set_single_value("HR Settings", "prevent_self_expense_approval", 1)

		expense_approver = "test_expense_approver@example.com"
		make_employee(expense_approver, company="_Test Company")

		employee = frappe.get_doc(
			"Employee",
			make_employee(
				"test_self_expense_approval@example.com",
				company="_Test Company",
				expense_approver=expense_approver,
			),
		)

		from frappe.utils.user import add_role

		add_role(employee.user_id, "Expense Approver")
		add_role(expense_approver, "Expense Approver")

		payable_account = get_payable_account("_Test Company")
		expense_claim = make_expense_claim(
			payable_account,
			300,
			200,
			"_Test Company",
			"Travel Expenses - _TC",
			do_not_submit=True,
			employee=employee.name,
		)

		expense_claim.expense_approver = expense_approver
		expense_claim.save()

		frappe.set_user(employee.user_id)

		self.assertRaises(frappe.ValidationError, expense_claim.submit)
		expense_claim.reload()

		frappe.set_user(expense_approver)
		expense_claim.submit()

		self.assertEqual(1, expense_claim.docstatus)

	def test_advance_in_different_currency_excluded_from_claim(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			create_advance_account,
			make_employee_advance,
			make_payment_entry,
		)

		company = "_Test Company"
		company_currency = get_company_currency(company)
		advance_account = create_advance_account("Employee Advance (USD)", "USD")
		employee = make_employee(
			"test_adv_cross_currency@example.com",
			company,
			salary_currency="USD",
			employee_advance_account=advance_account,
		)
		advance = make_employee_advance(employee)
		make_payment_entry(advance, advance.advance_amount)
		advance.reload()
		self.assertNotEqual(advance.currency, company_currency)

		claim = make_expense_claim(
			get_payable_account(company),
			advance.advance_amount,
			advance.advance_amount,
			company,
			"Travel Expenses - _TC",
			args={"currency": company_currency, "exchange_rate": 1},
			employee=employee,
			do_not_submit=True,
		)

		# mismatched-currency advance is excluded from the bulk fetch
		self.assertEqual(get_advances(claim), [])
		# explicit fetch raises a currency-specific error
		self.assertRaises(frappe.ValidationError, get_advances, claim, advance.name)

	@HRMSTestSuite.change_settings("HR Settings", {"enable_multi_currency_expense_claim": 1})
	def test_multicurrency_claim(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			create_advance_account,
			get_advances_for_claim,
			make_employee_advance,
			make_payment_entry,
		)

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

		payable_account = create_account(
			account_name="Payroll Payable (USD)",
			parent_account="Accounts Payable - _TC",
			company="_Test Company",
			account_currency="USD",
			account_type="Payable",
		)
		claim_account = create_account(
			account_name="Travel Expenses (USD)",
			parent_account="Indirect Expenses - _TC",
			company="_Test Company",
			account_currency="USD",
		)
		claim = make_expense_claim(
			payable_account,
			advance.advance_amount,
			advance.advance_amount,
			"_Test Company",
			claim_account,
			args={
				"currency": advance.currency,
				"exchange_rate": get_exchange_rate(
					advance.currency, get_company_currency("_Test Company"), today()
				),
			},
			employee=employee,
			do_not_submit=True,
		)

		claim = get_advances_for_claim(claim, advance.name)
		claim.save().submit()
		claim.reload()
		advance.reload()
		self.assertEqual(claim.status, "Paid")
		self.assertEqual(claim.currency, advance.currency)
		self.assertEqual(advance.status, "Claimed")
		self.assertEqual(claim.total_sanctioned_amount, advance.advance_amount)

		for expense in claim.expenses:
			base_amount = flt(expense.amount * claim.exchange_rate, expense.precision("base_amount"))
			base_sanctioned = flt(
				expense.sanctioned_amount * claim.exchange_rate, expense.precision("base_sanctioned_amount")
			)
			self.assertEqual(expense.base_amount, base_amount)
			self.assertEqual(expense.base_sanctioned_amount, base_sanctioned)

		for claim_advance in claim.advances:
			base_advance_paid = flt(
				claim_advance.advance_paid * claim_advance.exchange_rate,
				claim_advance.precision("base_advance_paid"),
			)
			base_unclaimed_amount = flt(
				claim_advance.unclaimed_amount * claim_advance.exchange_rate,
				claim_advance.precision("base_unclaimed_amount"),
			)
			base_allocated_amount = flt(
				claim_advance.allocated_amount * claim.exchange_rate,
				claim_advance.precision("base_allocated_amount"),
			)
			self.assertEqual(claim_advance.base_advance_paid, base_advance_paid)
			self.assertEqual(claim_advance.base_unclaimed_amount, base_unclaimed_amount)
			self.assertEqual(claim_advance.base_allocated_amount, base_allocated_amount)

		total_base_sanctioned = flt(
			claim.total_sanctioned_amount * claim.exchange_rate,
			claim.precision("base_total_sanctioned_amount"),
		)
		total_advance_amount = flt(
			claim.total_advance_amount * claim.exchange_rate, claim.precision("base_total_advance_amount")
		)
		grand_total = flt(claim.grand_total * claim.exchange_rate, claim.precision("base_grand_total"))
		total_claimed_amount = flt(
			claim.total_claimed_amount * claim.exchange_rate, claim.precision("base_total_claimed_amount")
		)
		self.assertEqual(claim.base_total_sanctioned_amount, total_base_sanctioned)
		self.assertEqual(claim.base_total_advance_amount, total_advance_amount)
		self.assertEqual(claim.base_grand_total, grand_total)
		self.assertEqual(claim.base_total_claimed_amount, total_claimed_amount)
		self.assertEqual(claim.total_exchange_gain_loss, 0)

	@HRMSTestSuite.change_settings("HR Settings", {"enable_multi_currency_expense_claim": 1})
	def test_advance_claim_multicurrency_gain_loss(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			create_advance_account,
			get_advances_for_claim,
			make_employee_advance,
			make_payment_entry,
		)

		advance_account = create_advance_account("Employee Advance (USD)", "USD")
		employee = make_employee(
			"test_advance_claim_gain_loss_multicurrency@example.com",
			"_Test Company",
			salary_currency="USD",
			employee_advance_account=advance_account,
		)
		advance = make_employee_advance(employee)
		self.assertEqual(advance.status, "Unpaid")

		make_payment_entry(advance, advance.advance_amount)
		advance.reload()
		self.assertEqual(advance.status, "Paid")

		payable_account = create_account(
			account_name="Payroll Payable (USD)",
			parent_account="Accounts Payable - _TC",
			company="_Test Company",
			account_currency="USD",
			account_type="Payable",
		)
		claim_account = create_account(
			account_name="Travel Expenses (USD)",
			parent_account="Indirect Expenses - _TC",
			company="_Test Company",
			account_currency="USD",
		)
		claim = make_expense_claim(
			payable_account,
			advance.advance_amount,
			advance.advance_amount,
			"_Test Company",
			claim_account,
			args={"currency": advance.currency, "exchange_rate": 65},
			employee=employee,
			do_not_submit=True,
		)

		claim = get_advances_for_claim(claim, advance.name)
		claim.save().submit()
		claim.reload()
		advance.reload()
		self.assertEqual(claim.status, "Paid")
		self.assertEqual(advance.status, "Claimed")

		for claim_advance in claim.advances:
			self.assertEqual(claim_advance.exchange_gain_loss, 2100)
		self.assertEqual(claim.total_exchange_gain_loss, 2100)

		journal = frappe.db.get_value(
			"Journal Entry Account",
			filters={"reference_type": "Expense Claim", "reference_name": claim.name, "docstatus": 1},
			fieldname="parent",
		)
		gain_loss_jv = frappe.get_doc("Journal Entry", journal)
		self.assertEqual(gain_loss_jv.voucher_type, "Exchange Gain Or Loss")
		self.assertEqual(gain_loss_jv.total_debit, 2100)
		self.assertEqual(gain_loss_jv.total_credit, 2100)

	def test_no_exchange_gain_loss_when_advance_exchange_rate_missing(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			get_advances_for_claim,
			make_employee_advance,
			make_payment_entry,
		)

		employee = make_employee("test_advance_claim_missing_exchange_rate@example.com", "_Test Company")
		advance = make_employee_advance(employee)
		self.assertEqual(advance.status, "Unpaid")

		make_payment_entry(advance, advance.advance_amount)
		advance.reload()
		self.assertEqual(advance.status, "Paid")

		claim = make_expense_claim(
			get_payable_account("_Test Company"),
			advance.advance_amount,
			advance.advance_amount,
			"_Test Company",
			"Travel Expenses - _TC",
			employee=employee,
			do_not_submit=True,
		)

		claim = get_advances_for_claim(claim, advance.name)
		for claim_advance in claim.advances:
			claim_advance.exchange_rate = 0

		claim.save().submit()
		claim.reload()

		for claim_advance in claim.advances:
			self.assertEqual(claim_advance.exchange_gain_loss, 0)
		self.assertEqual(claim.total_exchange_gain_loss, 0)
		self.assertFalse(claim.gain_loss_account)

	def test_expense_claim_status_as_payment_after_unreconciliation(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import make_payment_entry

		payable_account = get_payable_account(company_name)

		employee = frappe.db.get_value(
			"Employee",
			{"status": "Active", "company": company_name, "first_name": "test_employee1@expenseclaim.com"},
			"name",
		)
		if not employee:
			employee = make_employee("test_employee1@expenseclaim.com", company=company_name)

		expense_claim = make_expense_claim(payable_account, 300, 200, company_name, "Travel Expenses - _TC3")
		self.assertEqual(expense_claim.docstatus, 1)
		self.assertEqual(expense_claim.status, "Unpaid")

		pe = make_payment_entry(expense_claim, 200)
		expense_claim.reload()
		self.assertEqual(expense_claim.status, "Paid")

		unreconcile_doc = frappe.new_doc("Unreconcile Payment")
		unreconcile_doc.company = company_name
		unreconcile_doc.voucher_type = "Payment Entry"
		unreconcile_doc.voucher_no = pe.name
		unreconcile_doc.append(
			"allocations",
			{
				"account": "Travel Expenses - _TC3",
				"party_type": "Employee",
				"party": employee,
				"reference_doctype": "Expense Claim",
				"reference_name": expense_claim.name,
				"allocated_amount": 200,
				"unlinked": 1,
			},
		)
		unreconcile_doc.insert()
		unreconcile_doc.submit()

		expense_claim.reload()
		self.assertEqual(expense_claim.status, "Unpaid")

	def test_status_on_discard(self):
		payable_account = get_payable_account(company_name)
		expense_claim = make_expense_claim(
			payable_account, 300, 200, company_name, "Travel Expenses - _TC3", do_not_submit=True
		)
		expense_claim.insert()
		expense_claim.reload()
		self.assertEqual(expense_claim.status, "Draft")
		expense_claim.discard()
		expense_claim.reload()
		self.assertEqual(expense_claim.status, "Cancelled")

	def test_expense_claim_advance_payment_via_journal_entry(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			get_advances_for_claim,
			make_employee_advance,
			manual_journal_entry_for_advance,
		)

		payable_account = get_payable_account("_Test Company")
		claim = make_expense_claim(
			payable_account,
			1000,
			1000,
			"_Test Company",
			"Travel Expenses - _TC",
			do_not_submit=True,
		)

		advance = make_employee_advance(claim.employee)
		je = manual_journal_entry_for_advance(advance)
		je.submit()
		advance.reload()
		self.assertEqual(advance.status, "Paid")

		claim = get_advances_for_claim(claim, advance.name)
		claim.save().submit()
		claim.reload()
		advance.reload()

		self.assertEqual(claim.status, "Paid")
		self.assertEqual(advance.status, "Claimed")
		self.assertEqual(len(claim.advances), 1)

		advance_row = claim.advances[0]
		self.assertEqual(advance_row.employee_advance, advance.name)
		self.assertEqual(advance_row.reference_type, "Journal Entry")
		self.assertEqual(advance_row.reference_name, je.name)
		self.assertEqual(advance_row.advance_paid, 1000)
		self.assertEqual(advance_row.unclaimed_amount, 1000)
		self.assertEqual(advance_row.allocated_amount, 1000)

		claim.cancel()
		claim.reload()
		advance.reload()

		self.assertEqual(advance.status, "Paid")
		self.assertEqual(advance.claimed_amount, 0)

	def test_advance_cannot_be_settled_by_two_claims(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			get_advances_for_claim,
			make_employee_advance,
			make_payment_entry,
		)

		employee = make_employee("test_advance_double_claim@example.com", "_Test Company")
		advance = make_employee_advance(employee)
		make_payment_entry(advance)
		payable_account = get_payable_account("_Test Company")

		claims = []
		for _ in range(2):
			claim = make_expense_claim(
				payable_account,
				1000,
				1000,
				"_Test Company",
				"Travel Expenses - _TC",
				employee=employee,
				do_not_submit=True,
			)
			claims.append(get_advances_for_claim(claim, advance.name).save())

		claims[0].submit()
		claims[1].reload()
		self.assertRaises(frappe.ValidationError, claims[1].submit)

		advance.reload()
		self.assertEqual(advance.claimed_amount, 1000)
		self.assertEqual(advance.status, "Claimed")
		self.assertFalse(get_advances(claims[1], advance.name))

	def test_advance_allocation_ignores_client_unclaimed_amount(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			get_advances_for_claim,
			make_employee_advance,
			make_payment_entry,
		)

		employee = make_employee("test_advance_client_unclaimed@example.com", "_Test Company")
		advance = make_employee_advance(employee)
		make_payment_entry(advance)

		claim = make_expense_claim(
			get_payable_account("_Test Company"),
			3000,
			3000,
			"_Test Company",
			"Travel Expenses - _TC",
			employee=employee,
			do_not_submit=True,
		)
		claim = get_advances_for_claim(claim, advance.name)
		claim.advances[0].unclaimed_amount = 5000
		claim.advances[0].allocated_amount = 3000
		self.assertRaises(frappe.ValidationError, claim.save)

	def test_advance_return_is_applied_once_across_payments(self):
		from hrms.hr.doctype.employee_advance.employee_advance import make_return_entry
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			get_advances_for_claim,
			make_employee_advance,
			make_payment_entry,
		)

		employee = make_employee("test_advance_return_two_payments@example.com", "_Test Company")
		advance = make_employee_advance(employee)
		make_payment_entry(advance, 500)
		make_payment_entry(advance, 500)
		advance.reload()

		entry = frappe.get_doc(
			make_return_entry(
				employee=employee,
				company=advance.company,
				employee_advance_name=advance.name,
				return_amount=200,
				advance_account=advance.advance_account,
				mode_of_payment=advance.mode_of_payment,
				currency=advance.currency,
			)
		)
		entry.insert()
		entry.submit()

		claim = make_expense_claim(
			get_payable_account("_Test Company"),
			800,
			800,
			"_Test Company",
			"Travel Expenses - _TC",
			employee=employee,
			do_not_submit=True,
		)
		claim = get_advances_for_claim(claim, advance.name)
		self.assertEqual(sum(row.allocated_amount for row in claim.advances), 800)

		for row in claim.advances:
			row.allocated_amount = 400
		claim.save()
		claim.submit()

		advance.reload()
		self.assertEqual(advance.claimed_amount, 800)
		self.assertEqual(advance.status, "Partly Claimed and Returned")

	@HRMSTestSuite.change_settings("HR Settings", {"enable_multi_currency_expense_claim": 1})
	def test_multicurrency_gain_loss_clears_advance_account(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			create_advance_account,
			make_employee_advance,
			make_payment_entry,
		)

		advance_account = create_advance_account("Employee Advance (USD)", "USD")
		employee = make_employee(
			"test_gain_loss_two_advances@example.com",
			"_Test Company",
			salary_currency="USD",
			employee_advance_account=advance_account,
		)
		advances = [make_employee_advance(employee) for _ in range(2)]
		for advance in advances:
			make_payment_entry(advance, advance.advance_amount)
			advance.reload()

		payable_account = create_account(
			account_name="Payroll Payable (USD)",
			parent_account="Accounts Payable - _TC",
			company="_Test Company",
			account_currency="USD",
			account_type="Payable",
		)
		claim_account = create_account(
			account_name="Travel Expenses (USD)",
			parent_account="Indirect Expenses - _TC",
			company="_Test Company",
			account_currency="USD",
		)
		claim = make_expense_claim(
			payable_account,
			2000,
			2000,
			"_Test Company",
			claim_account,
			args={"currency": "USD", "exchange_rate": 65},
			employee=employee,
			do_not_submit=True,
		)
		rows = []
		for advance in advances:
			rows.extend(row.as_dict(no_default_fields=True) for row in get_advances(claim, advance.name))
		claim.advances = []
		for row in rows:
			claim.append("advances", row)
		claim.save().submit()
		claim.reload()

		base_paid = sum(flt(advance.base_paid_amount) for advance in advances)
		expected_gain_loss = flt(2000 * 65 - base_paid, claim.precision("total_exchange_gain_loss"))
		self.assertTrue(expected_gain_loss)
		self.assertEqual(claim.total_exchange_gain_loss, expected_gain_loss)
		for row in claim.advances:
			self.assertEqual(
				row.exchange_gain_loss,
				flt(
					row.base_allocated_amount - row.allocated_amount * row.exchange_rate,
					row.precision("exchange_gain_loss"),
				),
			)

		def balance(account):
			return frappe.db.sql(
				"""select ifnull(sum(debit - credit), 0), ifnull(sum(debit_in_account_currency - credit_in_account_currency), 0)
				from `tabGL Entry` where account=%s and party=%s and is_cancelled=0""",
				(account, employee),
			)[0]

		self.assertEqual(balance(advance_account), (0, 0))
		self.assertEqual(balance(payable_account), (0, 0))

		journal = frappe.db.get_value(
			"Journal Entry Account",
			{"reference_type": "Expense Claim", "reference_name": claim.name, "docstatus": 1},
			"parent",
		)
		self.assertTrue(journal)

		claim.cancel()
		self.assertEqual(frappe.db.get_value("Journal Entry", journal, "docstatus"), 2)
		self.assertEqual(balance(advance_account), (base_paid, 2000))
		self.assertEqual(balance(payable_account), (0, 0))

	def test_paid_claim_uses_selected_bank_account(self):
		from hrms.hr.utils import get_ec_matching_query

		claim = make_expense_claim(
			get_payable_account("_Test Company"),
			500,
			500,
			"_Test Company",
			"Travel Expenses - _TC",
			do_not_submit=True,
		)
		claim.update({"is_paid": 1, "mode_of_payment": "Cash", "bank_or_cash_account": "_Test Bank - _TC"})
		claim.submit()

		credits = frappe.get_all(
			"GL Entry",
			filters={"voucher_no": claim.name, "is_cancelled": 0, "credit": (">", 0)},
			pluck="account",
		)
		self.assertIn("_Test Bank - _TC", credits)
		self.assertNotIn("Cash - _TC", credits)

		def matches(company, amount, exact_match):
			query = get_ec_matching_query(
				"_Test Bank - _TC",
				company,
				exact_match,
				common_filters=frappe._dict(amount=amount, party=claim.employee),
			)
			return [d for d in query.run(as_dict=True) if d.name == claim.name]

		self.assertTrue(matches("_Test Company", 500, False))
		self.assertEqual(matches("_Test Company", 500, True)[0].paid_amount, 500)
		self.assertFalse(matches(company_name, 500, True))

	def test_expense_account_reset_for_user_without_account_access(self):
		from hrms.hr.doctype.expense_claim.expense_claim import get_expense_claim_account

		claim = make_expense_claim(
			get_payable_account("_Test Company"),
			500,
			500,
			"_Test Company",
			"_Test Bank - _TC",
			do_not_submit=True,
		)
		frappe.set_user(make_user("test_expense_account_reset@example.com", "Expense Approver"))
		claim.set_expense_account(validate=True)
		frappe.set_user("Administrator")

		self.assertEqual(
			claim.expenses[0].default_account,
			get_expense_claim_account("Travel", "_Test Company")["account"],
		)

	def test_journal_entry_cannot_overpay_claim_across_rows(self):
		claim = make_expense_claim(
			get_payable_account(company_name), 1000, 1000, company_name, "Travel Expenses - _TC3"
		)
		je = make_journal_entry(claim, do_not_submit=True)
		payable_row = je.accounts[0]
		payable_row.debit_in_account_currency = 600
		je.append(
			"accounts",
			{
				"account": payable_row.account,
				"debit_in_account_currency": 600,
				"reference_type": "Expense Claim",
				"reference_name": claim.name,
				"party_type": "Employee",
				"party": claim.employee,
				"cost_center": payable_row.cost_center,
			},
		)
		je.accounts[1].credit_in_account_currency = 1200
		self.assertRaises(frappe.ValidationError, je.submit)

	def test_unclaimed_amount_of_advances_paid_in_one_journal_entry(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			get_advances_for_claim,
			make_employee_advance,
			manual_journal_entry_for_advance,
		)

		payable_account = get_payable_account("_Test Company")
		claim = make_expense_claim(
			payable_account, 1000, 1000, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)
		advance = make_employee_advance(claim.employee)

		other_employee = make_employee("test_employee@shared.advance", "_Test Company")
		other_advance = make_employee_advance(other_employee)

		je = manual_journal_entry_for_advance(advance)
		je.accounts[1].credit_in_account_currency = 2000
		je.append(
			"accounts",
			{
				"account": other_advance.advance_account,
				"debit_in_account_currency": 1000,
				"reference_type": "Employee Advance",
				"reference_name": other_advance.name,
				"party_type": "Employee",
				"party": other_employee,
			},
		)
		je.submit()

		other_claim = make_expense_claim(
			payable_account,
			1000,
			1000,
			"_Test Company",
			"Travel Expenses - _TC",
			do_not_submit=True,
			employee=other_employee,
		)
		get_advances_for_claim(other_claim, other_advance.name).submit()

		claim = get_advances_for_claim(claim, advance.name)
		self.assertEqual(claim.advances[0].unclaimed_amount, 1000)

	def test_unreferenced_advance_claim(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			get_advances_for_claim,
			make_employee_advance,
			make_payment_entry,
		)

		payable_account = get_payable_account("_Test Company")
		claim = make_expense_claim(
			payable_account, 400, 400, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)
		advance = make_employee_advance(claim.employee)
		make_payment_entry(advance)
		claim = get_advances_for_claim(claim, advance.name, amount=400)
		claim.save()
		claim.submit()

		# claims made before v16 have no payment reference
		frappe.db.set_value(
			"Expense Claim Advance",
			claim.advances[0].name,
			{"reference_type": None, "reference_name": None},
		)

		new_claim = make_expense_claim(
			payable_account, 100, 100, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)
		new_claim.employee = claim.employee
		new_claim = get_advances_for_claim(new_claim, advance.name)
		self.assertEqual(new_claim.advances[0].unclaimed_amount, 600)
		self.assertEqual(new_claim.advances[0].allocated_amount, 600)

	def test_unreferenced_claims_across_payments(self):
		from hrms.hr.doctype.employee_advance.test_employee_advance import (
			get_advances_for_claim,
			make_employee_advance,
			make_payment_entry,
		)

		payable_account = get_payable_account("_Test Company")
		claim = make_expense_claim(
			payable_account, 700, 700, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)
		advance = make_employee_advance(claim.employee)
		make_payment_entry(advance, amount=500)
		make_payment_entry(advance, amount=500)
		claim = get_advances_for_claim(claim, advance.name)
		claim.advances[0].allocated_amount = 400
		claim.advances[1].allocated_amount = 300
		claim.save()
		claim.submit()

		# claims made before v16 have no payment reference
		for row in claim.advances:
			frappe.db.set_value(
				"Expense Claim Advance", row.name, {"reference_type": None, "reference_name": None}
			)

		referenced_claim = make_expense_claim(
			payable_account, 100, 100, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)
		referenced_claim.employee = claim.employee
		referenced_claim = get_advances_for_claim(referenced_claim, advance.name)
		# the first payment is fully used by the unreferenced claims, so only the second is offered
		self.assertEqual(len(referenced_claim.advances), 1)
		referenced_claim.advances[0].allocated_amount = 100
		referenced_claim.save()
		referenced_claim.submit()

		new_claim = make_expense_claim(
			payable_account, 100, 100, "_Test Company", "Travel Expenses - _TC", do_not_submit=True
		)
		new_claim.employee = claim.employee
		new_claim = get_advances_for_claim(new_claim, advance.name)
		self.assertEqual([row.unclaimed_amount for row in new_claim.advances], [200])
		self.assertEqual([row.allocated_amount for row in new_claim.advances], [200])


def get_payable_account(company):
	return get_default_account(company, PAYABLE)


def generate_taxes(company=None, rate=None) -> dict:
	company = company or company_name
	parent_account = frappe.db.get_value(
		"Account", filters={"account_name": "Duties and Taxes", "company": company}
	)
	account = create_account(
		company=company,
		account_name="Output Tax CGST",
		account_type="Tax",
		parent_account=parent_account,
	)

	cost_center = frappe.db.get_value("Company", company, "cost_center")

	return {
		"taxes": [
			{
				"account_head": account,
				"cost_center": cost_center,
				"rate": rate or 9,
				"description": "CGST",
			}
		]
	}


def make_expense_claim(
	payable_account,
	amount,
	sanctioned_amount,
	company,
	account,
	args=None,
	project=None,
	task_name=None,
	do_not_submit=False,
	taxes=None,
	employee=None,
	approval_status="Approved",
):
	if not employee:
		employee = frappe.db.get_value("Employee", {"status": "Active", "company": company})
		if not employee:
			employee = make_employee("test_employee@expenseclaim.com", company=company)

	currency, cost_center = frappe.db.get_value("Company", company, ["default_currency", "cost_center"])
	expense_claim = {
		"doctype": "Expense Claim",
		"employee": employee,
		"payable_account": payable_account,
		"approval_status": approval_status,
		"company": company,
		"currency": currency,
		"exchange_rate": 1,
		"expenses": [
			{
				"expense_type": "Travel",
				"default_account": account,
				"currency": currency,
				"amount": amount,
				"sanctioned_amount": sanctioned_amount,
				"cost_center": cost_center,
			}
		],
	}
	if taxes:
		expense_claim.update(taxes)

	if args:
		expense_claim.update(args)
	expense_claim = frappe.get_doc(expense_claim)

	if project:
		expense_claim.project = project
	if task_name:
		expense_claim.task = task_name

	if do_not_submit:
		return expense_claim
	expense_claim.submit()
	return expense_claim


def make_claim_payment_entry(expense_claim, amount):
	from hrms.overrides.employee_payment_entry import get_payment_entry_for_employee

	pe = get_payment_entry_for_employee("Expense Claim", expense_claim.name)
	pe.reference_no = "1"
	pe.reference_date = nowdate()
	pe.source_exchange_rate = 1
	pe.references[0].allocated_amount = amount
	pe.insert()
	pe.submit()

	return pe


def make_journal_entry(expense_claim, do_not_submit=False):
	from erpnext.accounts.doctype.journal_entry.journal_entry import get_default_bank_cash_account

	expense_claim = frappe.get_doc("Expense Claim", expense_claim.name)
	default_bank_cash_account = get_default_bank_cash_account(expense_claim.company, "Bank")
	if not default_bank_cash_account:
		default_bank_cash_account = get_default_bank_cash_account(expense_claim.company, "Cash")

	payable_amount = get_outstanding_amount_for_claim(expense_claim)

	je = frappe.new_doc("Journal Entry")
	je.voucher_type = "Bank Entry"
	je.company = expense_claim.company
	je.remark = "Payment against Expense Claim: " + expense_claim.name

	je.append(
		"accounts",
		{
			"account": expense_claim.payable_account,
			"debit_in_account_currency": payable_amount,
			"reference_type": "Expense Claim",
			"party_type": "Employee",
			"party": expense_claim.employee,
			"cost_center": erpnext.get_default_cost_center(expense_claim.company),
			"reference_name": expense_claim.name,
		},
	)

	je.append(
		"accounts",
		{
			"account": default_bank_cash_account.account,
			"credit_in_account_currency": payable_amount,
			"balance": default_bank_cash_account.balance,
			"account_currency": default_bank_cash_account.account_currency,
			"cost_center": erpnext.get_default_cost_center(expense_claim.company),
			"account_type": default_bank_cash_account.account_type,
		},
	)

	je.posting_date = nowdate()
	je.cheque_no = random_string(5)
	je.cheque_date = nowdate()

	if not do_not_submit:
		je.submit()
	return je


def create_payment_reconciliation(company, employee, payable_account):
	pr = frappe.new_doc("Payment Reconciliation")
	pr.company = company
	pr.party_type = "Employee"
	pr.party = employee
	pr.receivable_payable_account = payable_account
	pr.from_invoice_date = pr.to_invoice_date = pr.from_payment_date = pr.to_payment_date = nowdate()
	return pr


def allocate_using_payment_reconciliation(expense_claim, employee, journal_entry, payable_account):
	pr = create_payment_reconciliation(company_name, employee, payable_account)
	pr.get_unreconciled_entries()
	invoices = [x.as_dict() for x in pr.get("invoices") if x.invoice_number == expense_claim.name]
	payments = [x.as_dict() for x in pr.get("payments") if x.reference_name == journal_entry.name]

	pr.allocate_entries(frappe._dict({"invoices": invoices, "payments": payments}))
	pr.reconcile()


def create_project(project_name, **args):
	project = frappe.db.exists("Project", {"project_name": project_name})
	if project:
		return project

	doc = frappe.new_doc("Project")
	doc.project_name = project_name
	doc.update(args)
	doc.insert()
	return doc.name
