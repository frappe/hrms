# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

import frappe
from frappe.permissions import add_user_permission, clear_user_permissions_for_doctype
from frappe.utils import (
	add_days,
	add_months,
	get_first_day,
	get_last_day,
	get_year_ending,
	get_year_start,
	getdate,
	nowdate,
)

from erpnext.setup.doctype.employee.employee import is_holiday
from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.attendance.attendance import mark_attendance
from hrms.hr.doctype.holiday_list_assignment.test_holiday_list_assignment import (
	assign_holiday_list,
	create_holiday_list_assignment,
)
from hrms.hr.doctype.leave_allocation.test_leave_allocation import create_leave_allocation
from hrms.hr.doctype.leave_application.leave_application import (
	InsufficientLeaveBalanceError,
	LeaveAcrossAllocationsError,
	LeaveDayBlockedError,
	NotAnOptionalHoliday,
	OverlapError,
	get_events,
	get_leave_allocation_records,
	get_leave_balance_on,
	get_leave_details,
	get_new_and_cf_leaves_taken,
)
from hrms.hr.doctype.leave_ledger_entry.leave_ledger_entry import expire_allocation
from hrms.hr.doctype.leave_policy_assignment.leave_policy_assignment import (
	create_assignment_for_multiple_employees,
)
from hrms.hr.doctype.leave_type.test_leave_type import create_leave_type
from hrms.payroll.doctype.salary_slip.test_salary_slip import (
	make_employee_salary_slip,
	make_holiday_list,
	make_leave_application,
)
from hrms.tests.test_utils import add_date_to_holiday_list, create_department, get_first_sunday
from hrms.tests.utils import HRMSTestSuite, make_user


class TestLeaveApplication(HRMSTestSuite):
	def setUp(self):
		frappe.set_user("Administrator")
		employee = get_employee()
		self.leave_application = frappe.get_value(
			"Leave Application",
			{"employee": employee.name, "from_date": "2013-05-01", "leave_type": "_Test Leave Type"},
			"name",
		)

		from_date = get_year_start(getdate())
		to_date = get_year_ending(getdate())
		self.holiday_list = make_holiday_list(from_date=from_date, to_date=to_date)
		# list_without_weekly_offs
		make_holiday_list(
			"Holiday List w/o Weekly Offs", from_date=from_date, to_date=to_date, add_weekly_offs=False
		)

	def _clear_roles(self):
		has_role = frappe.qb.DocType("Has Role")
		frappe.qb.from_(has_role).delete().where(
			has_role.parent.isin(["test@example.com", "test1@example.com", "test2@example.com"])
		).run()

	def get_application(self, doc):
		application = frappe.copy_doc(frappe.get_doc("Leave Application", doc))
		application.from_date = "2013-01-01"
		application.to_date = "2013-01-05"
		return application

	def get_non_holiday_date(self, employee, date):
		while is_holiday(employee=employee, date=date):
			date = add_days(date, -1)
		return date

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_validate_application_across_allocations(self):
		# Test validation for application dates when negative balance is disabled
		leave_type = frappe.get_doc(
			leave_type_name="Test Leave Validation", doctype="Leave Type", allow_negative=False
		).insert()

		employee = get_employee()
		date = getdate()
		first_sunday = get_first_sunday(self.holiday_list, for_date=get_year_start(date))

		leave_application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type=leave_type.name,
			from_date=add_days(first_sunday, 1),
			to_date=add_days(first_sunday, 4),
			company="_Test Company",
			status="Approved",
			leave_approver="test@example.com",
		)
		# Application period cannot be outside leave allocation period
		self.assertRaises(frappe.ValidationError, leave_application.insert)

		make_allocation_record(
			leave_type=leave_type.name, from_date=get_year_start(date), to_date=get_year_ending(date)
		)

		leave_application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type=leave_type.name,
			from_date=add_days(first_sunday, -10),
			to_date=add_days(first_sunday, 1),
			company="_Test Company",
			status="Approved",
			leave_approver="test@example.com",
		)

		# Application period cannot be across two allocation records
		self.assertRaises(LeaveAcrossAllocationsError, leave_application.insert)

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_insufficient_leave_balance_validation(self):
		# CASE 1: Validation when allow negative is disabled
		frappe.delete_doc_if_exists("Leave Type", "Test Leave Validation", force=1)
		leave_type = frappe.get_doc(
			leave_type_name="Test Leave Validation", doctype="Leave Type", allow_negative=False
		).insert()

		employee = get_employee()
		date = getdate()
		first_sunday = get_first_sunday(self.holiday_list, for_date=get_year_start(date))

		# allocate 2 leaves, apply for more
		make_allocation_record(
			leave_type=leave_type.name,
			from_date=get_year_start(date),
			to_date=get_year_ending(date),
			leaves=2,
		)
		leave_application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type=leave_type.name,
			from_date=add_days(first_sunday, 1),
			to_date=add_days(first_sunday, 3),
			company="_Test Company",
			status="Approved",
			leave_approver="test@example.com",
		)
		self.assertRaises(InsufficientLeaveBalanceError, leave_application.insert)

		# CASE 2: Allows creating application with a warning message when allow negative is enabled
		frappe.db.set_value("Leave Type", "Test Leave Validation", "allow_negative", True)
		make_leave_application(
			employee.name, add_days(first_sunday, 1), add_days(first_sunday, 3), leave_type.name
		)

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_separate_leave_ledger_entry_for_boundary_applications(self):
		# When application falls in 2 different allocations and Allow Negative is enabled
		# creates separate leave ledger entries
		frappe.delete_doc_if_exists("Leave Type", "Test Leave Validation", force=1)
		leave_type = frappe.get_doc(
			leave_type_name="Test Leave Validation",
			doctype="Leave Type",
			allow_negative=True,
			include_holiday=True,
		).insert()

		employee = get_employee()
		date = getdate()
		year_start = getdate(get_year_start(date))
		year_end = getdate(get_year_ending(date))

		make_allocation_record(leave_type=leave_type.name, from_date=year_start, to_date=year_end)
		# application across allocations

		# CASE 1: from date has no allocation, to date has an allocation / both dates have allocation
		start_date = add_days(year_start, -10)
		application = make_leave_application(
			employee.name,
			start_date,
			add_days(year_start, 3),
			leave_type.name,
			half_day=1,
			half_day_date=start_date,
		)

		# 2 separate leave ledger entries
		ledgers = frappe.db.get_all(
			"Leave Ledger Entry",
			{"transaction_type": "Leave Application", "transaction_name": application.name},
			["leaves", "from_date", "to_date"],
			order_by="from_date",
		)
		self.assertEqual(len(ledgers), 2)

		self.assertEqual(ledgers[0].from_date, application.from_date)
		self.assertEqual(ledgers[0].to_date, add_days(year_start, -1))

		self.assertEqual(ledgers[1].from_date, year_start)
		self.assertEqual(ledgers[1].to_date, application.to_date)

		# CASE 2: from date has an allocation, to date has no allocation
		application = make_leave_application(
			employee.name, add_days(year_end, -3), add_days(year_end, 5), leave_type.name
		)

		# 2 separate leave ledger entries
		ledgers = frappe.db.get_all(
			"Leave Ledger Entry",
			{"transaction_type": "Leave Application", "transaction_name": application.name},
			["leaves", "from_date", "to_date"],
			order_by="from_date",
		)
		self.assertEqual(len(ledgers), 2)

		self.assertEqual(ledgers[0].from_date, application.from_date)
		self.assertEqual(ledgers[0].to_date, year_end)

		self.assertEqual(ledgers[1].from_date, add_days(year_end, 1))
		self.assertEqual(ledgers[1].to_date, application.to_date)

	def test_overwrite_attendance(self):
		"""check attendance is automatically created on leave approval"""
		# make_allocation_record()
		application = self.get_application(self.leave_application)
		application.status = "Approved"
		application.from_date = "2018-01-01"
		application.to_date = "2018-01-03"
		application.insert()
		application.submit()

		attendance = frappe.get_all(
			"Attendance",
			["name", "status", "attendance_date"],
			dict(attendance_date=("between", ["2018-01-01", "2018-01-03"]), docstatus=("!=", 2)),
		)

		# attendance created for all 3 days
		self.assertEqual(len(attendance), 3)

		# all on leave
		self.assertTrue(all([d.status == "On Leave" for d in attendance]))

		# dates
		dates = [d.attendance_date for d in attendance]
		for d in ("2018-01-01", "2018-01-02", "2018-01-03"):
			self.assertTrue(getdate(d) in dates)

	def test_overwrite_half_day_attendance(self):
		mark_attendance("_T-Employee-00001", "2023-01-02", "Absent")

		make_allocation_record(from_date="2023-01-01", to_date="2023-12-31")
		application = self.get_application(self.leave_application)
		application.status = "Approved"
		application.from_date = "2023-01-02"
		application.to_date = "2023-01-02"
		application.half_day = 1
		application.half_day_date = "2023-01-02"
		application.submit()

		attendance = frappe.db.get_value(
			"Attendance",
			{"attendance_date": "2023-01-02"},
			["status", "leave_type", "leave_application"],
			as_dict=True,
		)

		self.assertEqual(attendance.status, "Half Day")
		self.assertEqual(attendance.leave_type, "_Test Leave Type")
		self.assertEqual(attendance.leave_application, application.name)

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_attendance_for_include_holidays(self):
		# Case 1: leave type with 'Include holidays within leaves as leaves' enabled
		frappe.delete_doc_if_exists("Leave Type", "Test Include Holidays", force=1)
		leave_type = frappe.get_doc(
			leave_type_name="Test Include Holidays", doctype="Leave Type", include_holiday=True
		).insert()

		date = getdate()
		make_allocation_record(
			leave_type=leave_type.name, from_date=get_year_start(date), to_date=get_year_ending(date)
		)

		employee = get_employee()
		first_sunday = get_first_sunday(self.holiday_list)

		leave_application = make_leave_application(
			employee.name, first_sunday, add_days(first_sunday, 3), leave_type.name
		)
		leave_application.reload()
		self.assertEqual(leave_application.total_leave_days, 4)
		self.assertEqual(frappe.db.count("Attendance", {"leave_application": leave_application.name}), 4)

		leave_application.cancel()

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_attendance_update_for_exclude_holidays(self):
		# Case 2: leave type with 'Include holidays within leaves as leaves' disabled
		frappe.delete_doc_if_exists("Leave Type", "Test Do Not Include Holidays", force=1)
		leave_type = frappe.get_doc(
			{
				"leave_type_name": "Test Do Not Include Holidays",
				"doctype": "Leave Type",
				"include_holiday": False,
			}
		).insert()

		date = getdate()
		make_allocation_record(
			leave_type=leave_type.name, from_date=get_year_start(date), to_date=get_year_ending(date)
		)

		employee = get_employee()
		first_sunday = get_first_sunday(self.holiday_list)

		# already marked attendance on a holiday should be deleted in this case
		config = {"doctype": "Attendance", "employee": employee.name, "status": "Present"}
		attendance_on_holiday = frappe.get_doc(config)
		attendance_on_holiday.attendance_date = first_sunday
		attendance_on_holiday.flags.ignore_validate = True
		attendance_on_holiday.save()

		# already marked attendance on a non-holiday should be updated
		attendance = frappe.get_doc(config)
		attendance.attendance_date = add_days(first_sunday, 3)
		attendance.flags.ignore_validate = True
		attendance.save()

		leave_application = make_leave_application(
			employee.name, first_sunday, add_days(first_sunday, 3), leave_type.name, employee.company
		)
		leave_application.reload()

		# holiday should be excluded while marking attendance
		self.assertEqual(leave_application.total_leave_days, 3)
		self.assertEqual(frappe.db.count("Attendance", {"leave_application": leave_application.name}), 3)

		# attendance on holiday deleted
		self.assertFalse(frappe.db.exists("Attendance", attendance_on_holiday.name))

		# attendance on non-holiday updated
		self.assertEqual(frappe.db.get_value("Attendance", attendance.name, "status"), "On Leave")

	def test_block_list(self):
		self._clear_roles()

		from frappe.utils.user import add_role

		add_role("test1@example.com", "HR User")
		clear_user_permissions_for_doctype("Employee")

		frappe.db.set_value(
			"Department", "_Test Department - _TC", "leave_block_list", "_Test Leave Block List"
		)

		application = self.get_application(self.leave_application)
		application.insert()
		application.reload()
		application.status = "Approved"
		self.assertRaises(LeaveDayBlockedError, application.submit)

		frappe.set_user("test1@example.com")

		application.reload()
		application.status = "Approved"
		self.assertTrue(application.submit())

	def test_overlap(self):
		self._clear_roles()
		# self._clear_applications()

		from frappe.utils.user import add_role

		add_role("test@example.com", "Employee")
		frappe.set_user("test@example.com")

		# make_allocation_record()

		application = self.get_application(self.leave_application)
		application.insert()

		application = self.get_application(self.leave_application)
		self.assertRaises(OverlapError, application.insert)

	def test_overlap_with_half_day_1(self):
		self._clear_roles()
		# self._clear_applications()

		from frappe.utils.user import add_role

		add_role("test@example.com", "Employee")
		frappe.set_user("test@example.com")

		# make_allocation_record()

		# leave from 1-5, half day on 3rd
		application = self.get_application(self.leave_application)
		application.half_day = 1
		application.half_day_date = "2013-01-03"
		application.insert()

		# Apply again for a half day leave on 3rd
		application = self.get_application(self.leave_application)
		application.from_date = "2013-01-03"
		application.to_date = "2013-01-03"
		application.half_day = 1
		application.half_day_date = "2013-01-03"
		application.insert()

		# Apply again for a half day leave on 3rd
		application = self.get_application(self.leave_application)
		application.from_date = "2013-01-03"
		application.to_date = "2013-01-03"
		application.half_day = 1
		application.half_day_date = "2013-01-03"

		self.assertRaises(OverlapError, application.insert)

	def test_overlap_with_half_day_2(self):
		self._clear_roles()
		# self._clear_applications()

		from frappe.utils.user import add_role

		add_role("test@example.com", "Employee")

		frappe.set_user("test@example.com")

		# make_allocation_record()

		# leave from 1-5, no half day
		application = self.get_application(self.leave_application)
		application.insert()

		# Apply again for a half day leave on 1st
		application = self.get_application(self.leave_application)
		application.half_day = 1
		application.half_day_date = application.from_date

		self.assertRaises(OverlapError, application.insert)

	def test_overlap_with_half_day_3(self):
		self._clear_roles()
		# self._clear_applications()

		from frappe.utils.user import add_role

		add_role("test@example.com", "Employee")

		frappe.set_user("test@example.com")

		# make_allocation_record()

		# leave from 1-5, half day on 5th
		application = self.get_application(self.leave_application)
		application.half_day = 1
		application.half_day_date = "2013-01-05"
		application.insert()

		# Apply leave from 4-7, half day on 5th
		application = self.get_application(self.leave_application)
		application.from_date = "2013-01-04"
		application.to_date = "2013-01-07"
		application.half_day = 1
		application.half_day_date = "2013-01-05"

		self.assertRaises(OverlapError, application.insert)

		# Apply leave from 5-7, half day on 5th
		application = self.get_application(self.leave_application)
		application.from_date = "2013-01-05"
		application.to_date = "2013-01-07"
		application.half_day = 1
		application.half_day_date = "2013-01-05"
		application.insert()

	def test_overlap_with_half_day_on_today(self):
		from erpnext.setup.doctype.employee.employee import get_holiday_list_for_employee

		self._clear_roles()

		from frappe.utils.user import add_role

		# a NULL half_day_date on the full day leave coerces to today (getdate(None)), so
		# the overlap must be exercised on today itself; make today a working day so the
		# test still holds when the suite runs on a weekend
		holiday_list = get_holiday_list_for_employee(get_employee().name)
		frappe.db.delete("Holiday", {"parent": holiday_list, "holiday_date": nowdate()})

		add_role("test@example.com", "Employee")
		frappe.set_user("test@example.com")

		# allocate leave covering today so the applications aren't rejected for
		# being outside the allocation period
		date = getdate()
		make_allocation_record(
			employee=get_employee().name,
			leave_type="_Test Leave Type",
			from_date=get_year_start(date),
			to_date=get_year_ending(date),
		)

		# full day leave on today (half_day_date stays NULL)
		application = self.get_application(self.leave_application)
		application.from_date = application.to_date = nowdate()
		application.insert()

		# a half day leave on the same day must overlap the existing full day leave
		application = self.get_application(self.leave_application)
		application.from_date = application.to_date = nowdate()
		application.half_day = 1
		application.half_day_date = nowdate()

		self.assertRaises(OverlapError, application.insert)

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_optional_leave(self):
		leave_period = get_leave_period(current=True)
		today = nowdate()
		holiday_list = "Test Holiday List for Optional Holiday"
		employee = get_employee()

		first_sunday = get_first_sunday(self.holiday_list)
		optional_leave_date = add_days(first_sunday, 1)

		if not frappe.db.exists("Holiday List", holiday_list):
			frappe.get_doc(
				doctype="Holiday List",
				holiday_list_name=holiday_list,
				from_date=add_months(today, -6),
				to_date=add_months(today, 6),
				holidays=[dict(holiday_date=optional_leave_date, description="Test")],
			).insert()

		frappe.db.set_value("Leave Period", leave_period.name, "optional_holiday_list", holiday_list)
		leave_type = "Test Optional Type"
		if not frappe.db.exists("Leave Type", leave_type):
			frappe.get_doc(leave_type_name=leave_type, doctype="Leave Type", is_optional_leave=1).insert()

		allocate_leaves(employee, leave_period, leave_type, 10)

		date = add_days(first_sunday, 2)

		leave_application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			company="_Test Company",
			description="_Test Reason",
			leave_type=leave_type,
			from_date=date,
			to_date=date,
		)

		# can only apply on optional holidays
		self.assertRaises(NotAnOptionalHoliday, leave_application.insert)
		leave_application.from_date = optional_leave_date
		leave_application.to_date = optional_leave_date
		leave_application.status = "Approved"
		leave_application.insert()
		leave_application.submit()

		# check leave balance is reduced
		self.assertEqual(get_leave_balance_on(employee.name, leave_type, optional_leave_date), 9)

	def test_leaves_allowed(self):
		employee = get_employee()
		leave_period = get_leave_period(current=True)
		frappe.delete_doc_if_exists("Leave Type", "Test Leave Type", force=1)
		leave_type = frappe.get_doc(
			leave_type_name="Test Leave Type", doctype="Leave Type", max_leaves_allowed=5
		).insert()

		date = add_days(nowdate(), -7)

		allocate_leaves(employee, leave_period, leave_type.name, 5)

		leave_application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type=leave_type.name,
			description="_Test Reason",
			from_date=date,
			to_date=add_days(date, 2),
			company="_Test Company",
			docstatus=1,
			status="Approved",
		)
		leave_application.submit()

		leave_application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type=leave_type.name,
			description="_Test Reason",
			from_date=add_days(date, 4),
			to_date=add_days(date, 8),
			company="_Test Company",
			docstatus=1,
			status="Approved",
		)
		self.assertRaises(frappe.ValidationError, leave_application.insert)

	def test_applicable_after(self):
		employee = get_employee()
		leave_period = get_leave_period(current=True)

		leave_type = frappe.get_doc(
			leave_type_name="Test Leave Type", doctype="Leave Type", applicable_after=15
		).insert()
		date = add_days(nowdate(), -7)
		frappe.db.set_value("Employee", employee.name, "date_of_joining", date)
		allocate_leaves(employee, leave_period, leave_type.name, 10)

		leave_application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type=leave_type.name,
			description="_Test Reason",
			from_date=date,
			to_date=add_days(date, 4),
			company="_Test Company",
			docstatus=1,
			status="Approved",
		)

		self.assertRaises(frappe.ValidationError, leave_application.insert)

		frappe.delete_doc_if_exists("Leave Type", "Test Leave Type 1", force=1)
		leave_type_1 = frappe.get_doc(leave_type_name="Test Leave Type 1", doctype="Leave Type").insert()

		allocate_leaves(employee, leave_period, leave_type_1.name, 10)

		leave_application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type=leave_type_1.name,
			description="_Test Reason",
			from_date=date,
			to_date=add_days(date, 4),
			company="_Test Company",
			docstatus=1,
			status="Approved",
		)

		self.assertTrue(leave_application.insert())
		frappe.db.set_value("Employee", employee.name, "date_of_joining", "2010-01-01")

	def test_max_continuous_leaves(self):
		employee = get_employee()
		leave_period = get_leave_period(current=True)
		frappe.delete_doc_if_exists("Leave Type", "Test Leave Type", force=1)
		leave_type = frappe.get_doc(
			leave_type_name="Test Leave Type",
			doctype="Leave Type",
			max_leaves_allowed=15,
			max_continuous_days_allowed=3,
		).insert()

		date = add_days(nowdate(), -7)

		allocate_leaves(employee, leave_period, leave_type.name, 10)

		leave_application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type=leave_type.name,
			description="_Test Reason",
			from_date=date,
			to_date=add_days(date, 4),
			company="_Test Company",
			docstatus=1,
			status="Approved",
		)

		self.assertRaises(frappe.ValidationError, leave_application.insert)

	@assign_holiday_list("_Test Holiday List", "_Test Company")
	def test_max_consecutive_leaves_across_leave_applications(self):
		employee = get_employee()
		leave_type = frappe.get_doc(
			leave_type_name="Test Consecutive Leave Type",
			doctype="Leave Type",
			max_continuous_days_allowed=10,
		).insert()
		make_allocation_record(
			employee=employee.name, leave_type=leave_type.name, from_date="2013-01-01", to_date="2013-12-31"
		)

		# before
		frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type=leave_type.name,
			from_date="2013-01-30",
			to_date="2013-02-03",
			company="_Test Company",
			status="Approved",
		).insert()

		# after
		frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type=leave_type.name,
			from_date="2013-02-06",
			to_date="2013-02-10",
			company="_Test Company",
			status="Approved",
		).insert()

		# current
		from_date = getdate("2013-02-04")
		to_date = getdate("2013-02-05")
		leave_application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type=leave_type.name,
			from_date=from_date,
			to_date=to_date,
			company="_Test Company",
			status="Approved",
		)

		# 11 consecutive leaves
		self.assertRaises(frappe.ValidationError, leave_application.insert)

	@assign_holiday_list("_Test Holiday List", "_Test Company")
	def test_max_consecutive_leaves_when_editing_application(self):
		employee = frappe._dict(
			name=make_employee("test_consecutive_edit@example.com", company="_Test Company")
		)
		leave_type = frappe.get_doc(
			leave_type_name="Test Consecutive Edit Leave Type",
			doctype="Leave Type",
			max_continuous_days_allowed=3,
		).insert()
		make_allocation_record(
			employee=employee.name, leave_type=leave_type.name, from_date="2013-01-01", to_date="2013-12-31"
		)

		leave_application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type=leave_type.name,
			from_date="2013-03-04",
			to_date="2013-03-06",
			company="_Test Company",
			status="Open",
		).insert()

		# move the same 3 leaves to the days right after the saved dates
		leave_application.from_date = "2013-03-07"
		leave_application.to_date = "2013-03-09"
		leave_application.save()

		self.assertEqual(leave_application.total_leave_days, 3)

	def test_leave_balance_near_allocaton_expiry(self):
		employee = get_employee()
		leave_type = create_leave_type(
			leave_type_name="_Test_CF_leave_expiry",
			is_carry_forward=1,
			expire_carry_forwarded_leaves_after_days=90,
		)

		create_carry_forwarded_allocation(employee, leave_type)
		details = get_leave_balance_on(
			employee.name, leave_type.name, nowdate(), add_days(nowdate(), 8), for_consumption=True
		)

		self.assertEqual(details.leave_balance_for_consumption, 21)
		self.assertEqual(details.leave_balance, 30)

	# test to not consider current leave in leave balance while submitting
	def test_current_leave_on_submit(self):
		employee = get_employee()

		leave_type = "Sick Leave"
		if not frappe.db.exists("Leave Type", leave_type):
			frappe.get_doc(leave_type_name=leave_type, doctype="Leave Type").insert()

		allocation = frappe.get_doc(
			doctype="Leave Allocation",
			employee=employee.name,
			leave_type=leave_type,
			from_date="2018-10-01",
			to_date="2018-10-10",
			new_leaves_allocated=1,
		)
		allocation.insert(ignore_permissions=True)
		allocation.submit()
		leave_application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type=leave_type,
			description="_Test Reason",
			from_date="2018-10-02",
			to_date="2018-10-02",
			company="_Test Company",
			status="Approved",
			leave_approver="test@example.com",
		)
		self.assertTrue(leave_application.insert())
		leave_application.submit()
		self.assertEqual(leave_application.docstatus, 1)

	def test_creation_of_leave_ledger_entry_on_submit(self):
		employee = get_employee()

		leave_type = create_leave_type(leave_type_name="Test Leave Type 1")

		leave_allocation = create_leave_allocation(
			employee=employee.name, employee_name=employee.employee_name, leave_type=leave_type.name
		)
		leave_allocation.submit()

		leave_application = frappe.get_doc(
			dict(
				doctype="Leave Application",
				employee=employee.name,
				leave_type=leave_type.name,
				from_date=add_days(nowdate(), 1),
				to_date=add_days(nowdate(), 4),
				description="_Test Reason",
				company="_Test Company",
				docstatus=1,
				status="Approved",
			)
		)
		leave_application.submit()
		leave_ledger_entry = frappe.get_all(
			"Leave Ledger Entry", fields="*", filters=dict(transaction_name=leave_application.name)
		)

		self.assertEqual(leave_ledger_entry[0].employee, leave_application.employee)
		self.assertEqual(leave_ledger_entry[0].leave_type, leave_application.leave_type)
		self.assertEqual(leave_ledger_entry[0].leaves, leave_application.total_leave_days * -1)

		# check if leave ledger entry is deleted on cancellation
		leave_application.cancel()
		self.assertFalse(frappe.db.exists("Leave Ledger Entry", {"transaction_name": leave_application.name}))

	@assign_holiday_list("Holiday List w/o Weekly Offs", "_Test Company")
	def test_ledger_entry_creation_on_intermediate_allocation_expiry(self):
		employee = get_employee()
		leave_type = create_leave_type(
			leave_type_name="_Test_CF_leave_expiry",
			is_carry_forward=1,
			expire_carry_forwarded_leaves_after_days=90,
			include_holiday=True,
		)

		create_carry_forwarded_allocation(employee, leave_type)

		half_day_date = add_days(nowdate(), -3)
		from_date = add_days(half_day_date, 0)
		to_date = add_days(half_day_date, 10)

		leave_application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type=leave_type.name,
			from_date=from_date,
			to_date=to_date,
			half_day=1,
			half_day_date=half_day_date,
			description="_Test Reason",
			company="_Test Company",
			docstatus=1,
			status="Approved",
		)
		leave_application.submit()

		leave_ledger_entry = frappe.get_all(
			"Leave Ledger Entry", "*", filters=dict(transaction_name=leave_application.name)
		)

		self.assertEqual(len(leave_ledger_entry), 2)
		self.assertEqual(leave_ledger_entry[0].employee, leave_application.employee)
		self.assertEqual(leave_ledger_entry[0].leave_type, leave_application.leave_type)
		self.assertEqual(leave_ledger_entry[0].leaves, -8.5)
		self.assertEqual(leave_ledger_entry[1].leaves, -2.0)

	def test_leave_application_creation_after_expiry(self):
		# test leave balance for carry forwarded allocation
		employee = get_employee()
		leave_type = create_leave_type(
			leave_type_name="_Test_CF_leave_expiry",
			is_carry_forward=1,
			expire_carry_forwarded_leaves_after_days=90,
		)

		create_carry_forwarded_allocation(employee, leave_type)

		self.assertEqual(
			get_leave_balance_on(
				employee.name, leave_type.name, add_days(nowdate(), -85), add_days(nowdate(), -84)
			),
			0,
		)

	def test_leave_approver_perms(self):
		employee = get_employee()
		user = "test_approver_perm_emp@example.com"
		make_employee(user, "_Test Company")

		# set approver for employee
		employee.reload()
		employee.leave_approver = user
		employee.save()
		self.assertTrue("Leave Approver" in frappe.get_roles(user))

		application = self.get_application(self.leave_application)
		application.from_date = "2018-01-01"
		application.to_date = "2018-01-03"
		application.leave_approver = user
		application.insert()
		self.assertTrue(application.name in frappe.share.get_shared("Leave Application", user))

		# check shared doc revoked
		application.reload()
		application.leave_approver = "test@example.com"
		application.save()
		self.assertTrue(application.name not in frappe.share.get_shared("Leave Application", user))

		application.reload()
		application.leave_approver = user
		application.save()

		frappe.set_user(user)
		application.reload()
		application.status = "Approved"
		application.submit()

		# unset leave approver
		frappe.set_user("Administrator")
		employee.reload()
		employee.leave_approver = ""
		employee.save()

	def test_leave_approver_mandatory(self):
		frappe.db.set_single_value("HR Settings", "leave_approver_mandatory_in_leave_application", 1)

		employee = get_employee()
		application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type="_Test Leave Type",
			from_date="2014-06-01",
			to_date="2014-06-02",
			posting_date="2014-05-30",
			description="_Test Reason",
			company="_Test Company",
		)
		self.assertRaises(frappe.ValidationError, application.insert)

		application.leave_approver = "test@example.com"
		application.insert()
		self.assertEqual(application.leave_approver_name, frappe.utils.get_fullname("test@example.com"))

	def test_self_leave_approval_allowed(self):
		frappe.db.set_single_value("HR Settings", "prevent_self_leave_approval", 0)

		employee = frappe.get_doc(
			"Employee",
			make_employee(
				"test_self_leave_approval@example.com", "_Test Company", leave_approver="test@example.com"
			),
		)

		from frappe.utils.user import add_role

		add_role(employee.user_id, "Leave Approver")

		make_allocation_record(employee.name)
		application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type="_Test Leave Type",
			from_date="2014-06-01",
			to_date="2014-06-02",
			posting_date="2014-05-30",
			description="_Test Reason",
			company="_Test Company",
			leave_approver="test@example.com",
		)
		application.insert()
		application.status = "Approved"

		frappe.set_user(employee.user_id)
		application.submit()

		self.assertEqual(1, application.docstatus)

	def test_self_leave_approval_not_allowed(self):
		frappe.db.set_single_value("HR Settings", "prevent_self_leave_approval", 1)

		leave_approver = "test_leave_approver@example.com"
		make_employee(leave_approver, "_Test Company")

		employee = frappe.get_doc(
			"Employee",
			make_employee(
				"test_self_leave_approval@example.com", "_Test Company", leave_approver=leave_approver
			),
		)

		from frappe.utils.user import add_role

		add_role(employee.user_id, "Leave Approver")
		add_role(leave_approver, "Leave Approver")

		make_allocation_record(employee.name)
		application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type="_Test Leave Type",
			from_date="2014-06-03",
			to_date="2014-06-04",
			posting_date="2014-05-30",
			description="_Test Reason",
			company="_Test Company",
			leave_approver=leave_approver,
		)
		application.insert()
		application.status = "Approved"
		frappe.set_user(employee.user_id)
		self.assertRaises(frappe.ValidationError, application.save)

		frappe.set_user(leave_approver)
		application.reload()
		application.status = "Approved"
		application.save()
		application.submit()
		self.assertEqual(1, application.docstatus)

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_get_leave_details_for_dashboard(self):
		employee = get_employee()
		date = getdate()
		year_start = getdate(get_year_start(date))
		year_end = getdate(get_year_ending(date))

		# ALLOCATION = 30
		allocation = make_allocation_record(employee=employee.name, from_date=year_start, to_date=year_end)

		# USED LEAVES = 4
		first_sunday = get_first_sunday(self.holiday_list)
		leave_application = make_leave_application(
			employee.name, add_days(first_sunday, 1), add_days(first_sunday, 4), "_Test Leave Type"
		)
		leave_application.reload()

		# LEAVES PENDING APPROVAL = 1
		leave_application = make_leave_application(
			employee.name,
			add_days(first_sunday, 5),
			add_days(first_sunday, 5),
			"_Test Leave Type",
			submit=False,
		)
		leave_application.status = "Open"
		leave_application.save()

		details = get_leave_details(employee.name, allocation.from_date)
		leave_allocation = details["leave_allocation"]["_Test Leave Type"]
		self.assertEqual(leave_allocation["total_leaves"], 30)
		self.assertEqual(leave_allocation["leaves_taken"], 4)
		self.assertEqual(leave_allocation["expired_leaves"], 0)
		self.assertEqual(leave_allocation["leaves_pending_approval"], 1)
		self.assertEqual(leave_allocation["remaining_leaves"], 26)

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_half_day_date_cannot_be_holiday(self):
		employee = get_employee()
		date = getdate()
		make_allocation_record(
			employee=employee.name,
			leave_type="_Test Leave Type",
			from_date=get_year_start(date),
			to_date=get_year_ending(date),
		)

		holiday_date = add_days(get_year_start(date), 1)
		add_date_to_holiday_list(holiday_date, self.holiday_list)

		leave_application = frappe.get_doc(
			doctype="Leave Application",
			employee=employee.name,
			leave_type="_Test Leave Type",
			from_date=holiday_date,
			to_date=holiday_date,
			half_day=1,
			half_day_date=holiday_date,
			company="_Test Company",
			status="Approved",
		)

		self.assertRaises(frappe.ValidationError, leave_application.insert)

	@assign_holiday_list("Holiday List w/o Weekly Offs", "_Test Company")
	def test_leave_details_with_expired_cf_leaves(self):
		"""Tests leave details:
		Case 1: All leaves available before cf leave expiry
		Case 2: Remaining Leaves after cf leave expiry
		"""
		employee = get_employee()
		leave_type = create_leave_type(
			leave_type_name="_Test_CF_leave_expiry",
			is_carry_forward=1,
			expire_carry_forwarded_leaves_after_days=90,
		)

		leave_alloc = create_carry_forwarded_allocation(employee, leave_type)
		cf_expiry = frappe.db.get_value(
			"Leave Ledger Entry", {"transaction_name": leave_alloc.name, "is_carry_forward": 1}, "to_date"
		)

		# case 1: all leaves available before cf leave expiry
		leave_details = get_leave_details(employee.name, add_days(cf_expiry, -1))
		self.assertEqual(leave_details["leave_allocation"][leave_type.name]["remaining_leaves"], 30.0)

		# case 2: cf leaves expired
		leave_details = get_leave_details(employee.name, add_days(cf_expiry, 1))
		expected_data = {
			"total_leaves": 30.0,
			"expired_leaves": 15.0,
			"leaves_taken": 0.0,
			"leaves_pending_approval": 0.0,
			"remaining_leaves": 15.0,
		}

		self.assertEqual(leave_details["leave_allocation"][leave_type.name], expected_data)

	@assign_holiday_list("Holiday List w/o Weekly Offs", "_Test Company")
	def test_leave_details_with_application_across_cf_expiry(self):
		"""Tests leave details with leave application across cf expiry, such that:
		cf leaves are partially expired and partially consumed
		"""
		employee = get_employee()
		leave_type = create_leave_type(
			leave_type_name="_Test_CF_leave_expiry",
			is_carry_forward=1,
			expire_carry_forwarded_leaves_after_days=90,
		)

		leave_alloc = create_carry_forwarded_allocation(employee, leave_type)
		cf_expiry = frappe.db.get_value(
			"Leave Ledger Entry", {"transaction_name": leave_alloc.name, "is_carry_forward": 1}, "to_date"
		)

		# leave application across cf expiry
		make_leave_application(
			employee.name,
			cf_expiry,
			add_days(cf_expiry, 3),
			leave_type.name,
		)

		leave_details = get_leave_details(employee.name, add_days(cf_expiry, 4))
		expected_data = {
			"total_leaves": 30.0,
			"expired_leaves": 14.0,
			"leaves_taken": 4.0,
			"leaves_pending_approval": 0.0,
			"remaining_leaves": 12.0,
		}

		self.assertEqual(leave_details["leave_allocation"][leave_type.name], expected_data)

	@assign_holiday_list("Holiday List w/o Weekly Offs", "_Test Company")
	def test_leave_details_with_application_across_cf_expiry_2(self):
		"""Tests the same case as above but with leave days greater than cf leaves allocated"""
		employee = get_employee()
		leave_type = create_leave_type(
			leave_type_name="_Test_CF_leave_expiry",
			is_carry_forward=1,
			expire_carry_forwarded_leaves_after_days=90,
		)

		leave_alloc = create_carry_forwarded_allocation(employee, leave_type)
		cf_expiry = frappe.db.get_value(
			"Leave Ledger Entry", {"transaction_name": leave_alloc.name, "is_carry_forward": 1}, "to_date"
		)

		# leave application across cf expiry, 20 days leave
		make_leave_application(
			employee.name,
			add_days(cf_expiry, -16),
			add_days(cf_expiry, 3),
			leave_type.name,
		)

		# 15 cf leaves and 5 new leaves should be consumed
		# after adjustment of the actual days breakup (17 and 3) because only 15 cf leaves have been allocated
		new_leaves_taken, cf_leaves_taken = get_new_and_cf_leaves_taken(leave_alloc, cf_expiry)
		self.assertEqual(new_leaves_taken, -5.0)
		self.assertEqual(cf_leaves_taken, -15.0)

		leave_details = get_leave_details(employee.name, add_days(cf_expiry, 4))
		expected_data = {
			"total_leaves": 30.0,
			"expired_leaves": 0,
			"leaves_taken": 20.0,
			"leaves_pending_approval": 0.0,
			"remaining_leaves": 10.0,
		}

		self.assertEqual(leave_details["leave_allocation"][leave_type.name], expected_data)

	@assign_holiday_list("Holiday List w/o Weekly Offs", "_Test Company")
	def test_leave_details_with_application_after_cf_expiry(self):
		"""Tests leave details with leave application after cf expiry, such that:
		cf leaves are completely expired and only newly allocated leaves are consumed
		"""
		employee = get_employee()
		leave_type = create_leave_type(
			leave_type_name="_Test_CF_leave_expiry",
			is_carry_forward=1,
			expire_carry_forwarded_leaves_after_days=90,
		)

		leave_alloc = create_carry_forwarded_allocation(employee, leave_type)
		cf_expiry = frappe.db.get_value(
			"Leave Ledger Entry", {"transaction_name": leave_alloc.name, "is_carry_forward": 1}, "to_date"
		)

		# leave application after cf expiry
		make_leave_application(
			employee.name,
			add_days(cf_expiry, 1),
			add_days(cf_expiry, 4),
			leave_type.name,
		)

		leave_details = get_leave_details(employee.name, add_days(cf_expiry, 4))
		expected_data = {
			"total_leaves": 30.0,
			"expired_leaves": 15.0,
			"leaves_taken": 4.0,
			"leaves_pending_approval": 0.0,
			"remaining_leaves": 11.0,
		}

		self.assertEqual(leave_details["leave_allocation"][leave_type.name], expected_data)

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_get_leave_allocation_records(self):
		"""Tests if total leaves allocated before and after carry forwarded leave expiry is same"""
		employee = get_employee()
		leave_type = create_leave_type(
			leave_type_name="_Test_CF_leave_expiry",
			is_carry_forward=1,
			expire_carry_forwarded_leaves_after_days=90,
		)

		leave_alloc = create_carry_forwarded_allocation(employee, leave_type)
		cf_expiry = frappe.db.get_value(
			"Leave Ledger Entry", {"transaction_name": leave_alloc.name, "is_carry_forward": 1}, "to_date"
		)

		# test total leaves allocated before cf leave expiry
		details = get_leave_allocation_records(employee.name, add_days(cf_expiry, -1), leave_type.name)
		expected_data = {
			"from_date": getdate(leave_alloc.from_date),
			"to_date": getdate(leave_alloc.to_date),
			"total_leaves_allocated": 30.0,
			"unused_leaves": 15.0,
			"new_leaves_allocated": 15.0,
			"leave_type": leave_type.name,
			"employee": employee.name,
		}
		self.assertEqual(details.get(leave_type.name), expected_data)

		# test leaves allocated after carry forwarded leaves expiry, should be same thoroughout allocation period
		# cf leaves should show up under expired or taken leaves later
		details = get_leave_allocation_records(employee.name, add_days(cf_expiry, 1), leave_type.name)
		self.assertEqual(details.get(leave_type.name), expected_data)

	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_filtered_old_cf_entries_in_get_leave_allocation_records(self):
		"""Tests whether old cf entries are ignored while fetching current allocation records"""
		employee = get_employee()
		leave_type = create_leave_type(
			leave_type_name="_Test_CF_leave_expiry",
			is_carry_forward=1,
			expire_carry_forwarded_leaves_after_days=90,
		)

		# old allocation with cf leaves
		create_carry_forwarded_allocation(employee, leave_type, date="2019-01-01")
		# new allocation with cf leaves
		leave_alloc = create_carry_forwarded_allocation(employee, leave_type)
		cf_expiry = frappe.db.get_value(
			"Leave Ledger Entry", {"transaction_name": leave_alloc.name, "is_carry_forward": 1}, "to_date"
		)

		# test total leaves allocated before cf leave expiry
		details = get_leave_allocation_records(employee.name, add_days(cf_expiry, -1), leave_type.name)
		# filters out old CF leaves (15 i.e total 45)
		self.assertEqual(details[leave_type.name]["total_leaves_allocated"], 30.0)

	def test_modifying_attendance_when_half_day_exists_from_checkins(self):
		employee = get_employee()
		leave_type = create_leave_type(
			leave_type_name="_Test_CF_leave_expiry",
			is_carry_forward=1,
			expire_carry_forwarded_leaves_after_days=90,
		)

		create_carry_forwarded_allocation(employee, leave_type)
		half_day_date = self.get_non_holiday_date(employee.name, nowdate())
		# when existing attendance is half day
		attendance_name = mark_attendance(
			employee=employee.name, attendance_date=half_day_date, status="Half Day", half_day_status="Absent"
		)
		leave_application = make_leave_application(
			employee.name,
			half_day_date,
			half_day_date,
			leave_type.name,
			submit=True,
			half_day=1,
			half_day_date=half_day_date,
		)
		attendance = frappe.get_value(
			"Attendance",
			attendance_name,
			["status", "half_day_status", "leave_type", "leave_application"],
			as_dict=True,
		)
		self.assertEqual(attendance.status, "Half Day")
		self.assertEqual(attendance.half_day_status, "Present")
		self.assertEqual(attendance.leave_type, leave_type.name)
		self.assertEqual(attendance.leave_application, leave_application.name)

	def test_modifying_attendance_from_absent_to_half_day(self):
		employee = get_employee()
		leave_type = create_leave_type(
			leave_type_name="_Test_CF_leave_expiry",
			is_carry_forward=1,
			expire_carry_forwarded_leaves_after_days=90,
		)

		create_carry_forwarded_allocation(employee, leave_type)
		half_day_date = self.get_non_holiday_date(employee.name, nowdate())
		# when existing attendance is absent
		attendance_name = mark_attendance(
			employee=employee.name, attendance_date=half_day_date, status="Absent"
		)
		leave_application = make_leave_application(
			employee.name,
			add_days(half_day_date, -3),
			add_days(half_day_date, 3),
			leave_type.name,
			submit=True,
			half_day=1,
			half_day_date=half_day_date,
		)
		attendance = frappe.get_value(
			"Attendance",
			attendance_name,
			["status", "half_day_status", "leave_type", "leave_application", "modify_half_day_status"],
			as_dict=True,
		)
		self.assertEqual(attendance.status, "Half Day")
		self.assertEqual(attendance.half_day_status, "Present")
		self.assertEqual(attendance.leave_type, leave_type.name)
		self.assertEqual(attendance.leave_application, leave_application.name)
		self.assertEqual(attendance.modify_half_day_status, 1)

	def test_half_day_status_for_two_half_leaves(self):
		employee = get_employee()
		leave_type = create_leave_type(
			leave_type_name="_Test_CF_leave_expiry",
			is_carry_forward=1,
			expire_carry_forwarded_leaves_after_days=90,
		)
		create_carry_forwarded_allocation(employee, leave_type)
		# attendance from one half leave
		half_day_date = self.get_non_holiday_date(employee.name, nowdate())
		first_leave_application = make_leave_application(
			employee.name,
			half_day_date,
			half_day_date,
			leave_type.name,
			submit=True,
			half_day=1,
			half_day_date=half_day_date,
		)
		half_day_status_after_first_application = frappe.get_value(
			"Attendance",
			filters={"attendance_date": half_day_date, "leave_application": first_leave_application.name},
			fieldname="half_day_status",
		)
		# default is present
		self.assertEqual(half_day_status_after_first_application, "Present")
		second_leave_application = make_leave_application(
			employee.name,
			half_day_date,
			half_day_date,
			leave_type.name,
			submit=True,
			half_day=1,
			half_day_date=half_day_date,
		)
		attendance = frappe.get_value(
			"Attendance",
			filters={"attendance_date": half_day_date, "leave_application": second_leave_application.name},
			fieldname=["status", "half_day_status"],
			as_dict=True,
		)
		self.assertEqual(attendance.status, "On Leave")
		self.assertIsNone(attendance.half_day_status)

	def test_leave_balance_when_allocation_is_expired_manually(self):
		leave_type = create_leave_type(leave_type_name="Compensatory Off")
		employee = get_employee()

		leave_allocation = create_leave_allocation(
			leave_type=leave_type.name, employee=employee.name, employee_name=employee.employee_name
		)
		leave_allocation.submit()

		expire_allocation(leave_allocation, expiry_date=getdate())

		leave_balance = get_leave_balance_on(
			employee=employee.name,
			leave_type=leave_type.name,
			date=getdate(),
			consider_all_leaves_in_the_allocation_period=True,
		)

		self.assertEqual(leave_balance, 0)

	def test_backdated_application_after_expiry(self):
		employee = get_employee().name
		previous_month_start = get_first_day(add_months(getdate(), -1))
		previous_month_end = get_last_day(previous_month_start)
		leave_type = create_leave_type(leave_type_name="_Test_backdated_application").name
		allocation = make_allocation_record(
			employee, leave_type, previous_month_start, previous_month_end, leaves=10
		)
		expire_allocation(allocation, expiry_date=previous_month_end)
		doc = frappe.new_doc(
			"Leave Application",
			employee=employee,
			leave_type=leave_type,
			from_date=previous_month_start,
			to_date=previous_month_start,
			posting_date=previous_month_end,
			status="Approved",
		)
		doc.save()
		doc.submit()
		self.assertEqual(get_leave_balance_on(employee, leave_type, previous_month_end), 9)
		leave_ledger_entry = frappe.get_all(
			"Leave Ledger Entry",
			fields="*",
			filters={"transaction_name": doc.name},
			order_by="leaves",
		)
		self.assertEqual(len(leave_ledger_entry), 2)
		self.assertEqual(leave_ledger_entry[0].leaves, doc.total_leave_days * -1)
		self.assertEqual(leave_ledger_entry[1].leaves, doc.total_leave_days * 1)

	def test_leave_days_across_two_holiday_lists(self):
		make_holiday_list(
			"_Test Application",
			from_date=add_days(getdate(), -10),
			to_date=add_days(getdate(), -1),
			add_weekly_offs=False,
		)
		add_date_to_holiday_list(add_days(getdate(), -1), "_Test Application")
		make_holiday_list(
			"_Test Application 2", from_date=getdate(), to_date=add_days(getdate(), 10), add_weekly_offs=False
		)
		add_date_to_holiday_list(getdate(), "_Test Application 2")
		employee = make_employee("test_leave_days@example.com", company="_Test Company")
		create_holiday_list_assignment("Employee", employee, "_Test Application")
		create_holiday_list_assignment("Employee", employee, "_Test Application 2")
		leave_type = frappe.get_doc(
			{
				"leave_type_name": "_Test Application",
				"doctype": "Leave Type",
				"include_holiday": False,
			}
		).insert()
		make_allocation_record(
			employee,
			leave_type=leave_type.name,
			from_date=add_days(getdate(), -10),
			to_date=add_days(getdate(), 10),
			leaves=10,
		)
		application = make_leave_application(
			employee, add_days(getdate(), -2), add_days(getdate(), 2), leave_type.name, submit=False
		)
		self.assertEqual(application.total_leave_days, 3)

	def test_status_on_discard(self):
		# make_allocation_record()
		application = self.get_application(self.leave_application)
		application.save()
		application.discard()
		application.reload()
		self.assertEqual(application.status, "Cancelled")

	def test_leave_access_control_flow(self):
		leave_approver = "test_approver_access@example.com"
		make_employee(leave_approver, "_Test Company")

		employee_user = "test_leave_access@example.com"
		employee = make_employee(employee_user, "_Test Company", leave_approver=leave_approver)
		make_allocation_record(employee, from_date="2026-04-1", to_date="2027-03-31")

		random_user = "unauth_user@example.com"
		make_employee(random_user, "_Test Company")

		frappe.set_user(employee_user)
		leave_application = make_leave_application(
			employee,
			from_date="2026-04-11",
			to_date="2026-04-11",
			leave_type="_Test Leave Type",
			status="Draft",
			leave_approver=leave_approver,
			submit=False,
		)

		# Unauthorized user should not access leave data
		frappe.set_user(random_user)
		doc = frappe.get_doc("Leave Application", leave_application.name)
		self.assertRaises(frappe.PermissionError, doc.check_permission, "read")
		self.assertRaises(
			frappe.PermissionError,
			get_leave_details,
			employee,
			leave_application.from_date,
		)

		frappe.set_user(leave_approver)
		leave_application.status = "Approved"
		leave_application.submit()
		self.assertEqual(leave_application.docstatus, 1)

	def test_leave_approver_with_restricted_employee_access(self):
		permitted_employee = make_employee(
			"test_employee_with_permission@example.com",
			"_Test Company",
		)
		leave_approver = "approver_restricted@example.com"
		make_employee(leave_approver, "_Test Company")
		add_user_permission("Employee", permitted_employee, leave_approver)

		target_employee_user = "employee_without_user_perm_for_leave_approver@example.com"
		target_employee = make_employee(target_employee_user, "_Test Company", leave_approver=leave_approver)
		make_allocation_record(target_employee, from_date="2026-04-01", to_date="2027-03-31")

		frappe.set_user(target_employee_user)
		leave_application = make_leave_application(
			target_employee,
			from_date="2026-04-20",
			to_date="2026-04-20",
			leave_type="_Test Leave Type",
			status="Draft",
			leave_approver=leave_approver,
			submit=False,
		)

		# Approver not having access to target employee master but can approve leave
		frappe.set_user(leave_approver)
		doc_employee = frappe.get_doc("Employee", target_employee)
		self.assertRaises(
			frappe.PermissionError,
			doc_employee.check_permission,
			"read",
		)

		leave_application.status = "Approved"
		leave_application.submit()
		self.assertEqual(leave_application.docstatus, 1)

	def test_leave_access_for_workflow_reviewer_without_employee_permission(self):
		reviewer_user = "reviewer_without_employee_access@example.com"
		reviewer_employee = make_employee(reviewer_user, "_Test Company")
		add_user_permission("Employee", reviewer_employee, reviewer_user, hide_descendants=1)

		target_employee_user = "employee_reviewed_by_workflow@example.com"
		target_employee = make_employee(target_employee_user, "_Test Company")
		make_allocation_record(target_employee, from_date="2026-04-01", to_date="2027-03-31")

		frappe.set_user(target_employee_user)
		leave_application = make_leave_application(
			target_employee,
			from_date="2026-04-20",
			to_date="2026-04-20",
			leave_type="_Test Leave Type",
			status="Draft",
			submit=False,
		)
		# simulates access granted via workflow review, without a leave_approver
		frappe.share.add_docshare("Leave Application", leave_application.name, reviewer_user, read=1)

		frappe.set_user(reviewer_user)
		self.assertRaises(
			frappe.PermissionError,
			frappe.get_doc("Employee", target_employee).check_permission,
			"read",
		)
		self.assertRaises(
			frappe.PermissionError,
			get_leave_details,
			target_employee,
			leave_application.from_date,
		)

		leave_details = get_leave_details(
			target_employee,
			leave_application.from_date,
			leave_application=leave_application.name,
		)
		self.assertTrue(leave_details["leave_allocation"])

		# a leave application shared with the reviewer must not unlock a different employee's data
		make_allocation_record(reviewer_employee, from_date="2026-04-01", to_date="2027-03-31")
		own_leave_application = make_leave_application(
			reviewer_employee,
			from_date="2026-04-21",
			to_date="2026-04-21",
			leave_type="_Test Leave Type",
			status="Draft",
			submit=False,
		)
		self.assertRaises(
			frappe.PermissionError,
			get_leave_details,
			target_employee,
			leave_application.from_date,
			leave_application=own_leave_application.name,
		)

	def _make_employee_with_holiday_list(self, user, holidays=None, from_date=None, to_date=None):
		from_date = from_date or add_days(getdate(), -60)
		to_date = to_date or add_days(getdate(), 60)
		holiday_list = make_holiday_list(user, from_date=from_date, to_date=to_date, add_weekly_offs=False)
		for holiday in holidays or []:
			add_date_to_holiday_list(holiday, holiday_list)
		employee = make_employee(user, company="_Test Company")
		create_holiday_list_assignment("Employee", employee, holiday_list)
		return employee

	def test_calendar_does_not_show_leaves_outside_user_permissions(self):
		from hrms.hr.doctype.leave_application.leave_application import get_events

		user = "test_calendar_viewer@example.com"
		viewer = self._make_employee_with_holiday_list(user)
		other = self._make_employee_with_holiday_list("test_calendar_other@example.com")
		leave_type = create_leave_type(leave_type_name="_Test Calendar Leave").name
		make_allocation_record(
			other, leave_type, add_days(getdate(), -60), add_days(getdate(), 60), leaves=10
		)
		application = make_leave_application(other, getdate(), getdate(), leave_type)

		add_user_permission("Employee", viewer, user)
		frappe.set_user(user)
		with self.change_settings("HR Settings", {"show_leaves_of_all_department_members_in_calendar": 1}):
			start, end = str(add_days(getdate(), -1)), str(add_days(getdate(), 1))
			events = get_events(start, end, "[]")
			self.assertNotIn(application.name, [event.get("name") for event in events])
			get_events(start, end)
		frappe.set_user("Administrator")

	def test_half_day_holiday_check_uses_holiday_list_on_half_day_date(self):
		from hrms.hr.doctype.leave_application.leave_application import get_number_of_leave_days

		start = getdate()
		holiday = add_days(start, 11)
		employee = make_employee("test_half_day_hl_switch@example.com", company="_Test Company")
		make_holiday_list(
			"_Test Half Day HL 1",
			from_date=add_days(start, -10),
			to_date=add_days(start, 9),
			add_weekly_offs=False,
		)
		make_holiday_list(
			"_Test Half Day HL 2",
			from_date=add_days(start, 10),
			to_date=add_days(start, 30),
			add_weekly_offs=False,
		)
		add_date_to_holiday_list(holiday, "_Test Half Day HL 2")
		create_holiday_list_assignment("Employee", employee, "_Test Half Day HL 1")
		create_holiday_list_assignment("Employee", employee, "_Test Half Day HL 2")
		leave_type = frappe.get_doc(
			{"doctype": "Leave Type", "leave_type_name": "_Test Half Day HL Switch", "include_holiday": False}
		).insert()
		make_allocation_record(
			employee, leave_type.name, add_days(start, -10), add_days(start, 30), leaves=10
		)

		self.assertEqual(
			get_number_of_leave_days(employee, leave_type.name, add_days(start, 10), holiday, 1, holiday), 1
		)
		with self.assertRaisesRegex(frappe.ValidationError, "Half Day Date cannot be a holiday"):
			make_leave_application(
				employee,
				add_days(start, 10),
				holiday,
				leave_type.name,
				half_day=1,
				half_day_date=holiday,
				submit=False,
			)

	def test_half_day_without_half_day_date(self):
		employee = self._make_employee_with_holiday_list("test_half_day_no_date@example.com")
		leave_type = create_leave_type(leave_type_name="_Test Half Day No Date").name
		make_allocation_record(
			employee, leave_type, add_days(getdate(), -60), add_days(getdate(), 60), leaves=10
		)
		application = make_leave_application(
			employee, getdate(), getdate(), leave_type, half_day=1, submit=False
		)
		self.assertEqual(application.total_leave_days, 0.5)
		self.assertEqual(getdate(application.half_day_date), getdate())

	def test_cancel_keeps_attendance_of_other_half_day_leave(self):
		employee = self._make_employee_with_holiday_list("test_two_half_days_cancel@example.com")
		leave_type = create_leave_type(leave_type_name="_Test Two Half Days").name
		make_allocation_record(
			employee, leave_type, add_days(getdate(), -60), add_days(getdate(), 60), leaves=10
		)
		date = getdate()
		first = make_leave_application(employee, date, date, leave_type, half_day=1, half_day_date=date)
		second = make_leave_application(employee, date, date, leave_type, half_day=1, half_day_date=date)

		filters = {"employee": employee, "attendance_date": date, "docstatus": ("!=", 2)}
		attendance = frappe.db.get_value("Attendance", filters, ["status", "leave_application"], as_dict=True)
		self.assertEqual(attendance.status, "On Leave")
		self.assertEqual(attendance.leave_application, second.name)

		second.reload()
		second.cancel()
		attendance = frappe.db.get_value("Attendance", filters, ["status", "leave_application"], as_dict=True)
		self.assertEqual(attendance.status, "Half Day")
		self.assertEqual(attendance.leave_application, first.name)

		first.reload()
		first.cancel()
		self.assertFalse(frappe.db.exists("Attendance", filters))

	def test_cancel_first_of_two_half_day_leaves(self):
		employee = self._make_employee_with_holiday_list("test_two_half_days_cancel_first@example.com")
		leave_type = create_leave_type(leave_type_name="_Test Two Half Days First").name
		make_allocation_record(
			employee, leave_type, add_days(getdate(), -60), add_days(getdate(), 60), leaves=10
		)
		date = getdate()
		first = make_leave_application(employee, date, date, leave_type, half_day=1, half_day_date=date)
		second = make_leave_application(employee, date, date, leave_type, half_day=1, half_day_date=date)

		first.reload()
		first.cancel()
		filters = {"employee": employee, "attendance_date": date, "docstatus": ("!=", 2)}
		attendance = frappe.db.get_value(
			"Attendance", filters, ["status", "half_day_status", "leave_application"], as_dict=True
		)
		self.assertEqual(attendance.status, "Half Day")
		self.assertEqual(attendance.half_day_status, "Present")
		self.assertEqual(attendance.leave_application, second.name)

	def test_two_half_day_leaves_of_different_types_stay_half_day(self):
		employee = self._make_employee_with_holiday_list("test_two_half_days_mixed@example.com")
		leave_types = [
			create_leave_type(leave_type_name="_Test Half Day Mixed A").name,
			create_leave_type(leave_type_name="_Test Half Day Mixed B").name,
		]
		for leave_type in leave_types:
			make_allocation_record(
				employee, leave_type, add_days(getdate(), -60), add_days(getdate(), 60), leaves=10
			)
		date = getdate()
		for leave_type in leave_types:
			make_leave_application(employee, date, date, leave_type, half_day=1, half_day_date=date)

		filters = {"employee": employee, "attendance_date": date, "docstatus": ("!=", 2)}
		self.assertEqual(frappe.db.get_value("Attendance", filters, "status"), "Half Day")

	def test_backdated_application_after_expiry_with_default_posting_date(self):
		employee = get_employee().name
		previous_month_start = get_first_day(add_months(getdate(), -1))
		previous_month_end = get_last_day(previous_month_start)
		leave_type = create_leave_type(leave_type_name="_Test_backdated_application_today").name
		allocation = make_allocation_record(
			employee, leave_type, previous_month_start, previous_month_end, leaves=10
		)
		expire_allocation(allocation)
		doc = make_leave_application(employee, previous_month_start, previous_month_start, leave_type)

		self.assertEqual(getdate(doc.posting_date), getdate())
		self.assertEqual(get_leave_balance_on(employee, leave_type, previous_month_end), 9)
		ledger_leaves = frappe.get_all(
			"Leave Ledger Entry", filters={"transaction_name": doc.name}, pluck="leaves", order_by="leaves"
		)
		self.assertEqual(ledger_leaves, [doc.total_leave_days * -1, doc.total_leave_days])

	def test_backdated_restriction_does_not_block_approval(self):
		approver = "test_backdated_approver@example.com"
		make_employee(approver, company="_Test Company")
		employee = self._make_employee_with_holiday_list("test_backdated_applicant@example.com")
		frappe.db.set_value("Employee", employee, "leave_approver", approver)
		frappe.get_doc("User", approver).add_roles("Leave Approver")
		leave_type = create_leave_type(leave_type_name="_Test Backdated Approval").name
		make_allocation_record(
			employee, leave_type, add_days(getdate(), -60), add_days(getdate(), 60), leaves=10
		)
		yesterday = add_days(getdate(), -1)
		application = make_leave_application(
			employee, yesterday, yesterday, leave_type, status="Open", leave_approver=approver, submit=False
		)

		with self.change_settings(
			"HR Settings",
			{
				"restrict_backdated_leave_application": 1,
				"role_allowed_to_create_backdated_leave_application": "HR Manager",
			},
		):
			frappe.set_user(approver)
			application.reload()
			application.status = "Approved"
			application.submit()
			frappe.set_user("Administrator")

		self.assertEqual(application.docstatus, 1)

	def test_calendar_shows_other_employees_leaves_only_to_permitted_users(self):
		frappe.db.set_single_value("HR Settings", "show_leaves_of_all_department_members_in_calendar", 1)
		department = create_department("Leave Calendar Test")
		employee = make_employee(
			"leave_calendar_owner@example.com",
			"_Test Company",
			department=department,
			create_user_permission=0,
		)
		make_employee(
			"leave_calendar_colleague@example.com",
			"_Test Company",
			department=department,
			create_user_permission=0,
		)
		outsider = make_user("leave_calendar_outsider@example.com", "Accounts User")
		make_allocation_record(employee, from_date="2026-04-01", to_date="2027-03-31")
		leave_application = make_leave_application(
			employee,
			from_date="2026-04-20",
			to_date="2026-04-20",
			leave_type="_Test Leave Type",
			status="Open",
			submit=False,
		)

		with self.set_user("leave_calendar_colleague@example.com"):
			events = get_events("2026-04-01", "2026-04-30", "[]")
			self.assertIn(leave_application.name, [event["name"] for event in events])

		with self.set_user(outsider):
			self.assertRaises(frappe.PermissionError, get_events, "2026-04-01", "2026-04-30", "[]")

	def test_calendar_applies_list_view_filters(self):
		employee = make_employee("leave_calendar_filtered@example.com", "_Test Company")
		other_employee = make_employee("leave_calendar_unfiltered@example.com", "_Test Company")

		leave_applications = {}
		for leave_applicant in (employee, other_employee):
			make_allocation_record(leave_applicant, from_date="2026-04-01", to_date="2027-03-31")
			leave_applications[leave_applicant] = make_leave_application(
				leave_applicant,
				from_date="2026-04-20",
				to_date="2026-04-20",
				leave_type="_Test Leave Type",
				status="Open",
				submit=False,
			).name

		filters = frappe.as_json([["Leave Application", "employee", "=", employee]])
		events = get_events("2026-04-01", "2026-04-30", filters)
		event_names = [event["name"] for event in events]

		self.assertIn(leave_applications[employee], event_names)
		self.assertNotIn(leave_applications[other_employee], event_names)

	@assign_holiday_list("Holiday List w/o Weekly Offs", "_Test Company")
	def test_partially_paid_leave_after_payroll(self):
		month_start = get_first_day(getdate())
		employee = make_employee(
			"test_ppl_after_payroll@example.com", "_Test Company", date_of_joining=get_year_start(month_start)
		)
		leave_type = create_leave_type(
			leave_type_name="Test Partially Paid Leave", is_ppl=1, fraction_of_daily_salary_per_leave=0.5
		).name
		make_allocation_record(
			employee, leave_type, get_year_start(month_start), get_year_ending(month_start)
		)
		leave_application = make_leave_application(
			employee, add_days(month_start, 9), add_days(month_start, 11), leave_type
		)
		salary_slip = make_employee_salary_slip(employee, "Monthly", posting_date=month_start)
		frappe.get_doc("Salary Slip", salary_slip.name).submit()

		self.assertRaisesRegex(
			frappe.ValidationError, "Cancel the Salary Slip first", leave_application.cancel
		)
		self.assertRaisesRegex(
			frappe.ValidationError,
			"Salary already processed",
			make_leave_application,
			employee,
			add_days(month_start, 14),
			add_days(month_start, 14),
			leave_type,
		)


class TestLeaveNotificationLink(HRMSTestSuite):
	def test_notification_link_uses_the_site_url(self):
		from frappe.utils import get_absolute_url, get_url, set_request

		from hrms.patches.v16_0.update_link_in_leave_email_templates import OLD_LINK, execute

		template = frappe.get_doc("Email Template", "Leave Application Notification")
		template.response = f'<a href="{{{{ {OLD_LINK} }}}}">View Leave</a>'
		template.save()
		execute()

		set_request(path="/", base_url="http://127.0.0.1")
		self.addCleanup(delattr, frappe.local, "request")
		leave = frappe.new_doc("Leave Application", name="HR-LAP-TEST")
		notification = frappe.get_doc("Notification", "Leave Application Pending Approval")
		message = notification.get_email_template_content(leave)["message"]

		link = get_url(get_absolute_url(leave.doctype, leave.name), allow_header_override=False)
		self.assertIn(f'href="{link}"', message)


def create_carry_forwarded_allocation(employee, leave_type, date=None):
	date = date or nowdate()

	# initial leave allocation
	leave_allocation = create_leave_allocation(
		leave_type="_Test_CF_leave_expiry",
		employee=employee.name,
		employee_name=employee.employee_name,
		from_date=add_months(date, -24),
		to_date=add_months(date, -12),
		carry_forward=0,
	)
	leave_allocation.submit()

	# carry forward leave allocation
	leave_allocation = create_leave_allocation(
		leave_type="_Test_CF_leave_expiry",
		employee=employee.name,
		employee_name=employee.employee_name,
		from_date=add_days(date, -84),
		to_date=add_days(date, 100),
		carry_forward=1,
	)
	leave_allocation.submit()

	return leave_allocation


def make_allocation_record(
	employee=None, leave_type=None, from_date=None, to_date=None, carry_forward=False, leaves=None
):
	allocation = frappe.get_doc(
		{
			"doctype": "Leave Allocation",
			"employee": employee or "_T-Employee-00001",
			"leave_type": leave_type or "_Test Leave Type",
			"from_date": from_date or "2013-01-01",
			"to_date": to_date or "2019-12-31",
			"new_leaves_allocated": leaves or 30,
			"carry_forward": carry_forward,
		}
	)

	allocation.insert(ignore_permissions=True)
	allocation.submit()

	return allocation


def get_employee():
	return frappe.get_doc("Employee", "_T-Employee-00001")


def get_leave_period(current=False):
	leave_period_name = frappe.db.get_value("Leave Period", {"company": "_Test Company"})
	if not current and leave_period_name:
		return frappe.get_doc("Leave Period", leave_period_name)
	else:
		return frappe.get_doc(
			dict(
				name="Test Leave Period",
				doctype="Leave Period",
				from_date=add_months(nowdate(), -6),
				to_date=add_months(nowdate(), 6),
				company="_Test Company",
				is_active=1,
			)
		).insert()


def allocate_leaves(employee, leave_period, leave_type, new_leaves_allocated, eligible_leaves=0):
	allocate_leave = frappe.get_doc(
		{
			"doctype": "Leave Allocation",
			"__islocal": 1,
			"employee": employee.name,
			"employee_name": employee.employee_name,
			"leave_type": leave_type,
			"from_date": leave_period.from_date,
			"to_date": leave_period.to_date,
			"new_leaves_allocated": new_leaves_allocated,
			"docstatus": 1,
		}
	).insert()

	allocate_leave.submit()
