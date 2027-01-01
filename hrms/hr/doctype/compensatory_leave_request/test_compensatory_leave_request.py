# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.utils import add_days, add_months, getdate, today

from hrms.hr.doctype.attendance_request.test_attendance_request import get_employee
from hrms.hr.doctype.holiday_list_assignment.test_holiday_list_assignment import (
	create_holiday_list_assignment,
)
from hrms.hr.doctype.leave_allocation.test_leave_allocation import create_leave_allocation
from hrms.hr.doctype.leave_application.leave_application import get_leave_balance_on
from hrms.hr.doctype.leave_period.test_leave_period import create_leave_period
from hrms.hr.doctype.leave_type.test_leave_type import create_leave_type
from hrms.hr.doctype.shift_type.test_shift_type import setup_shift_type
from hrms.tests.test_utils import add_date_to_holiday_list
from hrms.tests.utils import HRMSTestSuite


class TestCompensatoryLeaveRequest(HRMSTestSuite):
	def setUp(self):
		create_leave_period(add_months(today(), -3), add_months(today(), 3), "_Test Company")
		self.holiday_list = "_Test Compensatory Leave"
		create_holiday_list()

		employee = get_employee()
		create_holiday_list_assignment("Employee", employee.name, self.holiday_list)

	def test_leave_balance_on_submit(self):
		"""check creation of leave allocation on submission of compensatory leave request"""
		employee = get_employee()
		mark_attendance(employee)
		compensatory_leave_request = get_compensatory_leave_request(employee.name)

		before = get_leave_balance_on(employee.name, compensatory_leave_request.leave_type, today())
		compensatory_leave_request.submit()

		self.assertEqual(
			get_leave_balance_on(employee.name, compensatory_leave_request.leave_type, add_days(today(), 1)),
			before + 1,
		)

	def test_leave_balance_on_cancel(self):
		"""check leave balance update on cancellation of compensatory leave request"""
		employee = get_employee()
		mark_attendance(employee, date=add_days(today(), -1))

		request_1 = get_compensatory_leave_request(employee.name, leave_date=add_days(today(), -1))

		request_1.submit()
		mark_attendance(employee)
		request_2 = get_compensatory_leave_request(employee.name)

		request_2.submit()
		# cancel today's compensatory leave request
		request_2.cancel()
		self.assertEqual(
			get_leave_balance_on(employee.name, request_2.leave_type, today()),
			1,
		)

	def test_allocation_update_on_submit(self):
		employee = get_employee()
		mark_attendance(employee, date=add_days(today(), -1))
		compensatory_leave_request = get_compensatory_leave_request(
			employee.name, leave_date=add_days(today(), -1)
		)
		compensatory_leave_request.submit()

		# leave allocation creation on submit
		leaves_allocated = frappe.db.get_value(
			"Leave Allocation",
			{"name": compensatory_leave_request.leave_allocation},
			["total_leaves_allocated"],
		)
		self.assertEqual(leaves_allocated, 1)

		mark_attendance(employee)
		compensatory_leave_request = get_compensatory_leave_request(employee.name)
		compensatory_leave_request.submit()

		# leave allocation updates on submission of second compensatory leave request
		leaves_allocated = frappe.db.get_value(
			"Leave Allocation",
			{"name": compensatory_leave_request.leave_allocation},
			["total_leaves_allocated"],
		)
		self.assertEqual(leaves_allocated, 2)

	def test_allocation_update_on_submit_on_multiple_allocations(self):
		"""Tests whether the correct allocation is updated when there are multiple allocations in the same leave period"""
		employee = get_employee()
		today = getdate()

		first_alloc_start = add_months(today, -3)
		first_alloc_end = add_days(today, -1)
		second_alloc_start = today
		second_alloc_end = add_months(today, 1)

		add_date_to_holiday_list(first_alloc_start, self.holiday_list)
		allocation_1 = create_leave_allocation(
			leave_type="Compensatory Off",
			employee=employee.name,
			from_date=first_alloc_start,
			to_date=first_alloc_end,
		)
		allocation_1.new_leaves_allocated = 0
		allocation_1.submit()

		add_date_to_holiday_list(second_alloc_start, self.holiday_list)
		allocation_2 = create_leave_allocation(
			leave_type="Compensatory Off",
			employee=employee.name,
			from_date=second_alloc_start,
			to_date=second_alloc_end,
		)
		allocation_2.new_leaves_allocated = 0
		allocation_2.submit()

		# adds leave balance in first allocation
		mark_attendance(employee, date=first_alloc_start)
		compensatory_leave_request = get_compensatory_leave_request(
			employee.name, leave_date=first_alloc_start
		)
		compensatory_leave_request.submit()
		allocation_1.reload()
		self.assertEqual(allocation_1.total_leaves_allocated, 1)

		# adds leave balance in second allocation
		mark_attendance(employee, date=second_alloc_start)
		compensatory_leave_request = get_compensatory_leave_request(
			employee.name, leave_date=second_alloc_start
		)
		compensatory_leave_request.submit()
		allocation_2.reload()
		self.assertEqual(allocation_2.total_leaves_allocated, 1)

	def test_creation_of_leave_ledger_entry_on_submit(self):
		"""check creation of leave ledger entry on submission of leave request"""
		employee = get_employee()
		mark_attendance(employee)
		compensatory_leave_request = get_compensatory_leave_request(employee.name)
		compensatory_leave_request.submit()

		filters = dict(transaction_name=compensatory_leave_request.leave_allocation)
		leave_ledger_entry = frappe.get_all("Leave Ledger Entry", fields="*", filters=filters)

		self.assertEqual(len(leave_ledger_entry), 1)
		self.assertEqual(leave_ledger_entry[0].employee, compensatory_leave_request.employee)
		self.assertEqual(leave_ledger_entry[0].leave_type, compensatory_leave_request.leave_type)
		self.assertEqual(leave_ledger_entry[0].leaves, 1)

		# check reverse leave ledger entry on cancellation
		compensatory_leave_request.cancel()
		leave_ledger_entry = frappe.get_all(
			"Leave Ledger Entry", fields="*", filters=filters, order_by="creation desc"
		)

		self.assertEqual(len(leave_ledger_entry), 2)
		self.assertEqual(leave_ledger_entry[0].employee, compensatory_leave_request.employee)
		self.assertEqual(leave_ledger_entry[0].leave_type, compensatory_leave_request.leave_type)
		self.assertEqual(leave_ledger_entry[0].leaves, -1)

	def test_half_day_compensatory_leave(self):
		employee = get_employee()
		mark_attendance(employee, status="Half Day", half_day_status="Absent")
		date = today()
		compensatory_leave_request = frappe.new_doc("Compensatory Leave Request")
		compensatory_leave_request.update(
			dict(
				employee=employee.name,
				leave_type="Compensatory Off",
				work_from_date=date,
				work_end_date=date,
				reason="test",
			)
		)

		# cannot apply for full day compensatory leave for a half day attendance
		self.assertRaises(frappe.ValidationError, compensatory_leave_request.submit)

		compensatory_leave_request.half_day = 1
		compensatory_leave_request.half_day_date = date
		compensatory_leave_request.submit()

		# check creation of leave ledger entry on submission of leave request
		leave_ledger_entry = frappe.get_all(
			"Leave Ledger Entry",
			fields="*",
			filters={"transaction_name": compensatory_leave_request.leave_allocation},
		)

		self.assertEqual(leave_ledger_entry[0].leaves, 0.5)

	def test_half_day_on_multiple_days(self):
		employee = get_employee()
		yesterday = add_days(today(), -1)
		mark_attendance(employee, date=yesterday, status="Half Day", half_day_status="Absent")
		mark_attendance(employee, status="Half Day", half_day_status="Absent")

		compensatory_leave_request = frappe.new_doc("Compensatory Leave Request")
		compensatory_leave_request.update(
			dict(
				employee=employee.name,
				leave_type="Compensatory Off",
				work_from_date=yesterday,
				work_end_date=today(),
				half_day=1,
				half_day_date=yesterday,
				reason="test",
			)
		)

		# today is also a half day, so it cannot be counted as a full day
		self.assertRaises(frappe.ValidationError, compensatory_leave_request.submit)

		compensatory_leave_request.work_end_date = yesterday
		compensatory_leave_request.submit()
		self.assertEqual(
			frappe.db.get_value(
				"Leave Allocation", compensatory_leave_request.leave_allocation, "total_leaves_allocated"
			),
			0.5,
		)

	def test_two_shifts_on_a_day_do_not_cover_an_absent_day(self):
		employee = get_employee()
		yesterday = add_days(today(), -1)
		for shift, start_time, end_time in (
			("_Test Comp Morning", "06:00:00", "10:00:00"),
			("_Test Comp Evening", "16:00:00", "20:00:00"),
		):
			setup_shift_type(shift_type=shift, start_time=start_time, end_time=end_time)
			frappe.get_doc(
				doctype="Attendance",
				employee=employee.name,
				attendance_date=yesterday,
				status="Present",
				shift=shift,
			).submit()

		request = frappe.get_doc(
			doctype="Compensatory Leave Request",
			employee=employee.name,
			leave_type="Compensatory Off",
			work_from_date=yesterday,
			work_end_date=today(),
			reason="test",
		)
		self.assertRaisesRegex(frappe.ValidationError, "not present all day", request.insert)

		mark_attendance(employee)
		request.insert()

	def test_request_on_leave_period_boundary(self):
		frappe.db.delete("Leave Period")
		create_leave_period("2023-01-01", "2023-12-31", "_Test Company")
		create_holiday_list("2023-01-01", "2023-12-31")

		employee = get_employee()
		boundary_date = "2023-12-31"
		add_date_to_holiday_list(boundary_date, self.holiday_list)
		mark_attendance(employee, boundary_date, "Present")

		# no leave period found of "2024-01-01"
		compensatory_leave_request = frappe.new_doc("Compensatory Leave Request")
		compensatory_leave_request.update(
			dict(
				employee=employee.name,
				leave_type="Compensatory Off",
				work_from_date=boundary_date,
				work_end_date=boundary_date,
				reason="test",
			)
		)
		compensatory_leave_request.insert()
		self.assertRaises(frappe.ValidationError, compensatory_leave_request.submit)

		create_leave_period("2024-01-01", "2024-12-31", "_Test Company")
		compensatory_leave_request.reload()
		compensatory_leave_request.submit()

	def test_carry_forwarded_leaves_not_added_to_new_leaves(self):
		employee = get_employee()
		leave_type = create_leave_type(leave_type_name="_Test Compensatory CF", is_carry_forward=1)
		leave_type.db_set("is_compensatory", 1)

		create_leave_allocation(
			leave_type=leave_type.name,
			employee=employee.name,
			from_date=add_months(today(), -9),
			to_date=add_days(add_months(today(), -3), -1),
			new_leaves_allocated=5,
		).submit()
		allocation = create_leave_allocation(
			leave_type=leave_type.name,
			employee=employee.name,
			from_date=add_months(today(), -3),
			to_date=add_months(today(), 3),
			new_leaves_allocated=10,
			carry_forward=1,
		)
		allocation.submit()
		self.assertEqual(allocation.unused_leaves, 5)

		mark_attendance(employee)
		request = frappe.get_doc(
			doctype="Compensatory Leave Request",
			employee=employee.name,
			leave_type=leave_type.name,
			work_from_date=today(),
			work_end_date=today(),
			reason="test",
		).insert()
		request.submit()

		allocation.reload()
		self.assertEqual(allocation.new_leaves_allocated, 11)
		self.assertEqual(allocation.total_leaves_allocated, 16)

		request.cancel()
		allocation.reload()
		self.assertEqual(allocation.new_leaves_allocated, 10)
		self.assertEqual(allocation.total_leaves_allocated, 15)

	def test_non_compensatory_leave_type(self):
		employee = get_employee()
		mark_attendance(employee)
		request = frappe.get_doc(
			doctype="Compensatory Leave Request",
			employee=employee.name,
			leave_type="_Test Leave Type",
			work_from_date=today(),
			work_end_date=today(),
			reason="test",
		)
		self.assertRaises(frappe.ValidationError, request.insert)


def get_compensatory_leave_request(employee, leave_date=None):
	if not leave_date:
		leave_date = today()

	prev_comp_leave_req = frappe.db.get_value(
		"Compensatory Leave Request",
		dict(
			leave_type="Compensatory Off",
			work_from_date=leave_date,
			work_end_date=leave_date,
			employee=employee,
		),
		"name",
	)
	if prev_comp_leave_req:
		return frappe.get_doc("Compensatory Leave Request", prev_comp_leave_req)

	return frappe.get_doc(
		dict(
			doctype="Compensatory Leave Request",
			employee=employee,
			leave_type="Compensatory Off",
			work_from_date=leave_date,
			work_end_date=leave_date,
			reason="test",
		)
	).insert()


def mark_attendance(employee, date=None, status="Present", half_day_status=None):
	if not date:
		date = today()

	if not frappe.db.exists(
		dict(doctype="Attendance", employee=employee.name, attendance_date=date, status="Present")
	):
		attendance = frappe.get_doc(
			{
				"doctype": "Attendance",
				"employee": employee.name,
				"attendance_date": date,
				"status": status,
				"half_day_status": half_day_status,
			}
		)
		attendance.save()
		attendance.submit()


def create_holiday_list(from_date=None, to_date=None):
	list_name = "_Test Compensatory Leave"
	if frappe.db.exists("Holiday List", list_name):
		frappe.db.delete("Holiday List", list_name)
		frappe.db.delete("Holiday", {"parent": list_name})

	if from_date:
		holiday_date = add_days(from_date, 1)
	else:
		holiday_date = today()

	holiday_list = frappe.get_doc(
		{
			"doctype": "Holiday List",
			"from_date": from_date or add_months(today(), -3),
			"to_date": to_date or add_months(today(), 3),
			"holidays": [
				{"description": "Test Holiday", "holiday_date": holiday_date},
				{"description": "Test Holiday 1", "holiday_date": add_days(holiday_date, -1)},
			],
			"holiday_list_name": list_name,
		}
	)
	holiday_list.save()
