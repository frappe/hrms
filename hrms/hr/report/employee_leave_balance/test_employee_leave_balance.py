# Copyright (c) 2021, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt


from unittest.mock import patch

import frappe
from frappe.permissions import add_user_permission
from frappe.tests.classes.context_managers import freeze_time
from frappe.utils import add_days, add_months, flt, get_year_ending, get_year_start, getdate

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.holiday_list_assignment.test_holiday_list_assignment import assign_holiday_list
from hrms.hr.doctype.leave_application.test_leave_application import make_allocation_record
from hrms.hr.doctype.leave_ledger_entry.leave_ledger_entry import (
	expire_allocation,
	process_expired_allocation,
)
from hrms.hr.doctype.leave_type.test_leave_type import create_leave_type
from hrms.hr.report.employee_leave_balance.employee_leave_balance import (
	execute,
	get_balance_details,
	get_employees,
)
from hrms.payroll.doctype.salary_slip.test_salary_slip import (
	make_holiday_list,
	make_leave_application,
)
from hrms.tests.test_utils import get_first_day, get_first_sunday, get_last_day
from hrms.tests.utils import HRMSTestSuite

test_records = frappe.get_test_records("Leave Type")


class TestEmployeeLeaveBalance(HRMSTestSuite):
	def setUp(self):
		for dt in [
			"Leave Application",
			"Leave Allocation",
			"Salary Slip",
			"Leave Ledger Entry",
			"Leave Type",
		]:
			frappe.db.delete(dt)

		frappe.set_user("Administrator")

		self.employee_id = make_employee("test_emp_leave_balance@example.com", company="_Test Company")

		self.date = getdate()
		self.year_start = getdate(get_year_start(self.date))
		self.mid_year = add_months(self.year_start, 6)
		self.year_end = getdate(get_year_ending(self.date))

		self.holiday_list = make_holiday_list(
			"_Test Emp Balance Holiday List", self.year_start, self.year_end
		)

	@assign_holiday_list("_Test Emp Balance Holiday List", "_Test Company")
	def test_employee_leave_balance(self):
		frappe.get_doc(test_records[0]).insert()

		# 5 leaves
		allocation1 = make_allocation_record(
			employee=self.employee_id,
			from_date=add_days(self.year_start, -11),
			to_date=add_days(self.year_start, -1),
			leaves=5,
		)
		# 30 leaves
		allocation2 = make_allocation_record(
			employee=self.employee_id, from_date=self.year_start, to_date=self.year_end
		)
		# expires 5 leaves
		process_expired_allocation()

		# 4 days leave
		first_sunday = get_first_sunday(self.holiday_list, for_date=self.year_start)
		leave_application = make_leave_application(
			self.employee_id, add_days(first_sunday, 1), add_days(first_sunday, 4), "_Test Leave Type"
		)
		leave_application.reload()

		filters = frappe._dict(
			{
				"from_date": allocation1.from_date,
				"to_date": allocation2.to_date,
				"employee": self.employee_id,
			}
		)

		report = execute(filters)

		expected_data = [
			{
				"leave_type": "_Test Leave Type",
				"employee": self.employee_id,
				"employee_name": "test_emp_leave_balance@example.com",
				"leaves_allocated": flt(allocation1.new_leaves_allocated + allocation2.new_leaves_allocated),
				"leaves_expired": flt(allocation1.new_leaves_allocated),
				"opening_balance": flt(0),
				"leaves_taken": flt(leave_application.total_leave_days),
				"closing_balance": flt(allocation2.new_leaves_allocated - leave_application.total_leave_days),
				"indent": 1,
			}
		]

		self.assertEqual(report[1], expected_data)

	@assign_holiday_list("_Test Emp Balance Holiday List", "_Test Company")
	def test_leaves_taken_matches_ledger_when_holiday_list_changes_after_approval(self):
		frappe.get_doc(test_records[0]).insert()

		allocation = make_allocation_record(
			employee=self.employee_id, from_date=self.year_start, to_date=self.year_end
		)

		first_sunday = get_first_sunday(self.holiday_list, for_date=self.year_start)
		leave_application = make_leave_application(
			self.employee_id, add_days(first_sunday, 1), add_days(first_sunday, 4), "_Test Leave Type"
		)
		leave_application.reload()

		# holiday list is edited after the leave is already approved
		holiday_list = frappe.get_doc("Holiday List", self.holiday_list)
		holiday_list.append(
			"holidays",
			{"holiday_date": add_days(first_sunday, 2), "description": "Half Day", "is_half_day": 1},
		)
		holiday_list.save()

		filters = frappe._dict(
			{"from_date": allocation.from_date, "to_date": allocation.to_date, "employee": self.employee_id}
		)
		report = execute(filters)

		# should match the ledger, not a recalculation against the new holiday list
		self.assertEqual(report[1][0].leaves_taken, flt(leave_application.total_leave_days))

	@assign_holiday_list("_Test Emp Balance Holiday List", "_Test Company")
	def test_opening_balance_on_alloc_boundary_dates(self):
		frappe.get_doc(test_records[0]).insert()

		# 30 leaves allocated
		allocation1 = make_allocation_record(
			employee=self.employee_id, from_date=self.year_start, to_date=self.year_end
		)
		# 4 days leave application in the first allocation
		first_sunday = get_first_sunday(self.holiday_list, for_date=self.year_start)
		leave_application = make_leave_application(
			self.employee_id, add_days(first_sunday, 1), add_days(first_sunday, 4), "_Test Leave Type"
		)
		leave_application.reload()

		# Case 1: opening balance for first alloc boundary
		filters = frappe._dict(
			{"from_date": self.year_start, "to_date": self.year_end, "employee": self.employee_id}
		)
		report = execute(filters)
		self.assertEqual(report[1][0].opening_balance, 0)

		# Case 2: opening balance after leave application date
		filters = frappe._dict(
			{
				"from_date": add_days(leave_application.to_date, 1),
				"to_date": self.year_end,
				"employee": self.employee_id,
			}
		)
		report = execute(filters)
		self.assertEqual(
			report[1][0].opening_balance,
			(allocation1.new_leaves_allocated - leave_application.total_leave_days),
		)

		# Case 3: leave balance shows actual balance and not consumption balance as per remaining days near alloc end date
		# eg: 3 days left for alloc to end, leave balance should still be 26 and not 3
		filters = frappe._dict(
			{
				"from_date": add_days(self.year_end, -3),
				"to_date": self.year_end,
				"employee": self.employee_id,
			}
		)
		report = execute(filters)
		self.assertEqual(
			report[1][0].opening_balance,
			(allocation1.new_leaves_allocated - leave_application.total_leave_days),
		)

	@assign_holiday_list("_Test Emp Balance Holiday List", "_Test Company")
	def test_opening_balance_considers_carry_forwarded_leaves(self):
		leave_type = create_leave_type(leave_type_name="_Test_CF_leave_expiry", is_carry_forward=1)

		# 30 leaves allocated for first half of the year
		allocation1 = make_allocation_record(
			employee=self.employee_id,
			from_date=self.year_start,
			to_date=self.mid_year,
			leave_type=leave_type.name,
		)
		# 4 days leave application in the first allocation
		first_sunday = get_first_sunday(self.holiday_list, for_date=self.year_start)
		leave_application = make_leave_application(
			self.employee_id, first_sunday, add_days(first_sunday, 3), leave_type.name
		)
		leave_application.reload()
		# 30 leaves allocated for second half of the year + carry forward leaves (26) from the previous allocation
		allocation2 = make_allocation_record(
			employee=self.employee_id,
			from_date=add_days(self.mid_year, 1),
			to_date=self.year_end,
			carry_forward=True,
			leave_type=leave_type.name,
		)

		# Case 1: carry forwarded leaves considered in opening balance for second alloc
		filters = frappe._dict(
			{
				"from_date": add_days(self.mid_year, 1),
				"to_date": self.year_end,
				"employee": self.employee_id,
			}
		)
		report = execute(filters)
		# available leaves from old alloc
		opening_balance = allocation1.new_leaves_allocated - leave_application.total_leave_days
		self.assertEqual(report[1][0].opening_balance, opening_balance)

		# Case 2: opening balance one day after alloc boundary = carry forwarded leaves + new leaves alloc
		filters = frappe._dict(
			{
				"from_date": add_days(self.mid_year, 2),
				"to_date": self.year_end,
				"employee": self.employee_id,
			}
		)
		report = execute(filters)
		# available leaves from old alloc
		opening_balance = allocation2.new_leaves_allocated + (
			allocation1.new_leaves_allocated - leave_application.total_leave_days
		)
		self.assertEqual(report[1][0].opening_balance, opening_balance)

	def test_carry_forwarded_leaves_are_included_when_they_expire(self):
		leave_type = create_leave_type(
			leave_type_name="_Test_CF_report_expiry",
			is_carry_forward=1,
			expire_carry_forwarded_leaves_after_days=7,
		)

		previous_allocation = make_allocation_record(
			employee=self.employee_id,
			from_date=add_days(self.date, -45),
			to_date=add_days(self.date, -31),
			leave_type=leave_type.name,
			leaves=7,
		)
		current_allocation = make_allocation_record(
			employee=self.employee_id,
			from_date=add_days(self.date, -20),
			to_date=add_days(self.date, 30),
			carry_forward=True,
			leave_type=leave_type.name,
			leaves=11,
		)

		leave_application = make_leave_application(
			self.employee_id,
			add_days(current_allocation.from_date, 8),
			add_days(current_allocation.from_date, 16),
			leave_type.name,
		)
		leave_application.reload()
		process_expired_allocation()

		filters = frappe._dict(
			{
				"from_date": current_allocation.from_date,
				"to_date": current_allocation.to_date,
				"employee": self.employee_id,
			}
		)
		report = execute(filters)
		row = next(row for row in report[1] if row.leave_type == leave_type.name)

		expected_allocated = current_allocation.new_leaves_allocated + current_allocation.unused_leaves
		expected_closing = row.opening_balance + row.leaves_allocated - row.leaves_expired - row.leaves_taken

		self.assertEqual(current_allocation.unused_leaves, previous_allocation.new_leaves_allocated)
		self.assertEqual(row.opening_balance, 0)
		self.assertEqual(row.leaves_allocated, flt(expected_allocated))
		self.assertEqual(row.leaves_expired, flt(current_allocation.unused_leaves))
		self.assertEqual(row.leaves_taken, flt(leave_application.total_leave_days))
		self.assertEqual(row.closing_balance, flt(expected_closing))

	@assign_holiday_list("_Test Emp Balance Holiday List", "_Test Company")
	def test_employee_status_filter(self):
		frappe.get_doc(test_records[0]).insert()
		inactive_emp = make_employee("test_emp_status@example.com", company="_Test Company")

		allocation = make_allocation_record(
			employee=inactive_emp,
			from_date=self.year_start,
			to_date=self.year_end,
			leaves=5,
		)

		# set employee as inactive
		frappe.db.set_value("Employee", inactive_emp, "status", "Inactive")

		filters = frappe._dict(
			{
				"from_date": allocation.from_date,
				"to_date": allocation.to_date,
				"employee": inactive_emp,
				"employee_status": "Active",
			}
		)
		report = execute(filters)
		self.assertEqual(len(report[1]), 0)

		filters = frappe._dict(
			{
				"from_date": allocation.from_date,
				"to_date": allocation.to_date,
				"employee": inactive_emp,
				"employee_status": "Inactive",
			}
		)
		report = execute(filters)
		self.assertEqual(len(report[1]), 1)

	def test_employee_permission_filter(self):
		make_employee("test_emp_leave_balance_other@example.com", company="_Test Company")
		add_user_permission("Employee", self.employee_id, "test_emp_leave_balance@example.com")

		filters = frappe._dict({"from_date": self.year_start, "to_date": self.year_end})
		with self.set_user("test_emp_leave_balance@example.com"):
			employees = {emp.name for emp in get_employees(filters)}

		self.assertEqual(employees, {self.employee_id})

	def test_manually_expired_leaves(self):
		leave_type = create_leave_type(leave_type_name="Compensatory off")
		employee = make_employee("test_expired_leaves@example.com", company="_Test Company")
		leave_allocation = make_allocation_record(
			employee=employee,
			leave_type=leave_type.name,
			leaves=5,
			from_date=get_first_day(getdate()),
			to_date=get_last_day(getdate()),
		)

		expire_allocation(leave_allocation, expiry_date=add_days(get_first_day(getdate()), 15))

		# closing balance should be 5 before allocation expiry date
		filters = frappe._dict(
			{
				"from_date": get_first_day(getdate()),
				"to_date": add_days(get_first_day(getdate()), 10),
				"employee": employee,
			}
		)
		report = execute(filters)
		self.assertEqual(report[1][0].closing_balance, 5)
		self.assertEqual(report[1][0].leaves_expired, 0)

		# closing balance should be 0 after allocation expiry date
		filters = frappe._dict(
			{
				"from_date": get_first_day(getdate()),
				"to_date": get_last_day(getdate()),
				"employee": employee,
			}
		)
		report = execute(filters)

		self.assertEqual(report[1][0].closing_balance, 0)
		self.assertEqual(report[1][0].leaves_expired, 5)

	def test_zero_balance_rows_are_excluded(self):
		used_type = create_leave_type(leave_type_name="_Test Used Leave Type")
		create_leave_type(leave_type_name="_Test Unused Leave Type")
		future_type = create_leave_type(leave_type_name="_Test Future Leave Type")

		make_allocation_record(
			employee=self.employee_id,
			leave_type=used_type.name,
			leaves=5,
			from_date=self.year_start,
			to_date=self.mid_year,
		)
		# starts after the report period, so it can't affect any balance
		make_allocation_record(
			employee=self.employee_id,
			leave_type=future_type.name,
			leaves=5,
			from_date=add_days(self.mid_year, 1),
			to_date=self.year_end,
		)

		filters = frappe._dict(
			{"from_date": self.year_start, "to_date": self.mid_year, "employee": self.employee_id}
		)
		module = "hrms.hr.report.employee_leave_balance.employee_leave_balance"
		with patch(f"{module}.get_balance_details", wraps=get_balance_details) as balance_details:
			report = execute(filters)

		balance_details.assert_called_once()
		self.assertEqual([row.leave_type for row in report[1]], [used_type.name])
		self.assertEqual(report[1][0].closing_balance, 5)

	def test_zero_rows_and_empty_headings_hidden_when_consolidated(self):
		used_type = create_leave_type(leave_type_name="_Test Used Leave Type")
		expired_type = create_leave_type(leave_type_name="_Test Expired Leave Type")
		other_employee = make_employee("test_emp_leave_balance_2@example.com", company="_Test Company")

		for employee in (self.employee_id, other_employee):
			make_allocation_record(
				employee=employee,
				leave_type=used_type.name,
				leaves=5,
				from_date=self.year_start,
				to_date=self.mid_year,
			)
		# has ledger entries, but all of them are dated before the report period
		past_allocation = make_allocation_record(
			employee=self.employee_id,
			leave_type=expired_type.name,
			leaves=5,
			from_date=add_days(self.year_start, -60),
			to_date=add_days(self.year_start, -31),
		)
		expire_allocation(past_allocation)

		filters = frappe._dict(
			{
				"from_date": self.year_start,
				"to_date": self.mid_year,
				"company": "_Test Company",
				"consolidate_leave_types": 1,
			}
		)
		module = "hrms.hr.report.employee_leave_balance.employee_leave_balance"
		with patch(f"{module}.get_balance_details", wraps=get_balance_details) as balance_details:
			report = execute(filters)

		# the expired pair is calculated, then dropped because every value is zero
		self.assertEqual(balance_details.call_count, 3)
		self.assertEqual(report[1][0], {"leave_type": used_type.name})
		employee_rows = report[1][1:]
		self.assertEqual({row.employee for row in employee_rows}, {self.employee_id, other_employee})
		self.assertTrue(all(row.closing_balance == 5 for row in employee_rows))
<<<<<<< HEAD
=======

	@freeze_time(f"{getdate().year}-06-10")
	@assign_holiday_list("_Test Emp Balance Holiday List", "_Test Company")
	def test_expired_leaves_exclude_reversal_of_backdated_leave(self):
		leave_type = create_leave_type(leave_type_name="_Test Backdated Report Leave").name
		from_date = get_first_day(add_months(getdate(), -1))
		to_date = get_last_day(from_date)
		allocation = make_allocation_record(
			employee=self.employee_id, leave_type=leave_type, from_date=from_date, to_date=to_date, leaves=10
		)
		expire_allocation(allocation)

		first_sunday = get_first_sunday(self.holiday_list, for_date=from_date)
		leave_application = frappe.new_doc(
			"Leave Application",
			employee=self.employee_id,
			leave_type=leave_type,
			from_date=add_days(first_sunday, 1),
			to_date=add_days(first_sunday, 2),
			posting_date=to_date,
			status="Approved",
		)
		leave_application.submit()

		filters = frappe._dict({"from_date": from_date, "to_date": to_date, "employee": self.employee_id})
		row = next(row for row in execute(filters)[1] if row.leave_type == leave_type)

		self.assertEqual(row.leaves_allocated, 10)
		self.assertEqual(row.leaves_taken, leave_application.total_leave_days)
		self.assertEqual(row.leaves_expired, 10 - leave_application.total_leave_days)
		self.assertEqual(row.closing_balance, 0)

	def test_opening_balance_only_includes_carry_forward_on_from_date(self):
		leave_type = create_leave_type(leave_type_name="_Test CF Opening Leave", is_carry_forward=1).name
		periods = [
			(add_months(self.year_start, months), add_days(add_months(self.year_start, months + 4), -1))
			for months in (0, 4, 8)
		]
		make_allocation_record(
			employee=self.employee_id,
			leave_type=leave_type,
			from_date=periods[0][0],
			to_date=periods[0][1],
			leaves=5,
		)
		second, third = (
			make_allocation_record(
				employee=self.employee_id,
				leave_type=leave_type,
				from_date=from_date,
				to_date=to_date,
				leaves=10,
				carry_forward=True,
			)
			for from_date, to_date in periods[1:]
		)

		filters = frappe._dict(
			{"from_date": periods[1][0], "to_date": periods[2][1], "employee": self.employee_id}
		)
		row = next(row for row in execute(filters)[1] if row.leave_type == leave_type)

		self.assertEqual(row.opening_balance, second.unused_leaves)
		self.assertEqual(row.leaves_allocated, 20 + third.unused_leaves)
		self.assertEqual(row.closing_balance, 10 + third.unused_leaves)
>>>>>>> b2e3559 (test: keep attendance, leave and payroll tests independent of the date)
