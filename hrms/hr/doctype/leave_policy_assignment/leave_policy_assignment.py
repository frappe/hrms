# Copyright (c) 2020, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import datetime
import json

import frappe
from frappe import _, bold
from frappe.model.document import Document
from frappe.utils import (
	add_days,
	add_months,
	add_to_date,
	cint,
	comma_and,
	date_diff,
	flt,
	formatdate,
	get_first_day,
	get_last_day,
	get_link_to_form,
	get_quarter_ending,
	get_quarter_start,
	get_year_ending,
	get_year_start,
	getdate,
	rounded,
)


class LeavePolicyAssignment(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amended_from: DF.Link | None
		assignment_based_on: DF.Literal["", "Leave Period", "Joining Date"]
		carry_forward: DF.Check
		company: DF.Link | None
		effective_from: DF.Date
		effective_to: DF.Date
		employee: DF.Link
		employee_name: DF.Data | None
		leave_period: DF.Link | None
		leave_policy: DF.Link
		leaves_allocated: DF.Check
		previous_leave_policy_assignment: DF.Link | None
	# end: auto-generated types

	def validate(self):
		self.set_dates()
		self.validate_joining_date()
		self.validate_policy_assignment_overlap()
		self.warn_about_carry_forwarding()

	def on_submit(self):
		self.grant_leave_alloc_for_employee()

	def set_dates(self):
		if self.assignment_based_on == "Leave Period":
			if not self.leave_period:
				frappe.throw(
					_("Leave Period is mandatory when the assignment is based on Leave Period"),
					frappe.MandatoryError,
				)
			from_date, to_date, company = frappe.db.get_value(
				"Leave Period", self.leave_period, ["from_date", "to_date", "company"]
			)
			employee_company = frappe.db.get_value("Employee", self.employee, "company")
			if company != employee_company:
				frappe.throw(
					_("Leave Period {0} belongs to company {1}, not to the employee's company {2}").format(
						bold(self.leave_period), bold(company), bold(employee_company)
					)
				)
			self.effective_from, self.effective_to = from_date, to_date
		elif self.assignment_based_on == "Joining Date":
			self.effective_from = frappe.db.get_value("Employee", self.employee, "date_of_joining")
			if not self.effective_to:
				self.effective_to = add_days(add_months(self.effective_from, 12), -1)

	def validate_joining_date(self):
		date_of_joining = frappe.db.get_value("Employee", self.employee, "date_of_joining")
		if date_of_joining and getdate(date_of_joining) > getdate(self.effective_to):
			frappe.throw(
				_("Employee {0} joins on {1}, after the assignment period ends on {2}").format(
					bold(self.employee),
					bold(formatdate(date_of_joining)),
					bold(formatdate(self.effective_to)),
				)
			)

	def validate_policy_assignment_overlap(self):
		leave_policy_assignment = frappe.db.get_value(
			"Leave Policy Assignment",
			{
				"employee": self.employee,
				"name": ("!=", self.name),
				"docstatus": 1,
				"effective_to": (">=", self.effective_from),
				"effective_from": ("<=", self.effective_to),
			},
			"leave_policy",
		)

		if leave_policy_assignment:
			frappe.throw(
				_("Leave Policy: {0} already assigned for Employee {1} for period {2} to {3}").format(
					bold(leave_policy_assignment),
					bold(self.employee),
					bold(formatdate(self.effective_from)),
					bold(formatdate(self.effective_to)),
				),
				title=_("Leave Policy Assignment Overlap"),
			)

	def warn_about_carry_forwarding(self):
		if not self.carry_forward:
			return

		leave_types = get_leave_type_details()
		leave_policy = frappe.get_doc("Leave Policy", self.leave_policy)

		for policy in leave_policy.leave_policy_details:
			leave_type = leave_types.get(policy.leave_type)
			if not leave_type.is_carry_forward:
				msg = _(
					"Leaves for the Leave Type {0} won't be carry-forwarded since carry-forwarding is disabled."
				).format(frappe.bold(get_link_to_form("Leave Type", leave_type.name)))
				frappe.msgprint(msg, indicator="orange", alert=True)

	def grant_leave_alloc_for_employee(self):
		if self.leaves_allocated:
			frappe.throw(_("Leave already have been assigned for this Leave Policy Assignment"))
		else:
			leave_allocations = {}
			leave_type_details = get_leave_type_details()

			leave_policy = frappe.get_doc("Leave Policy", self.leave_policy)
			date_of_joining = frappe.db.get_value("Employee", self.employee, "date_of_joining")

			for leave_policy_detail in leave_policy.leave_policy_details:
				leave_details = leave_type_details.get(leave_policy_detail.leave_type)

				if not leave_details.is_lwp:
					leave_allocation, new_leaves_allocated = self.create_leave_allocation(
						leave_policy_detail.annual_allocation,
						leave_details,
						date_of_joining,
					)
					leave_allocations[leave_details.name] = {
						"name": leave_allocation,
						"leaves": new_leaves_allocated,
					}
			self.db_set("leaves_allocated", 1)
			return leave_allocations

	def create_leave_allocation(self, annual_allocation, leave_details, date_of_joining):
		# Creates leave allocation for the given employee in the provided leave period
		carry_forward = self.carry_forward
		if self.carry_forward and not leave_details.is_carry_forward:
			carry_forward = 0

		new_leaves_allocated = self.get_new_leaves(annual_allocation, leave_details, date_of_joining)
		earned_leave_schedule = (
			self.get_earned_leave_schedule(
				annual_allocation, leave_details, date_of_joining, new_leaves_allocated
			)
			if leave_details.is_earned_leave
			else []
		)

		if (
			new_leaves_allocated == 0
			and not leave_details.is_earned_leave
			and not leave_details.allow_negative
		):
			text = _(
				"Leave allocation is skipped for {0}, because number of leaves to be allocated is 0."
			).format(frappe.bold(leave_details.name))

			frappe.get_doc(
				{
					"doctype": "Comment",
					"comment_type": "Comment",
					"reference_doctype": "Leave Policy Assignment",
					"reference_name": self.name,
					"content": text,
				}
			).insert(ignore_permissions=True)
			return None, 0

		allocation = frappe.get_doc(
			doctype="Leave Allocation",
			employee=self.employee,
			leave_type=leave_details.name,
			from_date=self.effective_from,
			to_date=self.effective_to,
			new_leaves_allocated=new_leaves_allocated,
			leave_period=self.leave_period
			if self.assignment_based_on == "Leave Period" or self.previous_leave_policy_assignment
			else "",
			leave_policy_assignment=self.name,
			leave_policy=self.leave_policy,
			carry_forward=carry_forward,
			earned_leave_schedule=earned_leave_schedule,
		)
		allocation.save(ignore_permissions=True)
		allocation.submit()
		return allocation.name, new_leaves_allocated

	def get_new_leaves(self, annual_allocation, leave_details, date_of_joining):
		from frappe.model.meta import get_field_precision

		precision = get_field_precision(frappe.get_meta("Leave Allocation").get_field("new_leaves_allocated"))
		current_date = getdate(frappe.flags.current_date) or getdate()
		# Earned Leaves and Compensatory Leaves are allocated by scheduler, initially allocate 0
		if leave_details.is_compensatory:
			new_leaves_allocated = 0
		# if earned leave is being allcated after the effective period, then let them be calculated pro-rata
		elif leave_details.is_earned_leave and current_date < getdate(self.effective_to):
			new_leaves_allocated = self.get_leaves_for_passed_period(
				annual_allocation, leave_details, date_of_joining
			)
		elif self.previous_leave_policy_assignment:
			new_leaves_allocated = self.pro_rate_for_policy_change(annual_allocation, date_of_joining)
		else:
			# calculate pro-rated leaves for other leave types
			new_leaves_allocated = calculate_pro_rated_leaves(
				annual_allocation,
				date_of_joining,
				self.effective_from,
				self.effective_to,
				is_earned_leave=False,
			)
		# leave allocation should not exceed annual allocation as per policy assignment expect when allocation is of earned type and yearly
		if new_leaves_allocated > annual_allocation and not (
			leave_details.is_earned_leave and leave_details.earned_leave_frequency == "Yearly"
		):
			new_leaves_allocated = annual_allocation

		return flt(new_leaves_allocated, precision)

	def pro_rate_for_policy_change(self, annual_allocation, date_of_joining):
		"""An assignment created by a mid-period policy change only covers the rest of the period,
		so it gets the annual allocation in proportion to the days it covers out of the whole period
		(from the start of the first assignment in the chain). An employee who joins after the
		change date is covered only from the joining date."""
		period_start = getdate(get_original_effective_from(self.previous_leave_policy_assignment))
		covered_from = max(getdate(self.effective_from), getdate(date_of_joining))

		full_period = date_diff(self.effective_to, period_start) + 1
		covered_period = max(date_diff(self.effective_to, covered_from) + 1, 0)
		return rounded(flt(annual_allocation) * covered_period / full_period)

	@frappe.whitelist(methods=["POST"])
	def change_leave_policy(
		self, new_leave_policy: str, change_date: str | datetime.date, move_leave_balance: int | bool = 1
	) -> str:
		"""End this assignment the day before `change_date` and start a new assignment with
		`new_leave_policy` from `change_date` till the original end date.

		- Leave allocations of this assignment are shortened to the day before the change date.
		  Non-earned leaves are pro-rated to the shortened period; earned leaves keep what was accrued till then.
		- The shortened allocations are closed on the day before the change date.
		- If `move_leave_balance` is set, the balance of each shortened allocation moves to the new allocation
		  of the same leave type via a Leave Adjustment: unused leaves (including carry forwarded leaves and
		  leave adjustments) are added, leaves used beyond the shortened allocation are deducted.
		  Otherwise, and for leave types that are not in the new policy, unused leaves expire.
		"""
		self.check_permission("submit")
		frappe.has_permission("Leave Policy Assignment", "create", throw=True)

		change_date = getdate(change_date)
		cutoff = add_days(change_date, -1)
		original_effective_to = getdate(self.effective_to)
		self.validate_policy_change(new_leave_policy, change_date)

		allocations = frappe.get_all(
			"Leave Allocation",
			filters={"leave_policy_assignment": self.name, "docstatus": 1},
			pluck="name",
		)
		validate_no_leave_transactions_on_or_after(self.employee, allocations, change_date)

		leave_balances = {}
		for allocation in allocations:
			balance = shorten_leave_allocation(allocation, cutoff, self)
			if balance:
				leave_balances[frappe.db.get_value("Leave Allocation", allocation, "leave_type")] = balance

		self.db_set("effective_to", cutoff)
		self.add_comment(
			"Info",
			_("Leave Policy changed to {0} from {1}. Effective To shortened from {2} to {3}.").format(
				bold(new_leave_policy),
				bold(formatdate(change_date)),
				bold(formatdate(original_effective_to)),
				bold(formatdate(cutoff)),
			),
		)

		new_assignment = frappe.get_doc(
			{
				"doctype": "Leave Policy Assignment",
				"employee": self.employee,
				"company": self.company,
				"leave_policy": new_leave_policy,
				"assignment_based_on": "",
				"effective_from": change_date,
				"effective_to": original_effective_to,
				"carry_forward": 0,
				"leave_period": self.leave_period,
				"previous_leave_policy_assignment": self.name,
			}
		)
		new_assignment.insert()
		new_assignment.submit()

		if cint(move_leave_balance) and leave_balances:
			new_assignment.move_leave_balance(leave_balances)

		return new_assignment.name

	def validate_policy_change(self, new_leave_policy, change_date):
		if self.docstatus != 1:
			frappe.throw(_("Leave Policy can only be changed on a submitted Leave Policy Assignment"))

		if new_leave_policy == self.leave_policy:
			frappe.throw(_("New Leave Policy must be different from the current Leave Policy"))

		if frappe.db.get_value("Leave Policy", new_leave_policy, "docstatus") != 1:
			frappe.throw(_("Leave Policy {0} must be submitted").format(bold(new_leave_policy)))

		if not (getdate(self.effective_from) < change_date <= getdate(self.effective_to)):
			frappe.throw(
				_("Change Date must be after {0} and on or before {1}").format(
					bold(formatdate(self.effective_from)), bold(formatdate(self.effective_to))
				),
				title=_("Invalid Change Date"),
			)

		replaced_by = get_replacing_assignment(self.name)
		if replaced_by:
			frappe.throw(
				_(
					"Leave Policy of this assignment was already changed by {0}. Change it there instead."
				).format(get_link_to_form("Leave Policy Assignment", replaced_by)),
				title=_("Leave Policy Already Changed"),
			)

		if change_date > (getdate(frappe.flags.current_date) or getdate()):
			frappe.throw(
				_("Change Date cannot be a future date. Change the Leave Policy on or after {0}.").format(
					bold(formatdate(change_date))
				),
				title=_("Invalid Change Date"),
			)

	def move_leave_balance(self, leave_balances):
		"""Move the balance of the previous (shortened) allocations to the new allocations: add unused
		leaves, deduct leaves used beyond the previous allocation"""
		from hrms.hr.doctype.leave_application.leave_application import get_leave_balance_on

		# on the first day of the new allocations, so it stays before any later policy change
		posting_date = getdate(self.effective_from)
		not_moved = []

		for leave_type, balance in leave_balances.items():
			allocation = frappe.db.get_value(
				"Leave Allocation",
				{"leave_policy_assignment": self.name, "leave_type": leave_type, "docstatus": 1},
				["name", "total_leaves_allocated"],
				as_dict=True,
			)
			if not allocation:
				not_moved.append((leave_type, balance))
				continue

			balance = flt(balance)
			if balance > 0:
				to_move = balance
				max_leaves_allowed = flt(frappe.db.get_value("Leave Type", leave_type, "max_leaves_allowed"))
				if max_leaves_allowed:
					to_move = min(
						to_move, max(max_leaves_allowed - flt(allocation.total_leaves_allocated), 0)
					)
				adjustment_type = "Allocate"
			else:
				# same balance the Leave Adjustment validates against
				available = flt(
					get_leave_balance_on(
						self.employee,
						leave_type,
						posting_date,
						consider_all_leaves_in_the_allocation_period=True,
					)
				)
				to_move = min(abs(balance), max(available, 0))
				adjustment_type = "Reduce"

			if to_move > 0:
				frappe.get_doc(
					{
						"doctype": "Leave Adjustment",
						"employee": self.employee,
						"leave_type": leave_type,
						"leave_allocation": allocation.name,
						"adjustment_type": adjustment_type,
						"leaves_to_adjust": to_move,
						"posting_date": posting_date,
						"reason_for_adjustment": _(
							"Leave balance of the previous Leave Policy Assignment {0}"
						).format(self.previous_leave_policy_assignment),
					}
				).submit()

			if abs(balance) > to_move:
				not_moved.append((leave_type, flt(balance - to_move if balance > 0 else balance + to_move)))

		if not_moved:
			msg = _(
				"The following leave balance of the previous allocations could not be moved to this assignment and needs to be adjusted manually (positive: unused leaves, negative: leaves used beyond the allocation):"
			)
			msg += "<br>" + "<br>".join(
				f"{bold(leave_type)}: {flt(leaves, 2)}" for leave_type, leaves in not_moved
			)
			self.add_comment("Info", msg)
			frappe.msgprint(msg, title=_("Leave Balance Not Moved"), indicator="orange")

	def get_leaves_for_passed_period(self, annual_allocation, leave_details, date_of_joining):
		consider_current_period = is_earned_leave_applicable_for_current_period(
			date_of_joining,
			leave_details.allocate_on_day,
			leave_details.earned_leave_frequency,
			effective_from=self.effective_from,
		)
		current_date, from_date = self.get_current_and_from_date(date_of_joining)
		periods_passed = self.get_periods_passed(
			leave_details.earned_leave_frequency, current_date, from_date, consider_current_period
		)
		if periods_passed > 0:
			new_leaves_allocated = self.calculate_leaves_for_passed_period(
				annual_allocation, leave_details, date_of_joining, periods_passed, consider_current_period
			)
		else:
			new_leaves_allocated = 0

		return new_leaves_allocated

	def get_current_and_from_date(self, date_of_joining):
		current_date = getdate(frappe.flags.current_date) or getdate()
		if current_date > getdate(self.effective_to):
			current_date = getdate(self.effective_to)

		from_date = getdate(self.effective_from)
		if getdate(date_of_joining) > from_date:
			from_date = getdate(date_of_joining)

		return current_date, from_date

	def get_periods_passed(self, earned_leave_frequency, current_date, from_date, consider_current_period):
		periods_per_year, months_per_period = {
			"Monthly": (12, 1),
			"Quarterly": (4, 3),
			"Half-Yearly": (2, 6),
			"Yearly": (1, 12),
		}.get(earned_leave_frequency)

		effective_from = self.effective_from if earned_leave_frequency == "Half-Yearly" else None
		return max(
			calculate_periods_passed(
				current_date,
				from_date,
				periods_per_year,
				months_per_period,
				consider_current_period,
				effective_from=effective_from,
			),
			0,
		)

	def calculate_leaves_for_passed_period(
		self, annual_allocation, leave_details, date_of_joining, periods_passed, consider_current_period
	):
		from hrms.hr.utils import get_monthly_earned_leave as get_periodically_earned_leave
		from hrms.hr.utils import get_sub_period_start_and_end

		periodically_earned_leave = get_periodically_earned_leave(
			date_of_joining,
			annual_allocation,
			leave_details.earned_leave_frequency,
			leave_details.rounding,
			pro_rated=False,
		)

		period_end_date = get_pro_rata_period_end_date(consider_current_period)
		if getdate(self.effective_from) <= date_of_joining <= period_end_date:
			# if the employee joined within the allocation period in some previous month,
			# calculate pro-rated leave for that month
			# and normal monthly earned leave for remaining passed months
			start_date, end_date = get_sub_period_start_and_end(
				date_of_joining,
				leave_details.earned_leave_frequency,
				effective_from=self.effective_from,
			)
			leaves = get_periodically_earned_leave(
				date_of_joining,
				annual_allocation,
				leave_details.earned_leave_frequency,
				leave_details.rounding,
				start_date,
				end_date,
			)
			leaves += periodically_earned_leave * (periods_passed - 1)
		else:
			leaves = periodically_earned_leave * periods_passed

		return leaves

	def get_earned_leave_schedule(
		self, annual_allocation, leave_details, date_of_joining, new_leaves_allocated
	):
		from hrms.hr.utils import (
			get_complete_month_count,
			get_expected_allocation_date_for_period,
			get_monthly_earned_leave,
			get_sub_period_start_and_end,
		)

		today = getdate(frappe.flags.current_date) or getdate()
		from_date = last_allocated_date = getdate(self.effective_from)
		to_date = getdate(self.effective_to)
		date_of_joining = getdate(date_of_joining)
		joins_mid_period = from_date < date_of_joining
		months_to_add = {"Monthly": 1, "Quarterly": 3, "Half-Yearly": 6, "Yearly": 12}.get(
			leave_details.earned_leave_frequency
		)
		periodically_earned_leave = get_monthly_earned_leave(
			date_of_joining,
			annual_allocation,
			leave_details.earned_leave_frequency,
			leave_details.rounding,
			pro_rated=False,
		)
		date = get_expected_allocation_date_for_period(
			leave_details.earned_leave_frequency,
			leave_details.allocate_on_day,
			max(from_date, date_of_joining),
			date_of_joining,
			effective_from=self.effective_from,
		)
		if (
			leave_details.earned_leave_frequency == "Half-Yearly"
			and self.assignment_based_on == "Joining Date"
			and to_date >= add_months(from_date, 12)
		):
			max_allocations = get_complete_month_count(to_date, from_date) // months_to_add + 1
		else:
			max_allocations = 0
		schedule = []
		allocations_added = 0
		if new_leaves_allocated:
			schedule.append(
				{
					"allocation_date": today,
					"number_of_leaves": new_leaves_allocated,
					"is_allocated": 1,
					"allocated_via": "Leave Policy Assignment",
					"attempted": 1,
				}
			)
			allocations_added += 1
			last_allocated_date = today
			allocate_on_last_allocated_date = not is_earned_leave_applicable_for_current_period(
				date_of_joining,
				leave_details.allocate_on_day,
				leave_details.earned_leave_frequency,
				effective_from=self.effective_from,
			)
		else:
			allocate_on_last_allocated_date = True

		is_joining_period = joins_mid_period
		while date <= to_date:
			allocation_date = max(date, date_of_joining) if is_joining_period else date
			date_already_passed = today > allocation_date
			if date > last_allocated_date or (
				date == last_allocated_date and allocate_on_last_allocated_date
			):
				number_of_leaves = periodically_earned_leave
				if is_joining_period:
					pro_rated_period_start, pro_rated_period_end = get_sub_period_start_and_end(
						date_of_joining,
						leave_details.earned_leave_frequency,
						effective_from=self.effective_from,
					)
					number_of_leaves = get_monthly_earned_leave(
						date_of_joining,
						annual_allocation,
						leave_details.earned_leave_frequency,
						leave_details.rounding,
						pro_rated_period_start,
						pro_rated_period_end,
					)
				row = {
					"allocation_date": allocation_date,
					"number_of_leaves": number_of_leaves,
					"is_allocated": 1 if date_already_passed else 0,
					"allocated_via": "Leave Policy Assignment" if date_already_passed else None,
					"attempted": 1 if date_already_passed else 0,
				}
				schedule.append(row)
				allocations_added += 1
				if max_allocations and allocations_added >= max_allocations:
					break
			is_joining_period = False
			date = get_expected_allocation_date_for_period(
				leave_details.earned_leave_frequency,
				leave_details.allocate_on_day,
				add_to_date(date, months=months_to_add),
				date_of_joining,
				effective_from=self.effective_from,
			)
		# yearly earned leaves are exempted from the annual allocation limit
		# since a single period already grants the entire annual allocation
		if annual_allocation and leave_details.earned_leave_frequency != "Yearly":
			schedule = cap_schedule_to_annual_allocation(schedule, annual_allocation)

		return schedule


def cap_schedule_to_annual_allocation(schedule, annual_allocation):
	from frappe.model.meta import get_field_precision

	precision = get_field_precision(frappe.get_meta("Leave Allocation").get_field("new_leaves_allocated"))
	annual_allocation = flt(annual_allocation, precision)

	capped_schedule = []
	scheduled_leaves = 0.0

	for row in schedule:
		# leaves allocated already have ledger entries against them, they cannot be trimmed
		if not row.get("is_allocated"):
			leaves_left_in_quota = flt(annual_allocation - scheduled_leaves, precision)
			if leaves_left_in_quota <= 0:
				break
			if flt(row["number_of_leaves"], precision) > leaves_left_in_quota:
				row["number_of_leaves"] = leaves_left_in_quota

		scheduled_leaves = flt(scheduled_leaves + flt(row["number_of_leaves"], precision), precision)
		capped_schedule.append(row)

	return capped_schedule


def get_pro_rata_period_end_date(consider_current_month):
	# for earned leave, pro-rata period ends on the last day of the month
	# pro rata period end date is different for different periods

	date = getdate(frappe.flags.current_date) or getdate()
	if consider_current_month:
		period_end_date = get_last_day(date)
	else:
		period_end_date = get_last_day(add_months(date, -1))

	return period_end_date


def calculate_periods_passed(
	current_date, from_date, periods_per_year, months_per_period, consider_current_period, effective_from=None
):
	if effective_from:
		from hrms.hr.utils import get_complete_month_count

		effective_from = getdate(effective_from)
		from_period = get_complete_month_count(from_date, effective_from) // months_per_period
		current_period = get_complete_month_count(current_date, effective_from) // months_per_period
	else:
		from_period = (from_date.year * periods_per_year) + ((from_date.month - 1) // months_per_period)
		current_period = (current_date.year * periods_per_year) + (
			(current_date.month - 1) // months_per_period
		)

	periods_passed = current_period - from_period
	if consider_current_period:
		periods_passed += 1

	return periods_passed


def is_earned_leave_applicable_for_current_period(
	date_of_joining, allocate_on_day, earned_leave_frequency, effective_from=None
):
	date = getdate(frappe.flags.current_date) or getdate()

	# For Half-Yearly, compute period relative to effective_from instead of calendar year
	if earned_leave_frequency == "Half-Yearly" and effective_from:
		from hrms.hr.utils import get_half_year_periods

		period_start, period_end = get_half_year_periods(date, effective_from)
		half_yearly_condition = (allocate_on_day == "First Day" and date >= period_start) or (
			allocate_on_day == "Last Day" and date == period_end
		)
	else:
		from hrms.hr.utils import get_semester_end, get_semester_start

		half_yearly_condition = (allocate_on_day == "First Day" and date >= get_semester_start(date)) or (
			allocate_on_day == "Last Day" and date == get_semester_end(date)
		)

	condition_map = {
		"Monthly": (
			(allocate_on_day == "Date of Joining" and date.day >= date_of_joining.day)
			or (allocate_on_day == "First Day" and date >= get_first_day(date))
			or (allocate_on_day == "Last Day" and date == get_last_day(date))
		),
		"Quarterly": (
			(allocate_on_day == "First Day" and date >= get_quarter_start(date))
			or (allocate_on_day == "Last Day" and date == get_quarter_ending(date))
		),
		"Half-Yearly": half_yearly_condition,
		"Yearly": (
			(allocate_on_day == "First Day" and date >= get_year_start(date))
			or (allocate_on_day == "Last Day" and date == get_year_ending(date))
		),
	}
	return condition_map.get(earned_leave_frequency)


def calculate_pro_rated_leaves(
	leaves, date_of_joining, period_start_date, period_end_date, is_earned_leave=False
):
	if not leaves or getdate(date_of_joining) <= getdate(period_start_date):
		return leaves

	precision = cint(frappe.db.get_single_value("System Settings", "float_precision", cache=True))
	actual_period = max(date_diff(period_end_date, date_of_joining) + 1, 0)
	complete_period = date_diff(period_end_date, period_start_date) + 1

	leaves *= actual_period / complete_period

	if is_earned_leave:
		return flt(leaves, precision)
	return rounded(leaves)


@frappe.whitelist(methods=["POST"])
def create_assignment_for_multiple_employees(employees: str | list[str], data: str | dict) -> list[str]:
	if isinstance(employees, str):
		employees = json.loads(employees)

	if isinstance(data, str):
		data = frappe._dict(json.loads(data))

	docs_name = []
	failed = []

	for employee in employees:
		savepoint = "before_assignment_submission"
		try:
			# create + submit inside the savepoint so a failure for one employee
			# (e.g. an overlapping assignment) rolls back only that employee and
			# doesn't abort assignment for the rest of the batch
			frappe.db.savepoint(savepoint)
			assignment = create_assignment(employee, frappe._dict(data))
			assignment.submit()
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			frappe.log_error(
				title="Leave Policy Assignment failed",
				reference_doctype="Leave Policy Assignment",
				reference_name=employee,
			)
			failed.append(employee)
			continue

		docs_name.append(assignment.name)

	if failed:
		show_assignment_submission_status(failed)

	return docs_name


@frappe.whitelist(methods=["POST"])
def create_assignment(employee: str, data: frappe._dict) -> Document:
	assignment = frappe.new_doc("Leave Policy Assignment")
	assignment.employee = employee
	assignment.assignment_based_on = data.assignment_based_on or None
	assignment.leave_policy = data.leave_policy
	assignment.effective_from = getdate(data.effective_from) or None
	assignment.effective_to = getdate(data.effective_to) or None
	assignment.leave_period = data.leave_period or None
	assignment.carry_forward = data.carry_forward
	assignment.save()
	return assignment


def show_assignment_submission_status(failed_employees):
	frappe.clear_messages()
	employee_links = [get_link_to_form("Employee", employee) for employee in failed_employees]

	msg = _("Leave policy could not be assigned to the following employees:")
	msg += " " + comma_and(employee_links, False) + "<hr>"
	msg += (
		_("Check {0} for more details")
		.format("<a href='/app/List/Error Log?reference_doctype=Leave Policy Assignment'>{0}</a>")
		.format(_("Error Log"))
	)

	frappe.msgprint(
		msg,
		indicator="red",
		title=_("Assignment Failed"),
		is_minimizable=True,
	)


def get_leave_type_details():
	leave_type_details = frappe._dict()
	leave_types = frappe.get_all(
		"Leave Type",
		fields=[
			"name",
			"is_lwp",
			"is_earned_leave",
			"is_compensatory",
			"allow_negative",
			"allocate_on_day",
			"is_carry_forward",
			"expire_carry_forwarded_leaves_after_days",
			"earned_leave_frequency",
			"rounding",
		],
	)
	for d in leave_types:
		leave_type_details.setdefault(d.name, d)
	return leave_type_details


@frappe.whitelist()
def get_replacing_assignment(assignment: str) -> str | None:
	"""Submitted assignment created by changing the leave policy of `assignment`, if any"""
	frappe.has_permission("Leave Policy Assignment", "read", assignment, throw=True)
	return frappe.db.get_value(
		"Leave Policy Assignment",
		{"previous_leave_policy_assignment": assignment, "docstatus": 1},
	)


def get_original_effective_from(assignment: str) -> datetime.date:
	"""Start date of the first assignment in a chain of policy changes"""
	effective_from, seen = None, set()
	while assignment and assignment not in seen:
		seen.add(assignment)
		effective_from, assignment = frappe.db.get_value(
			"Leave Policy Assignment", assignment, ["effective_from", "previous_leave_policy_assignment"]
		)
	return effective_from


def get_earned_leaves_till(assignment, allocation, date: datetime.date) -> float:
	"""Earned leaves the assignment's policy accrues for the allocation's leave type till `date`"""
	annual_allocation = frappe.db.get_value(
		"Leave Policy Detail",
		{"parent": allocation.leave_policy, "leave_type": allocation.leave_type},
		"annual_allocation",
	)
	leave_details = get_leave_type_details().get(allocation.leave_type)
	date_of_joining = frappe.db.get_value("Employee", allocation.employee, "date_of_joining")
	schedule = assignment.get_earned_leave_schedule(
		flt(annual_allocation), leave_details, date_of_joining, new_leaves_allocated=0
	)
	return flt(
		sum(flt(row["number_of_leaves"]) for row in schedule if getdate(row["allocation_date"]) <= date),
		allocation.precision("total_leaves_allocated"),
	)


def validate_no_leave_transactions_on_or_after(
	employee: str, allocations: list[str], date: datetime.date
) -> None:
	"""Leaves taken, encashed or adjusted on or after the change date would count against both allocations"""
	leave_types = frappe.get_all(
		"Leave Allocation", filters={"name": ("in", allocations)}, pluck="leave_type", distinct=True
	)
	if not leave_types:
		return

	transactions = [
		("Leave Application", name)
		for name in frappe.get_all(
			"Leave Application",
			filters={
				"employee": employee,
				"leave_type": ("in", leave_types),
				"docstatus": 1,
				"status": "Approved",
				"to_date": (">=", date),
			},
			pluck="name",
		)
	]
	transactions += [
		("Leave Encashment", name)
		for name in frappe.get_all(
			"Leave Encashment",
			filters={
				"employee": employee,
				"leave_type": ("in", leave_types),
				"docstatus": 1,
				"encashment_date": (">=", date),
			},
			pluck="name",
		)
	]
	transactions += [
		("Leave Adjustment", name)
		for name in frappe.get_all(
			"Leave Adjustment",
			filters={
				"employee": employee,
				"leave_allocation": ("in", allocations),
				"docstatus": 1,
				"posting_date": (">=", date),
			},
			pluck="name",
		)
	]

	if transactions:
		frappe.throw(
			_(
				"Leave Policy cannot be changed from {0} as these transactions fall on or after it: {1}. Cancel them, change the policy, then create them again."
			).format(
				bold(formatdate(date)),
				comma_and([get_link_to_form(doctype, name) for doctype, name in transactions]),
			),
			title=_("Leave Transactions After Change Date"),
		)


def shorten_leave_allocation(
	allocation: str, cutoff: datetime.date, assignment: "LeavePolicyAssignment"
) -> float:
	"""End the allocation on `cutoff`, pro-rate it and close it.
	Returns its leave balance on the cutoff: positive for unused leaves, negative for leaves used
	beyond the shortened allocation."""
	from hrms.hr.doctype.leave_ledger_entry.leave_ledger_entry import (
		create_leave_ledger_entry,
		expire_allocation,
		get_remaining_leaves,
	)

	allocation = frappe.get_doc("Leave Allocation", allocation)
	if allocation.expired:
		frappe.throw(
			_("Leave Allocation {0} has already expired").format(
				get_link_to_form("Leave Allocation", allocation.name)
			)
		)

	is_earned_leave, is_compensatory = frappe.db.get_value(
		"Leave Type", allocation.leave_type, ["is_earned_leave", "is_compensatory"]
	)
	precision = allocation.precision("total_leaves_allocated")
	Ledger = frappe.qb.DocType("Leave Ledger Entry")
	allocation_ledger = (Ledger.transaction_type == "Leave Allocation") & (
		Ledger.transaction_name == allocation.name
	)

	current = flt(allocation.get_existing_leave_count(), precision)
	if is_earned_leave:
		# Keep only what should have accrued till the cutoff. Leaves accrued when the assignment was
		# submitted are a single entry from the start of the period, so the change can be back-dated
		# before accruals that are already in the ledger.
		entitled = min(current, get_earned_leaves_till(assignment, allocation, cutoff))
		frappe.db.delete(
			"Earned Leave Schedule",
			{"parent": allocation.name, "allocation_date": (">", cutoff), "is_allocated": 0},
		)
	elif is_compensatory:
		entitled = current
	else:
		# an employee who joined during the allocation got leaves pro-rated from the joining date
		date_of_joining = frappe.db.get_value("Employee", allocation.employee, "date_of_joining")
		start = max(getdate(allocation.from_date), getdate(date_of_joining or allocation.from_date))
		entitled = rounded(
			current * max(date_diff(cutoff, start) + 1, 0) / (date_diff(allocation.to_date, start) + 1)
		)

	if entitled != current:
		create_leave_ledger_entry(
			allocation,
			dict(
				leaves=flt(entitled - current, precision),
				from_date=allocation.from_date,
				to_date=cutoff,
				is_carry_forward=0,
			),
		)

	frappe.qb.update(Ledger).set(Ledger.to_date, cutoff).where(
		allocation_ledger & (Ledger.to_date > cutoff)
	).run()

	# leave adjustments of the allocation end with it, so they are closed with it and not counted
	# again in the next allocation
	adjustments = frappe.get_all(
		"Leave Adjustment", filters={"leave_allocation": allocation.name, "docstatus": 1}, pluck="name"
	)
	if adjustments:
		frappe.qb.update(Ledger).set(Ledger.to_date, cutoff).where(
			(Ledger.transaction_type == "Leave Adjustment")
			& Ledger.transaction_name.isin(adjustments)
			& (Ledger.to_date > cutoff)
		).run()
		LeaveAdjustment = frappe.qb.DocType("Leave Adjustment")
		frappe.qb.update(LeaveAdjustment).set(LeaveAdjustment.to_date, cutoff).where(
			LeaveAdjustment.name.isin(adjustments) & (LeaveAdjustment.to_date > cutoff)
		).run()

	total_leaves = flt(entitled + flt(allocation.unused_leaves), precision)
	values = {"to_date": cutoff, "total_leaves_allocated": total_leaves}
	if not is_earned_leave:
		values["new_leaves_allocated"] = entitled
	allocation.db_set(values)
	allocation.add_comment(
		"Info",
		_("Shortened to {0} due to a Leave Policy change. Total leaves allocated: {1}").format(
			bold(formatdate(cutoff)), bold(total_leaves)
		),
	)

	# same balance the expiry closes: allocated, carry forwarded and adjusted leaves minus leaves used
	balance = flt(get_remaining_leaves(allocation), precision)

	# Close the allocation on the cutoff, like any allocation at the end of its period: the expiry entry
	# brings the employee's ledger for this leave type back to zero. Unused leaves are taken out (negative
	# entry) and leaves used beyond the allocation are balanced out (positive entry); both are moved to the
	# new allocation (or forgiven), so they must not count again at the next expiry.
	expire_allocation(allocation, expiry_date=cutoff)

	return balance
