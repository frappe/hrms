# Copyright (c) 2025, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt
import datetime

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, formatdate, get_link_to_form, getdate

from hrms.hr.doctype.leave_application.leave_application import get_leave_balance_on
from hrms.hr.doctype.leave_ledger_entry.leave_ledger_entry import create_leave_ledger_entry


class LeaveAdjustment(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		adjustment_type: DF.Literal["", "Allocate", "Reduce"]
		allocated_leaves: DF.Float
		amended_from: DF.Link | None
		company: DF.Link | None
		employee: DF.Link
		employee_name: DF.Data | None
		from_date: DF.Date | None
		leave_allocation: DF.Link
		leave_type: DF.Link
		leaves_after_adjustment: DF.Float
		leaves_to_adjust: DF.Float
		naming_series: DF.Literal["HR-LAD-.YYYY.-"]
		posting_date: DF.Date
		reason_for_adjustment: DF.SmallText | None
		to_date: DF.Date | None
	# end: auto-generated types

	def before_validate(self):
		system_precision = cint(frappe.db.get_single_value("System Settings", "float_precision")) or 3
		precision = self.precision("leaves_to_adjust") or system_precision
		self.leaves_to_adjust = flt(self.leaves_to_adjust, precision)

	def before_save(self):
		self.set_leaves_after_adjustment()

	def set_leaves_after_adjustment(self):
		if self.adjustment_type == "Allocate":
			self.leaves_after_adjustment = flt(self.allocated_leaves) + flt(self.leaves_to_adjust)
		elif self.adjustment_type == "Reduce":
			self.leaves_after_adjustment = flt(self.allocated_leaves) - flt(self.leaves_to_adjust)

	def validate(self):
		self.validate_leave_allocation()
		self.validate_duplicate_leave_adjustment()
		self.validate_non_zero_adjustment()
		self.validate_over_allocation()
		self.validate_leave_balance()

	def validate_leave_allocation(self):
		allocation = frappe.db.get_value(
			"Leave Allocation",
			self.leave_allocation,
			["employee", "leave_type", "docstatus", "from_date", "to_date"],
			as_dict=True,
		)
		if not allocation or allocation.docstatus != 1:
			frappe.throw(
				_("Leave Allocation {0} is not submitted").format(
					get_link_to_form("Leave Allocation", self.leave_allocation)
				)
			)
		if allocation.employee != self.employee or allocation.leave_type != self.leave_type:
			frappe.throw(
				_("Leave Allocation {0} does not belong to employee {1} and leave type {2}").format(
					get_link_to_form("Leave Allocation", self.leave_allocation),
					frappe.bold(self.employee),
					frappe.bold(self.leave_type),
				)
			)
		if not (allocation.from_date <= getdate(self.posting_date) <= allocation.to_date):
			frappe.throw(
				_("Posting Date must be within the Leave Allocation period {0} to {1}").format(
					frappe.bold(formatdate(allocation.from_date)), frappe.bold(formatdate(allocation.to_date))
				)
			)

	def validate_duplicate_leave_adjustment(self):
		duplicate_adjustment = frappe.db.exists(
			"Leave Adjustment",
			{"employee": self.employee, "leave_allocation": self.leave_allocation, "docstatus": 1},
		)
		if duplicate_adjustment:
			frappe.throw(
				title=_("Duplicate Leave Adjustment"),
				msg=_(
					"Leave Adjustment for this allocation already exists: {0}. Please amend existing adjustment."
				).format(get_link_to_form("Leave Adjustment", duplicate_adjustment)),
			)

	def validate_non_zero_adjustment(self):
		if self.leaves_to_adjust == 0:
			frappe.throw(_("Enter a non-zero value to adjust."))

	def validate_over_allocation(self):
		if self.adjustment_type == "Reduce":
			return

		max_leaves_allowed = frappe.db.get_value("Leave Type", self.leave_type, "max_leaves_allowed")

		new_allocation = flt(self.allocated_leaves) + flt(self.leaves_to_adjust)

		if max_leaves_allowed and (new_allocation > max_leaves_allowed):
			frappe.throw(
				_("Allocation is greater than the maximum allowed {0} for leave type {1}").format(
					frappe.bold(max_leaves_allowed), frappe.bold(self.leave_type)
				)
			)

	def validate_leave_balance(self):
		if self.adjustment_type == "Allocate":
			return

		leave_balance = get_leave_balance_on(
			employee=self.employee,
			leave_type=self.leave_type,
			date=self.posting_date,
			consider_all_leaves_in_the_allocation_period=True,
		)

		if leave_balance < self.leaves_to_adjust:
			frappe.throw(
				_("Reduction is more than {0}'s available leave balance {1} for leave type {2}").format(
					frappe.bold(self.employee_name), frappe.bold(leave_balance), frappe.bold(self.leave_type)
				)
			)

	def on_submit(self):
		self.create_leave_ledger_entry(submit=True)

	def on_cancel(self):
		self.create_leave_ledger_entry(submit=False)

	def create_leave_ledger_entry(self, submit):
		is_lwp = frappe.db.get_value("Leave Type", self.leave_type, "is_lwp")

		args = dict(
			leaves=self.leaves_to_adjust
			if self.adjustment_type == "Allocate"
			else (-1 * self.leaves_to_adjust),
			from_date=self.from_date,
			to_date=self.to_date,
			is_lwp=is_lwp,
		)
		create_leave_ledger_entry(self, args, submit)


@frappe.whitelist()
def get_leave_allocation_for_posting_date(
	employee: str, leave_type: str, posting_date: str | datetime.date
) -> list[dict]:
	"""
	Returns the leave allocation for the given employee, leave type and posting date.
	"""
	return frappe.get_list(
		"Leave Allocation",
		{
			"employee": employee,
			"leave_type": leave_type,
			"from_date": ["<=", posting_date],
			"to_date": [">=", posting_date],
			"docstatus": 1,
		},
		["name"],
	)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_allocated_leave_types(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict
) -> tuple[tuple[str]]:
	"""
	Returns the leave types allocated to the given employee
	"""
	return frappe.get_list(
		"Leave Allocation",
		{
			"employee": filters.get("employee"),
			"leave_type": ("like", f"%{txt}%"),
			"docstatus": 1,
		},
		["leave_type"],
		distinct=True,
		order_by="leave_type",
		limit_start=start,
		limit_page_length=page_len,
		as_list=1,
	)
