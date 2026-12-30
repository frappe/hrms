# Copyright (c) 2020, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.utils import add_days, add_months, floor, flt, get_datetime, get_first_day, getdate

from erpnext.accounts.default_accounts import BANK, get_default_account
from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.attendance.attendance import mark_attendance
from hrms.hr.doctype.expense_claim.test_expense_claim import get_payable_account
from hrms.hr.doctype.holiday_list_assignment.test_holiday_list_assignment import assign_holiday_list
from hrms.payroll.doctype.salary_slip.test_salary_slip import (
	make_deduction_salary_component,
	make_earning_salary_component,
	make_employee_salary_slip,
	make_holiday_list,
)
from hrms.payroll.doctype.salary_structure.salary_structure import make_salary_slip
from hrms.tests.utils import HRMSTestSuite


class TestGratuity(HRMSTestSuite):
	def setUp(self):
		for dt in ["Gratuity", "Salary Slip", "Additional Salary"]:
			frappe.db.delete(dt)

		self.date_of_joining = add_days(getdate(), -(6 * 365))
		self.relieving_date = getdate()
		self.employee = make_employee(
			"test_employee_gratuity@salary.com",
			company="_Test Company",
			date_of_joining=self.date_of_joining,
			relieving_date=self.relieving_date,
		)

		make_earning_salary_component(setup=True, test_tax=True, company_list=["_Test Company"])
		make_deduction_salary_component(setup=True, test_tax=True, company_list=["_Test Company"])
		make_holiday_list()

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_gratuity_based_on_current_slab_via_additional_salary(self):
		"""
		Range	|	Fraction
		5-0		|	1
		"""
		sal_slip = create_salary_slip(self.employee)

		rule = setup_gratuity_rule("Rule Under Unlimited Contract on termination (UAE)")
		gratuity = create_gratuity(pay_via_salary_slip=1, employee=self.employee, rule=rule.name)

		# work experience calculation
		employee_total_workings_days = (
			get_datetime(self.relieving_date) - get_datetime(self.date_of_joining)
		).days
		experience = floor(employee_total_workings_days / rule.total_working_days_per_year)
		self.assertEqual(gratuity.current_work_experience, experience)

		# amount calculation
		component_amount = frappe.get_all(
			"Salary Detail",
			filters={
				"docstatus": 1,
				"parent": sal_slip.name,
				"parentfield": "earnings",
				"salary_component": "Basic Salary",
			},
			fields=["amount"],
			limit=1,
		)
		gratuity_amount = component_amount[0].amount * experience
		self.assertEqual(flt(gratuity_amount, 2), flt(gratuity.amount, 2))

		# additional salary creation (Pay via salary slip)
		self.assertTrue(frappe.db.exists("Additional Salary", {"ref_docname": gratuity.name}))

		# gratuity should be marked "Paid" on the next salary slip submission
		salary_slip = make_salary_slip("Test Gratuity", employee=self.employee)
		salary_slip.posting_date = getdate()
		salary_slip.insert()
		salary_slip.submit()

		gratuity.reload()
		self.assertEqual(gratuity.status, "Paid")

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_gratuity_based_on_all_previous_slabs_via_payment_entry(self):
		"""
		Range   |   Fraction
		0-3     |   0.5
		3-6     |   1.0
		6-9		|	1.5
		"""
		from hrms.overrides.employee_payment_entry import get_payment_entry_for_employee

		sal_slip = create_salary_slip(self.employee)

		rule = setup_gratuity_rule("Rule Under Limited Contract (UAE)")
		rule.gratuity_rule_slabs = []
		for slab in [
			{"from_year": 0, "to_year": 3, "fraction_of_applicable_earnings": 0.5},
			{"from_year": 3, "to_year": 6, "fraction_of_applicable_earnings": 1.0},
			{"from_year": 6, "to_year": 9, "fraction_of_applicable_earnings": 1.5},
		]:
			new_slab = frappe.get_doc(
				{
					"doctype": "Gratuity Rule Slab",
					"from_year": slab["from_year"],
					"to_year": slab["to_year"],
					"fraction_of_applicable_earnings": slab["fraction_of_applicable_earnings"],
					"parent": rule.name,
					"parentfield": "gratuity_rule_slabs",
					"parenttype": "Gratuity Rule",
				}
			)
			rule.append("gratuity_rule_slabs", new_slab)
		rule.save()
		rule.reload()

		set_mode_of_payment_account()

		gratuity = create_gratuity(
			expense_account="Payment Account - _TC",
			mode_of_payment="Cash",
			employee=self.employee,
			rule=rule.name,
		)

		# work experience calculation
		employee_total_workings_days = (
			get_datetime(self.relieving_date) - get_datetime(self.date_of_joining)
		).days
		experience = floor(employee_total_workings_days / rule.total_working_days_per_year)
		self.assertEqual(gratuity.current_work_experience, experience)

		# amount calculation
		component_amount = frappe.get_all(
			"Salary Detail",
			filters={
				"docstatus": 1,
				"parent": sal_slip.name,
				"parentfield": "earnings",
				"salary_component": "Basic Salary",
			},
			fields=["amount"],
			limit=1,
		)

		gratuity_amount = ((3 * 0.5) + (3 * 1.0)) * component_amount[0].amount
		self.assertEqual(flt(gratuity_amount, 2), flt(gratuity.amount, 2))
		self.assertEqual(gratuity.status, "Unpaid")

		pe = get_payment_entry_for_employee("Gratuity", gratuity.name)
		pe.reference_no = "123467"
		pe.reference_date = getdate()
		pe.submit()

		gratuity.reload()
		self.assertEqual(gratuity.status, "Paid")
		self.assertEqual(flt(gratuity.paid_amount, 2), flt(gratuity.amount, 2))

		pe.cancel()
		gratuity.reload()
		self.assertEqual(gratuity.status, "Unpaid")
		self.assertEqual(gratuity.paid_amount, 0)

	@HRMSTestSuite.change_settings(
		"Payroll Settings",
		{
			"payroll_based_on": "Attendance",
			"consider_unmarked_attendance_as": "Present",
			"include_holidays_in_total_working_days": True,
		},
	)
	def test_gratuity_amount_consistent_irrespective_of_payment_days(self):
		date = getdate("2024-01-01")
		create_salary_slip(self.employee, date)

		rule = setup_gratuity_rule("Rule Under Limited Contract (UAE)")
		rule.work_experience_calculation_function = "Round off Work Experience"
		rule.save()
		set_mode_of_payment_account()

		gratuity = create_gratuity(
			expense_account="Payment Account - _TC", mode_of_payment="Cash", employee=self.employee
		)
		self.assertEqual(gratuity.amount, 190000.0)

		# gratuity amount should be unaffected inspite of marking the employee absent for a day
		frappe.db.delete("Gratuity", gratuity.name)
		mark_attendance(self.employee, date, "Absent")
		gratuity = create_gratuity(
			expense_account="Payment Account - _TC", mode_of_payment="Cash", employee=self.employee
		)
		self.assertEqual(gratuity.amount, 190000.0)

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_settle_gratuity_via_fnf_statement(self):
		from hrms.hr.doctype.full_and_final_statement.test_full_and_final_statement import (
			create_full_and_final_statement,
		)

		create_salary_slip(self.employee)
		setup_gratuity_rule("Rule Under Limited Contract (UAE)")
		set_mode_of_payment_account()

		# create gratuity
		gratuity = create_gratuity(
			expense_account="Payment Account - _TC", mode_of_payment="Cash", employee=self.employee
		)
		gratuity.reload()

		# create Full and Final Statement and add gratuity as Payables
		fnf = create_full_and_final_statement(self.employee)
		fnf.payables = []
		fnf.receivables = []
		fnf.append(
			"payables",
			{
				"component": "Gratuity",
				"reference_document_type": "Gratuity",
				"reference_document": gratuity.name,
				"amount": gratuity.amount,
				"account": gratuity.payable_account,
				"status": "Settled",
			},
		)
		fnf.submit()

		jv = fnf.create_journal_entry()
		jv.accounts[1].account = get_default_account("_Test Company", BANK) or "_Test Bank - _TC"
		jv.cheque_no = "123456"
		jv.cheque_date = getdate()
		jv.save()
		jv.submit()

		gratuity.reload()
		self.assertEqual(gratuity.status, "Paid")

		jv.cancel()
		gratuity.reload()
		self.assertEqual(gratuity.status, "Unpaid")

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_fnf_settles_outstanding_gratuity_after_partial_payment(self):
		from hrms.hr.doctype.full_and_final_statement.full_and_final_statement import (
			get_account_and_amount,
		)
		from hrms.hr.doctype.full_and_final_statement.test_full_and_final_statement import (
			create_full_and_final_statement,
		)
		from hrms.overrides.employee_payment_entry import get_payment_entry_for_employee

		create_salary_slip(self.employee)
		setup_gratuity_rule("Rule Under Limited Contract (UAE)")
		set_mode_of_payment_account()
		gratuity = create_gratuity(
			expense_account="Payment Account - _TC", mode_of_payment="Cash", employee=self.employee
		)

		partial_amount = flt(gratuity.amount / 4, 2)
		pe = get_payment_entry_for_employee(gratuity.doctype, gratuity.name, party_amount=partial_amount)
		pe.reference_no = "1"
		pe.reference_date = getdate()
		pe.submit()

		account, outstanding = get_account_and_amount("Gratuity", gratuity.name, "_Test Company")
		self.assertEqual(account, gratuity.payable_account)
		self.assertEqual(flt(outstanding, 2), flt(gratuity.amount - partial_amount, 2))

		fnf = create_full_and_final_statement(self.employee)
		fnf.payables = []
		fnf.receivables = []
		row = {
			"component": "Gratuity",
			"reference_document_type": "Gratuity",
			"reference_document": gratuity.name,
			"amount": gratuity.amount,
			"account": account,
			"status": "Settled",
		}
		fnf.append("payables", row)
		self.assertRaises(frappe.ValidationError, fnf.save)

		fnf.reload()
		fnf.payables = []
		fnf.receivables = []
		fnf.append("payables", {**row, "amount": outstanding})
		fnf.submit()

		jv = fnf.create_journal_entry()
		jv.accounts[1].account = "_Test Bank - _TC"
		jv.cheque_no = "123456"
		jv.cheque_date = getdate()
		jv.submit()

		gratuity.reload()
		self.assertEqual(flt(gratuity.paid_amount, 2), flt(gratuity.amount, 2))
		self.assertEqual(gratuity.status, "Paid")

		jv.cancel()
		gratuity.reload()
		self.assertEqual(flt(gratuity.paid_amount, 2), partial_amount)
		self.assertEqual(gratuity.status, "Unpaid")

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_gratuity_paid_via_salary_slip_cannot_be_settled_in_fnf(self):
		from hrms.hr.doctype.full_and_final_statement.test_full_and_final_statement import (
			create_full_and_final_statement,
		)

		create_salary_slip(self.employee)
		rule = setup_gratuity_rule("Rule Under Unlimited Contract on termination (UAE)")
		gratuity = create_gratuity(pay_via_salary_slip=1, employee=self.employee, rule=rule.name)

		fnf = create_full_and_final_statement(self.employee)
		fnf.payables = []
		fnf.append(
			"payables",
			{
				"component": "Gratuity",
				"reference_document_type": "Gratuity",
				"reference_document": gratuity.name,
				"amount": gratuity.amount,
				"account": get_payable_account("_Test Company"),
				"status": "Settled",
			},
		)
		self.assertRaises(frappe.ValidationError, fnf.save)

	def test_status_on_discard(self):
		create_salary_slip(self.employee)
		setup_gratuity_rule("Rule Under Limited Contract (UAE)")
		set_mode_of_payment_account()
		# create gratuity
		gratuity = create_gratuity(
			do_not_submit=True,
			expense_account="Payment Account - _TC",
			mode_of_payment="Cash",
			employee=self.employee,
		)
		gratuity.discard()
		gratuity.reload()
		self.assertEqual(gratuity.status, "Cancelled")

	def test_duplicate_gratuity_rejected(self):
		create_salary_slip(self.employee)
		setup_gratuity_rule("Rule Under Limited Contract (UAE)")
		set_mode_of_payment_account()
		create_gratuity(
			expense_account="Payment Account - _TC", mode_of_payment="Cash", employee=self.employee
		)

		self.assertRaisesRegex(
			frappe.ValidationError,
			"already exists",
			create_gratuity,
			expense_account="Payment Account - _TC",
			mode_of_payment="Cash",
			employee=self.employee,
		)

	def test_lwp_and_half_days_reduce_service_days(self):
		setup_gratuity_rule("Rule Under Limited Contract (UAE)")
		gratuity = frappe.new_doc("Gratuity")
		gratuity.employee = self.employee
		gratuity.gratuity_rule = "Rule Under Limited Contract (UAE)"

		calendar_days = (get_datetime(self.relieving_date) - get_datetime(self.date_of_joining)).days
		base = add_days(self.relieving_date, -30)
		mark_attendance(self.employee, base, "On Leave", leave_type="_Test Leave Type LWP")
		mark_attendance(self.employee, add_days(base, 1), "On Leave", leave_type="_Test Leave Type LWP")
		half_day = mark_attendance(
			self.employee,
			add_days(base, 2),
			"Half Day",
			leave_type="_Test Leave Type LWP",
		)
		mark_attendance(self.employee, add_days(base, 3), "Absent")

		with self.change_settings("Payroll Settings", {"payroll_based_on": "Leave"}):
			self.assertEqual(gratuity.get_total_working_days(), calendar_days - 2.5)
		with self.change_settings("Payroll Settings", {"payroll_based_on": "Attendance"}):
			# no leave application, so the other half of the half day is marked absent
			self.assertEqual(gratuity.get_total_working_days(), calendar_days - 4)
			frappe.db.set_value("Attendance", half_day, "half_day_status", "Present")
			self.assertEqual(gratuity.get_total_working_days(), calendar_days - 3.5)

	def test_round_off_work_experience_rounds_half_up(self):
		rule = setup_gratuity_rule("Rule Under Limited Contract (UAE)")
		rule.work_experience_calculation_function = "Round off Work Experience"
		rule.minimum_year_for_gratuity = 0
		rule.total_working_days_per_year = 365
		rule.save()

		gratuity = frappe.new_doc("Gratuity")
		gratuity.employee = self.employee
		gratuity.gratuity_rule = rule.name
		for days, expected in ((4.5 * 365, 5), (5.5 * 365, 6)):
			with self.subTest(days=days):
				gratuity.get_total_working_days = lambda days=days: days
				self.assertEqual(gratuity.get_work_experience(), expected)

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_cancel_gratuity_paid_via_salary_slip(self):
		create_salary_slip(self.employee)
		rule = setup_gratuity_rule("Rule Under Unlimited Contract on termination (UAE)")
		gratuity = create_gratuity(pay_via_salary_slip=1, employee=self.employee, rule=rule.name)
		additional_salary = frappe.db.get_value("Additional Salary", {"ref_docname": gratuity.name})

		gratuity.cancel()

		self.assertEqual(gratuity.status, "Cancelled")
		self.assertEqual(frappe.db.get_value("Additional Salary", additional_salary, "docstatus"), 2)

	def test_uae_rules_use_exact_completed_years(self):
		from hrms.regional.united_arab_emirates.setup import get_gratuity_rules

		for rule in get_gratuity_rules():
			doc = frappe.get_doc(rule)
			self.assertEqual(doc.work_experience_calculation_function, "Take Exact Completed Years")


def setup_gratuity_rule(name: str) -> dict:
	from hrms.regional.united_arab_emirates.setup import setup

	if not frappe.db.exists("Gratuity Rule", name):
		setup()

	rule = frappe.get_doc("Gratuity Rule", name)
	rule.applicable_earnings_component = []
	rule.append("applicable_earnings_component", {"salary_component": "Basic Salary"})
	rule.save()

	return rule


def create_gratuity(do_not_submit=False, **args):
	if args:
		args = frappe._dict(args)
	gratuity = frappe.new_doc("Gratuity")
	gratuity.employee = args.employee
	gratuity.posting_date = getdate()
	gratuity.gratuity_rule = args.rule or "Rule Under Limited Contract (UAE)"
	gratuity.pay_via_salary_slip = args.pay_via_salary_slip or 0
	if gratuity.pay_via_salary_slip:
		gratuity.payroll_date = getdate()
		gratuity.salary_component = "Performance Bonus"
	else:
		gratuity.expense_account = args.expense_account or "Payment Account - _TC"
		gratuity.payable_account = args.payable_account or get_payable_account("_Test Company")
		gratuity.mode_of_payment = args.mode_of_payment or "Cash"
		gratuity.cost_center = args.cost_center or "Main - _TC"

	gratuity.save()
	if do_not_submit:
		return gratuity
	gratuity.submit()

	return gratuity


def set_mode_of_payment_account():
	if not frappe.db.exists("Account", "Payment Account - _TC"):
		mode_of_payment = create_account()

	mode_of_payment = frappe.get_doc("Mode of Payment", "Cash")

	mode_of_payment.accounts = []
	mode_of_payment.append("accounts", {"company": "_Test Company", "default_account": "_Test Bank - _TC"})
	mode_of_payment.save()


def create_account():
	return frappe.get_doc(
		{
			"doctype": "Account",
			"company": "_Test Company",
			"account_name": "Payment Account",
			"root_type": "Asset",
			"report_type": "Balance Sheet",
			"currency": "INR",
			"parent_account": "Bank Accounts - _TC",
			"account_type": "Bank",
		}
	).insert()


def create_salary_slip(employee, posting_date=None):
	posting_date = posting_date or get_first_day(add_months(getdate(), -1))
	salary_slip = make_employee_salary_slip(employee, "Monthly", "Test Gratuity", posting_date=posting_date)
	salary_slip.start_date = posting_date
	salary_slip.end_date = None
	salary_slip.submit()

	return salary_slip
