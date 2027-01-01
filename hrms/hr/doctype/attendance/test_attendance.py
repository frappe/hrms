# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors and Contributors
# See license.txt

from datetime import datetime

import frappe
from frappe.tests.classes.context_managers import freeze_time
from frappe.utils import (
	add_days,
	add_months,
	get_first_day,
	get_last_day,
	get_time,
	get_year_ending,
	get_year_start,
	getdate,
	nowdate,
)

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.attendance.attendance import (
	DuplicateAttendanceError,
	OverlappingShiftAttendanceError,
	get_employee_shift,
	get_events,
	get_unmarked_days,
	mark_attendance,
	mark_bulk_attendance,
)
from hrms.hr.doctype.holiday_list_assignment.test_holiday_list_assignment import (
	assign_holiday_list,
	create_holiday_list_assignment,
)
from hrms.tests.test_utils import get_first_sunday
from hrms.tests.utils import HRMSTestSuite, make_company_restricted_user, make_user


class TestAttendance(HRMSTestSuite):
	def setUp(self):
		self.holiday_list = "Salary Slip Test Holiday List"

	def test_duplicate_attendance(self):
		employee = make_employee("test_duplicate_attendance@example.com", company="_Test Company")
		date = nowdate()

		mark_attendance(employee, date, "Present")
		attendance = frappe.get_doc(
			{
				"doctype": "Attendance",
				"employee": employee,
				"attendance_date": date,
				"status": "Absent",
				"company": "_Test Company",
			}
		)

		self.assertRaises(DuplicateAttendanceError, attendance.insert)

	def test_duplicate_attendance_with_shift(self):
		from hrms.hr.doctype.shift_type.test_shift_type import setup_shift_type

		employee = make_employee("test_duplicate_attendance@example.com", company="_Test Company")
		date = nowdate()

		shift_1 = setup_shift_type(shift_type="Shift 1", start_time="08:00:00", end_time="10:00:00")
		mark_attendance(employee, date, "Present", shift=shift_1.name)

		# attendance record with shift
		attendance = frappe.get_doc(
			{
				"doctype": "Attendance",
				"employee": employee,
				"attendance_date": date,
				"status": "Absent",
				"company": "_Test Company",
				"shift": shift_1.name,
			}
		)

		self.assertRaises(DuplicateAttendanceError, attendance.insert)

		# attendance record without any shift
		attendance = frappe.get_doc(
			{
				"doctype": "Attendance",
				"employee": employee,
				"attendance_date": date,
				"status": "Absent",
				"company": "_Test Company",
			}
		)

		self.assertRaises(DuplicateAttendanceError, attendance.insert)

	def test_overlapping_shift_attendance_validation(self):
		from hrms.hr.doctype.shift_type.test_shift_type import setup_shift_type

		employee = make_employee("test_overlap_attendance@example.com", company="_Test Company")
		date = nowdate()

		shift_1 = setup_shift_type(shift_type="Shift 1", start_time="08:00:00", end_time="10:00:00")
		shift_2 = setup_shift_type(shift_type="Shift 2", start_time="09:30:00", end_time="11:00:00")

		mark_attendance(employee, date, "Present", shift=shift_1.name)

		# attendance record with overlapping shift
		attendance = frappe.get_doc(
			{
				"doctype": "Attendance",
				"employee": employee,
				"attendance_date": date,
				"status": "Absent",
				"company": "_Test Company",
				"shift": shift_2.name,
			}
		)

		self.assertRaises(OverlappingShiftAttendanceError, attendance.insert)

	def test_allow_attendance_with_different_shifts(self):
		# allows attendance with 2 different non-overlapping shifts
		from hrms.hr.doctype.shift_type.test_shift_type import setup_shift_type

		employee = make_employee("test_duplicate_attendance@example.com", company="_Test Company")
		date = nowdate()

		shift_1 = setup_shift_type(shift_type="Shift 1", start_time="08:00:00", end_time="10:00:00")
		shift_2 = setup_shift_type(shift_type="Shift 2", start_time="11:00:00", end_time="12:00:00")

		mark_attendance(employee, date, "Present", shift_1.name)
		frappe.get_doc(
			{
				"doctype": "Attendance",
				"employee": employee,
				"attendance_date": date,
				"status": "Absent",
				"company": "_Test Company",
				"shift": shift_2.name,
			}
		).insert()

	def test_mark_absent(self):
		employee = make_employee("test_mark_absent@example.com", company="_Test Company")
		date = nowdate()

		attendance = mark_attendance(employee, date, "Absent")
		fetch_attendance = frappe.get_value(
			"Attendance", {"employee": employee, "attendance_date": date, "status": "Absent"}
		)
		self.assertEqual(attendance, fetch_attendance)

	@freeze_time(f"{getdate().year}-06-10")
	def test_unmarked_days(self):
		first_sunday = get_first_sunday(self.holiday_list, for_date=get_last_day(add_months(getdate(), -1)))
		attendance_date = add_days(first_sunday, 1)

		employee = make_employee(
			"test_unmarked_days@example.com",
			date_of_joining=add_days(attendance_date, -1),
			company="_Test Company",
		)
		frappe.db.set_value("Employee", employee, "holiday_list", self.holiday_list)

		mark_attendance(employee, attendance_date, "Present")

		unmarked_days = get_unmarked_days(
			employee, get_first_day(attendance_date), get_last_day(attendance_date)
		)
		unmarked_days = [getdate(date) for date in unmarked_days]

		# attendance already marked for the day
		self.assertNotIn(attendance_date, unmarked_days)
		# attendance unmarked
		self.assertIn(getdate(add_days(attendance_date, 1)), unmarked_days)
		# holiday considered in unmarked days
		self.assertIn(first_sunday, unmarked_days)

	@freeze_time(f"{getdate().year}-06-10")
	@assign_holiday_list("Salary Slip Test Holiday List", "_Test Company")
	def test_unmarked_days_excluding_holidays(self):
		first_sunday = get_first_sunday(self.holiday_list, for_date=get_last_day(add_months(getdate(), -1)))
		attendance_date = add_days(first_sunday, 1)

		employee = make_employee(
			"test_unmarked_days@example.com",
			date_of_joining=add_days(attendance_date, -1),
			company="_Test Company",
		)

		mark_attendance(employee, attendance_date, "Present")

		unmarked_days = get_unmarked_days(
			employee, get_first_day(attendance_date), get_last_day(attendance_date), exclude_holidays=True
		)
		unmarked_days = [getdate(date) for date in unmarked_days]

		# attendance already marked for the day
		self.assertNotIn(attendance_date, unmarked_days)
		# attendance unmarked
		self.assertIn(getdate(add_days(attendance_date, 1)), unmarked_days)
		# holidays not considered in unmarked days
		self.assertNotIn(first_sunday, unmarked_days)

	def test_unmarked_days_excluding_holidays_across_two_holiday_list_assignments(self):
		from hrms.payroll.doctype.salary_slip.test_salary_slip import make_holiday_list

		employee = make_employee("test_unmarked_days_exclude_holidays@example.com", company="_Test Company")
		start_date = get_first_day(getdate())
		mid_date = add_days(start_date, 15)
		end_date = get_last_day(getdate())
		holiday_list_1 = make_holiday_list(
			"First Holiday List", from_date=start_date, to_date=add_days(mid_date, -1)
		)
		holiday_list_2 = make_holiday_list("Second Holiday List", from_date=mid_date, to_date=end_date)
		create_holiday_list_assignment("Employee", employee, holiday_list=holiday_list_1)
		create_holiday_list_assignment("Employee", employee, holiday_list=holiday_list_2)

		unmarked_days = get_unmarked_days(employee, start_date, end_date, exclude_holidays=True)
		unmarked_days = [getdate(date) for date in unmarked_days]
		sunday_in_holiday_list_1 = get_first_sunday(holiday_list=holiday_list_1, for_date=start_date)
		sunday_in_holiday_list_2 = get_first_sunday(holiday_list=holiday_list_2, for_date=end_date)

		self.assertNotIn(sunday_in_holiday_list_1, unmarked_days)
		self.assertNotIn(sunday_in_holiday_list_2, unmarked_days)

	@freeze_time(f"{getdate().year}-06-10")
	def test_unmarked_days_as_per_joining_and_relieving_dates(self):
		first_sunday = get_first_sunday(self.holiday_list, for_date=get_last_day(add_months(getdate(), -1)))
		date = add_days(first_sunday, 1)

		doj = add_days(date, 1)
		relieving_date = add_days(date, 5)
		employee = make_employee(
			"test_unmarked_days_as_per_doj@example.com",
			date_of_joining=doj,
			relieving_date=relieving_date,
			company="_Test Company",
		)

		frappe.db.set_value("Employee", employee, "holiday_list", self.holiday_list)

		attendance_date = add_days(date, 2)
		mark_attendance(employee, attendance_date, "Present")

		unmarked_days = get_unmarked_days(
			employee, get_first_day(attendance_date), get_last_day(attendance_date)
		)
		unmarked_days = [getdate(date) for date in unmarked_days]

		# attendance already marked for the day
		self.assertNotIn(attendance_date, unmarked_days)
		# date before doj not in unmarked days
		self.assertNotIn(add_days(doj, -1), unmarked_days)
		# date after relieving not in unmarked days
		self.assertNotIn(add_days(relieving_date, 1), unmarked_days)

	def test_duplicate_attendance_when_created_from_checkins_and_tool(self):
		from hrms.hr.doctype.employee_checkin.test_employee_checkin import make_checkin
		from hrms.hr.doctype.shift_type.test_shift_type import setup_shift_type

		shift = setup_shift_type(shift_type="Shift 1", start_time="08:00:00", end_time="17:00:00")
		employee = make_employee(
			"test_duplicate@attendance.com", company="_Test Company", default_shift=shift.name
		)
		mark_attendance(employee, getdate(), "Half Day", shift=shift.name, half_day_status="Absent")
		make_checkin(employee, datetime.combine(getdate(), get_time("14:00:00")))
		shift.process_auto_attendance()

		attendances = frappe.get_all(
			"Attendance",
			filters={
				"employee": employee,
				"attendance_date": getdate(),
			},
		)
		self.assertEqual(len(attendances), 1)

	def test_get_events_returns_attendance(self):
		employee = frappe.get_doc("Employee", {"first_name": "_Test Employee"})

		attendance_name = mark_attendance(employee.name, getdate(), status="Present")
		attendance = frappe.get_value("Attendance", attendance_name, "status")

		self.assertEqual(attendance, "Present")

		frappe.set_user(employee.user_id)
		try:
			events = get_events(start=getdate(), end=getdate())
		finally:
			frappe.set_user("Administrator")

		self.assertTrue(events)
		attendance_events = [e for e in events if e.get("doctype") == "Attendance"]
		self.assertTrue(attendance_events)
		self.assertEqual(attendance_events[0].get("status"), "Present")
		self.assertEqual(
			attendance_events[0].get("employee_name"),
			frappe.db.get_value("Employee", employee.name, "employee_name"),
		)
		self.assertEqual(attendance_events[0].get("attendance_date"), getdate())

	def test_bulk_attendance_marking_through_bg(self):
		user1 = make_user("test_bg1@example.com")
		user2 = make_user("test_bg2@example.com")
		employee1 = make_employee("test_bg_employee1@example.com", company="_Test Company")
		employee2 = make_employee("test_bg_employee2@example.com", company="_Test Company")
		frappe.flags.test_bg_job = True
		frappe.set_user(user1)
		data1 = frappe._dict(unmarked_days=[getdate()], employee=employee1, status="Present", shift="")
		data2 = frappe._dict(unmarked_days=[getdate()], employee=employee2, status="Present", shift="")
		mark_bulk_attendance(data1)
		self.assertStartsWith(
			frappe.message_log[-1].message, "Bulk attendance marking is queued with a background job."
		)
		frappe.set_user(user2)
		mark_bulk_attendance(data1)
		self.assertStartsWith(
			frappe.message_log[-1].message, "Bulk attendance marking is already in progress for employee"
		)
		mark_bulk_attendance(data2)
		self.assertStartsWith(
			frappe.message_log[-1].message, "Bulk attendance marking is queued with a background job."
		)
		frappe.flags.test_bg_job = False
		mark_bulk_attendance(data2)
		frappe.set_user("Administrator")
		attendance_records = frappe.get_all("Attendance", {"employee": employee2})
		self.assertEqual(len(attendance_records), 1)

	def test_bulk_attendance_rejects_malformed_input(self):
		employee = make_employee("test_bulk_input@example.com", company="_Test Company")

		for bad_employee in (None, "", 1, ["EMP-1"], {"name": employee}):
			data = frappe._dict(unmarked_days=[getdate()], employee=bad_employee, status="Present")
			self.assertRaises(frappe.ValidationError, mark_bulk_attendance, data)

		data = frappe._dict(unmarked_days=str(getdate()), employee=employee, status="Present")
		self.assertRaises(frappe.ValidationError, mark_bulk_attendance, data)

		self.assertFalse(frappe.db.exists("Attendance", {"employee": employee}))

	def test_bulk_attendance_outside_company_scope(self):
		user = make_company_restricted_user("test_scoped_bulk_user@example.com", "_Test Company")
		other_company_employee = make_employee(
			"test_bulk_other_company@example.com", company="_Test Company 1"
		)

		frappe.set_user(user)
		try:
			data = frappe._dict(
				unmarked_days=[getdate()], employee=other_company_employee, status="Present", shift=""
			)
			with self.assertRaises(frappe.PermissionError):
				mark_bulk_attendance(data)
		finally:
			frappe.set_user("Administrator")

		self.assertFalse(frappe.db.exists("Attendance", {"employee": other_company_employee}))

	def test_get_employee_shift_ignores_ended_assignment(self):
		from hrms.hr.doctype.shift_type.test_shift_type import make_shift_assignment, setup_shift_type

		default_shift = setup_shift_type(
			shift_type="Default Shift", start_time="08:00:00", end_time="12:00:00"
		)
		assigned_shift = setup_shift_type(shift_type="Shift 1", start_time="14:00:00", end_time="18:00:00")
		employee = make_employee(
			"test_employee_shift@example.com", company="_Test Company", default_shift=default_shift.name
		)
		date = getdate()
		make_shift_assignment(assigned_shift.name, employee, add_days(date, -10), add_days(date, -5))

		self.assertEqual(get_employee_shift(employee, add_days(date, -7)), assigned_shift.name)
		self.assertEqual(get_employee_shift(employee, date), default_shift.name)

	def test_duplicate_attendance_on_half_day_leave_date(self):
		employee = make_employee("test_duplicate_attendance@example.com", company="_Test Company")
		leave_type = frappe.get_all("Leave Type", pluck="name", limit=1)[0]
		date = nowdate()

		attendance = frappe.get_doc(
			{
				"doctype": "Attendance",
				"employee": employee,
				"attendance_date": date,
				"status": "Half Day",
				"leave_type": leave_type,
				"half_day_status": "Present",
				"modify_half_day_status": 1,
				"company": "_Test Company",
			}
		)
		attendance.flags.ignore_validate = True
		attendance.insert()
		attendance.submit()

		self.assertIsNone(mark_attendance(employee, date, "Present"))
		self.assertEqual(
			frappe.db.count("Attendance", {"employee": employee, "attendance_date": date, "docstatus": 1}), 1
		)

	def test_bulk_attendance_reports_failed_dates(self):
		employee = make_employee(
			"test_bulk_failure@example.com", company="_Test Company", date_of_joining=getdate()
		)
		frappe.local.message_log = []
		data = frappe._dict(
			unmarked_days=[add_days(getdate(), -2), add_days(getdate(), -1)],
			employee=employee,
			status="Present",
			shift="",
		)
		mark_bulk_attendance(data)

		messages = [frappe.parse_json(m).get("message") for m in frappe.local.message_log]
		self.assertFalse(frappe.db.exists("Attendance", {"employee": employee}))
		self.assertFalse(any("successfully" in m for m in messages))
		self.assertTrue(any(m.startswith("Attendance could not be marked") for m in messages))

	def tearDown(self):
		frappe.db.rollback()
