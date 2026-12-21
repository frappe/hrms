# Copyright (c) 2017, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Abs, Sum
from frappe.utils import flt, get_link_to_form, nowdate

import erpnext
from erpnext.accounts.doctype.journal_entry.journal_entry import get_default_bank_cash_account

import hrms
from hrms.hr.utils import validate_active_employee


class EmployeeAdvanceOverPayment(frappe.ValidationError):
	pass


class EmployeeAdvance(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		advance_account: DF.Link | None
		advance_amount: DF.Currency
		amended_from: DF.Link | None
		base_paid_amount: DF.Currency
		claimed_amount: DF.Currency
		company: DF.Link
		currency: DF.Link
		department: DF.Link | None
		employee: DF.Link
		employee_name: DF.ReadOnly | None
		mode_of_payment: DF.Link | None
		naming_series: DF.Literal["HR-EAD-.YYYY.-"]
		paid_amount: DF.Currency
		pending_amount: DF.Currency
		posting_date: DF.Date
		purpose: DF.SmallText
		repay_unclaimed_amount_from_salary: DF.Check
		return_amount: DF.Currency
		status: DF.Literal[
			"Draft",
			"Paid",
			"Partially Paid",
			"Unpaid",
			"Claimed",
			"Returned",
			"Partly Claimed and Returned",
			"Cancelled",
		]
	# end: auto-generated types

	def onload(self):
		if self.docstatus == 1:
			self.set_onload("pending_scheduled_return", get_pending_scheduled_return(self.name))

	def validate(self):
		validate_active_employee(self.employee)
		self.validate_advance_amount()
		self.validate_advance_account_currency()
		self.validate_advance_account_type()
		self.reset_settlement_amounts()
		self.set_status()
		self.set_pending_amount()

	def before_submit(self):
		if not self.get("advance_account"):
			default_advance_account = frappe.db.get_value(
				"Company", self.company, "default_employee_advance_account"
			)
			same_currency = self.currency == erpnext.get_company_currency(self.company)

			if default_advance_account and same_currency:
				self.advance_account = default_advance_account
				return

			if not same_currency:
				frappe.throw(
					_("Please set the Advance Account {0} or in {1}").format(
						get_link_to_form("Employee Advance", self.name + "#advance_account", _("here")),
						get_link_to_form("Employee", self.employee + "#salary_information", self.employee),
					),
					title=_("Advance Account Required"),
				)

			frappe.throw(
				_(
					"Advance Account is mandatory. Please set the {0} in the Company {1} and submit this document."
				).format(
					get_link_to_form(
						"Company", self.company + "#hr_and_payroll_tab", "Default Employee Advance Account"
					),
					frappe.bold(self.company),
				),
				title=_("Missing Advance Account"),
			)

	def on_cancel(self):
		self.ignore_linked_doctypes = ("GL Entry", "Payment Ledger Entry", "Advance Payment Ledger Entry")
		self.check_linked_payment_entry()
		self.set_status(update=True)

	def on_update(self):
		self.publish_update()

	def after_delete(self):
		self.publish_update()

	def publish_update(self):
		employee_user = frappe.db.get_value("Employee", self.employee, "user_id", cache=True)
		hrms.refetch_resource("hrms:employee_advance_balance", employee_user)

	def validate_advance_amount(self):
		if flt(self.advance_amount) <= 0:
			frappe.throw(_("Advance Amount must be greater than zero."))

	def reset_settlement_amounts(self):
		self.paid_amount = self.base_paid_amount = self.claimed_amount = self.return_amount = 0

	def validate_advance_account_type(self):
		if not self.advance_account:
			return

		account_type = frappe.db.get_value("Account", self.advance_account, "account_type")
		if not account_type or (account_type != "Receivable"):
			frappe.throw(
				_("Employee advance account {0} should be of type {1}.").format(
					get_link_to_form("Account", self.advance_account), frappe.bold(_("Receivable"))
				)
			)

	def validate_advance_account_currency(self):
		if self.currency and self.advance_account:
			account_currency = frappe.db.get_value("Account", self.advance_account, "account_currency")
			if self.currency != account_currency:
				frappe.throw(
					_(
						"Advance Account {} currency should be same as Salary Currency of Employee {}. Please select same currency Advance Account"
					).format(frappe.bold(self.advance_account), frappe.bold(self.employee))
				)

	def set_status(self, update=False):
		precision = self.precision("paid_amount")
		total_amount = flt(flt(self.claimed_amount) + flt(self.return_amount), precision)
		status = None

		if self.docstatus == 0:
			status = "Draft"
		elif self.docstatus == 1:
			if flt(self.claimed_amount) > 0 and flt(self.claimed_amount, precision) == flt(
				self.paid_amount, precision
			):
				status = "Claimed"
			elif flt(self.return_amount) > 0 and flt(self.return_amount, precision) == flt(
				self.paid_amount, precision
			):
				status = "Returned"
			elif (
				flt(self.claimed_amount) > 0
				and (flt(self.return_amount) > 0)
				and total_amount == flt(self.paid_amount, precision)
			):
				status = "Partly Claimed and Returned"
			elif flt(self.paid_amount) > 0 and flt(self.advance_amount, precision) == flt(
				self.paid_amount, precision
			):
				status = "Paid"
			elif flt(self.paid_amount) > 0:
				status = "Partially Paid"
			else:
				status = "Unpaid"
		elif self.docstatus == 2:
			status = "Cancelled"

		if update:
			self.db_set("status", status)
			self.publish_update()
			self.notify_update()
		else:
			self.status = status

	def on_discard(self):
		self.db_set("status", "Cancelled")

	def set_total_advance_paid(self):
		aple = frappe.qb.DocType("Advance Payment Ledger Entry")

		account_type = frappe.get_value("Account", self.advance_account, "account_type")

		if account_type == "Receivable":
			paid_amount_condition = aple.amount > 0
			returned_amount_condition = aple.amount < 0
		elif account_type == "Payable":
			paid_amount_condition = aple.amount < 0
			returned_amount_condition = aple.amount > 0
		else:
			frappe.throw(
				_("Employee advance account {0} should be of type {1}.").format(
					get_link_to_form("Account", self.advance_account),
					frappe.bold(_("Receivable")),
				)
			)

		aple_paid_amount = (
			frappe.qb.from_(aple)
			.select(Abs(Sum(aple.amount)).as_("paid_amount"))
			.select(Abs(Sum(aple.base_amount)).as_("base_paid_amount"))
			.where(
				(aple.company == self.company)
				& (aple.delinked == 0)
				& (aple.against_voucher_type == self.doctype)
				& (aple.against_voucher_no == self.name)
				& (paid_amount_condition)
				& (aple.event == "Submit")
			)
		).run(as_dict=True)[0] or {}
		paid_amount = aple_paid_amount.get("paid_amount") or 0

		return_amount = (
			frappe.qb.from_(aple)
			.select(Abs(Sum(aple.amount)).as_("return_amount"))
			.where(
				(aple.company == self.company)
				& (aple.delinked == 0)
				& (aple.against_voucher_type == self.doctype)
				& (aple.against_voucher_no == self.name)
				& (aple.voucher_type != "Expense Claim")
				& (returned_amount_condition)
			)
		).run(as_dict=True)[0].return_amount or 0

		precision = self.precision("paid_amount")
		paid_amount = flt(paid_amount, precision)
		if paid_amount > flt(self.advance_amount, precision):
			frappe.throw(
				_("Row {0}# Paid Amount cannot be greater than requested advance amount"),
				EmployeeAdvanceOverPayment,
			)

		precision = self.precision("return_amount")
		return_amount = flt(return_amount, precision)

		if return_amount > 0 and return_amount > flt(paid_amount - self.claimed_amount, precision):
			frappe.throw(_("Return amount cannot be greater than unclaimed amount"))

		self.db_set("paid_amount", paid_amount)
		self.db_set("return_amount", return_amount)
		self.set_status(update=True)
		self.set_pending_amount(update=True)

		base_paid_amount = aple_paid_amount.get("base_paid_amount") or 0
		self.db_set("base_paid_amount", base_paid_amount)

	def update_claimed_amount(self):
		ec = frappe.qb.DocType("Expense Claim")
		eca = frappe.qb.DocType("Expense Claim Advance")

		claimed_amount = (
			frappe.qb.from_(ec)
			.join(eca)
			.on(ec.name == eca.parent)
			.select(Sum(eca.allocated_amount))
			.where(
				(eca.employee_advance == self.name)
				& (eca.allocated_amount > 0)
				& (ec.approval_status == "Approved")
				& (ec.docstatus == 1)
			)
		).run()[0][0] or 0

		precision = self.precision("claimed_amount")
		claimable_amount = flt(flt(self.paid_amount) - flt(self.return_amount), precision)
		if flt(claimed_amount, precision) > claimable_amount:
			frappe.throw(
				_(
					"Claimed amount {0} cannot be greater than the claimable amount {1} of Employee Advance {2}"
				).format(flt(claimed_amount, precision), claimable_amount, frappe.bold(self.name))
			)

		frappe.db.set_value("Employee Advance", self.name, "claimed_amount", flt(claimed_amount))
		self.reload()
		self.set_status(update=True)

	def set_pending_amount(self, update=False):
		Advance = frappe.qb.DocType("Employee Advance")
		pending_amount = (
			frappe.qb.from_(Advance)
			.select(Sum(Advance.advance_amount - Advance.paid_amount))
			.where(
				(Advance.employee == self.employee)
				& (Advance.company == self.company)
				& (Advance.currency == self.currency)
				& (Advance.name != self.name)
				& (Advance.docstatus == 1)
				& (Advance.posting_date <= self.posting_date)
				& (Advance.status.isin(["Unpaid", "Partially Paid"]))
			)
		).run()[0][0] or 0.0

		if update:
			self.db_set("pending_amount", pending_amount)
		else:
			self.pending_amount = pending_amount

	def check_linked_payment_entry(self):
		from erpnext.accounts.utils import (
			remove_ref_doc_link_from_pe,
			update_accounting_ledgers_after_reference_removal,
		)

		if frappe.db.get_single_value("HR Settings", "unlink_payment_on_cancellation_of_employee_advance"):
			remove_ref_doc_link_from_pe(self.doctype, self.name)
			update_accounting_ledgers_after_reference_removal(self.doctype, self.name)


@frappe.whitelist()
def create_return_through_additional_salary(doc: str | dict | Document) -> Document:
	import json

	if isinstance(doc, str):
		doc = frappe._dict(json.loads(doc))

	doc = frappe.get_doc("Employee Advance", doc.get("name"))
	doc.check_permission("read")
	balance = get_advance_return_balance(doc)

	additional_salary = frappe.new_doc("Additional Salary")
	additional_salary.employee = doc.employee
	additional_salary.currency = doc.currency
	additional_salary.overwrite_salary_structure_amount = 0
	additional_salary.amount = max(0, balance.remaining_return_amount)
	additional_salary.company = doc.company
	additional_salary.ref_doctype = doc.doctype
	additional_salary.ref_docname = doc.name

	return additional_salary


@frappe.whitelist()
def make_return_entry(
	employee: str,
	company: str,
	employee_advance_name: str,
	return_amount: str | float,
	advance_account: str,
	currency: str,
	mode_of_payment: str | None = None,
	bank_account: str | None = None,
) -> dict:
	advance = frappe.get_doc("Employee Advance", employee_advance_name)
	advance.check_permission("read")
	frappe.has_permission("Journal Entry", "create", throw=True)

	# the return is built from the advance itself, not from caller-supplied values
	employee, company, currency = advance.employee, advance.company, advance.currency
	advance_account, mode_of_payment = advance.advance_account, advance.mode_of_payment
	if bank_account:
		validate_return_bank_account(bank_account, advance)

	bank_cash_account = get_same_currency_bank_cash_account(company, currency, mode_of_payment, bank_account)

	if not (bank_cash_account.get("account") or bank_cash_account.get("name")):
		frappe.msgprint(
			_(
				"Couldn't automatically pick a Bank/Cash Account for this return. Please set one in the"
				" Accounting Entries below, or set a Default Cash Account in the {0} to avoid this next"
				" time."
			).format(get_link_to_form("Company", company + "#accounts_tab", _("Company"))),
			title=_("Bank/Cash Account Not Set"),
			indicator="orange",
		)

	advance_account_currency = frappe.db.get_value("Account", advance_account, "account_currency")

	je = frappe.new_doc("Journal Entry")
	je.posting_date = nowdate()
	je.voucher_type = get_voucher_type(mode_of_payment)
	je.company = company
	je.remark = "Return against Employee Advance: " + employee_advance_name
	je.multi_currency = 1 if advance_account_currency != erpnext.get_company_currency(company) else 0

	advance_account_amount = flt(return_amount)

	je.append(
		"accounts",
		{
			"account": advance_account,
			"credit_in_account_currency": advance_account_amount,
			"account_currency": advance_account_currency,
			"reference_type": "Employee Advance",
			"reference_name": employee_advance_name,
			"party_type": "Employee",
			"party": employee,
			"is_advance": "Yes",
			"cost_center": erpnext.get_default_cost_center(company),
		},
	)

	bank_amount = flt(return_amount)
	je.append(
		"accounts",
		{
			"account": bank_cash_account.account or bank_cash_account.name,
			"debit_in_account_currency": bank_amount,
			"account_currency": bank_cash_account.account_currency,
			"account_type": bank_cash_account.account_type,
			"cost_center": erpnext.get_default_cost_center(company),
		},
	)

	return je.as_dict()


def validate_return_bank_account(account: str, advance: Document) -> None:
	frappe.has_permission("Account", "select", account, throw=True)
	details = frappe.db.get_value(
		"Account", account, ["company", "account_currency", "account_type", "is_group"], as_dict=True
	)
	if (
		not details
		or details.company != advance.company
		or details.account_currency != advance.currency
		or details.account_type not in ("Bank", "Cash")
		or details.is_group
	):
		frappe.throw(
			_("Bank/Cash Account {0} must be a {1} Bank or Cash account of company {2}").format(
				frappe.bold(account), frappe.bold(advance.currency), frappe.bold(advance.company)
			)
		)


def get_same_currency_bank_cash_account(company, currency, mode_of_payment=None, account=None):
	company_currency = erpnext.get_company_currency(company)
	if currency == company_currency:
		return get_default_bank_cash_account(
			company,
			account_type="Cash",
			mode_of_payment=None if account else mode_of_payment,
			account=account,
		)

	if not account and mode_of_payment:
		from erpnext.accounts.doctype.sales_invoice.services.pos import get_bank_cash_account

		account = get_bank_cash_account(mode_of_payment, company).get("account")

	if not account:
		accounts = frappe.get_all(
			"Account",
			filters={
				"company": company,
				"account_currency": currency,
				"account_type": ["in", ["Cash", "Bank"]],
				"is_group": 0,
			},
			limit=1,
		)
		if not accounts:
			frappe.throw(
				_("No Bank/Cash Account found for currency {0}. Please create one under company {1}.").format(
					frappe.bold(currency), company
				),
				title=_("Account Not Found"),
			)
		account = accounts[0].name
	return frappe.get_cached_value(
		"Account", account, ["name", "account_currency", "account_type"], as_dict=True
	)


def get_voucher_type(mode_of_payment=None):
	voucher_type = "Cash Entry"

	if mode_of_payment:
		mode_of_payment_type = frappe.get_cached_value("Mode of Payment", mode_of_payment, "type")
		if mode_of_payment_type == "Bank":
			voucher_type = "Bank Entry"

	return voucher_type


@frappe.whitelist()
def get_employee_advance_return(employee_advance: str):
	frappe.has_permission("Employee Advance", ptype="read", doc=employee_advance, throw=True)

	balance = get_advance_return_balance(frappe.get_doc("Employee Advance", employee_advance))

	return {
		"total_return_scheduled": balance.pending_scheduled_amount,
		"has_return_scheduled": bool(balance.pending_scheduled_amount),
	}


def get_advance_return_balance(advance, exclude_additional_salary: str | None = None) -> frappe._dict:
	precision = advance.precision("return_amount")

	AdditionalSalary = frappe.qb.DocType("Additional Salary")
	query = (
		frappe.qb.from_(AdditionalSalary)
		.select(AdditionalSalary.name, AdditionalSalary.amount)
		.where(
			(AdditionalSalary.ref_doctype == "Employee Advance")
			& (AdditionalSalary.ref_docname == advance.name)
			& (AdditionalSalary.docstatus == 1)
		)
	)
	if exclude_additional_salary:
		query = query.where(AdditionalSalary.name != exclude_additional_salary)
	scheduled_deductions = query.run(as_dict=True)

	JournalEntryAccount = frappe.qb.DocType("Journal Entry Account")
	payroll_journal_entries = (
		frappe.qb.from_(JournalEntryAccount)
		.select(JournalEntryAccount.parent)
		.where((JournalEntryAccount.reference_type == "Payroll Entry") & (JournalEntryAccount.docstatus == 1))
	)
	returned_via_payroll = (
		frappe.qb.from_(JournalEntryAccount)
		.select(
			Sum(
				JournalEntryAccount.credit_in_account_currency - JournalEntryAccount.debit_in_account_currency
			)
		)
		.where(
			(JournalEntryAccount.reference_type == "Employee Advance")
			& (JournalEntryAccount.reference_name == advance.name)
			& (JournalEntryAccount.docstatus == 1)
			& (JournalEntryAccount.parent.isin(payroll_journal_entries))
		)
	).run()[0][0]
	returned_via_payroll = flt(returned_via_payroll, precision)

	scheduled_amount = flt(sum(flt(d.amount) for d in scheduled_deductions), precision)
	pending_scheduled_amount = max(0.0, flt(scheduled_amount - returned_via_payroll, precision))
	remaining_return_amount = flt(
		flt(advance.paid_amount)
		- flt(advance.claimed_amount)
		- flt(advance.return_amount)
		- pending_scheduled_amount,
		precision,
	)

	return frappe._dict(
		scheduled_deductions=scheduled_deductions,
		pending_scheduled_amount=pending_scheduled_amount,
		remaining_return_amount=remaining_return_amount,
	)


def get_pending_scheduled_return(employee_advance: str) -> float:
	"""Amount scheduled for return via submitted Additional Salary but not yet processed through payroll"""
	advance = frappe.get_doc("Employee Advance", employee_advance)
	return get_advance_return_balance(advance).pending_scheduled_amount
