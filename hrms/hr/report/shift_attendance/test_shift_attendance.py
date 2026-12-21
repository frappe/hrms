from datetime import date, datetime, time

import frappe
from frappe.utils import format_datetime

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.attendance.attendance import mark_attendance
from hrms.hr.doctype.shift_type.test_shift_type import setup_shift_type
from hrms.hr.report.shift_attendance.shift_attendance import execute
from hrms.tests.test_utils import create_company
from hrms.tests.utils import HRMSTestSuite


class TestShiftAttendance(HRMSTestSuite):
	def setUp(self):
		create_company()
		self.create_records()

	def create_records(self):
		self.shift1 = setup_shift_type(
			shift_type="Shift 1",
			start_time="08:00:00",
			end_time="12:00:00",
			working_hours_threshold_for_half_day=2,
			working_hours_threshold_for_absent=1,
			enable_late_entry_marking=1,
			enable_early_exit_marking=1,
			process_attendance_after="2023-01-01",
			last_sync_of_checkin="2023-01-04 04:00:00",
		)
		self.shift2 = setup_shift_type(
			shift_type="Shift 2",
			start_time="22:00:00",
			end_time="02:00:00",
			working_hours_threshold_for_half_day=2,
			working_hours_threshold_for_absent=1,
			enable_late_entry_marking=1,
			enable_early_exit_marking=1,
			process_attendance_after="2023-01-01",
			last_sync_of_checkin="2023-01-04 04:00:00",
		)

		self.emp1 = make_employee(
			"employee1@example.com",
			company="_Test Company",
			default_shift="Shift 1",
		)
		self.emp2 = make_employee(
			"employee2@example.com",
			company="_Test Company",
			default_shift="Shift 2",
		)

		# Present | Early Entry | Late Exit
		make_checkin(self.emp1, datetime(2023, 1, 1, 7, 30), "IN")
		make_checkin(self.emp1, datetime(2023, 1, 1, 12, 30), "OUT")
		# Present | Late Entry | Late Exit
		make_checkin(self.emp1, datetime(2023, 1, 2, 8, 30), "IN")
		make_checkin(self.emp1, datetime(2023, 1, 2, 12, 30), "OUT")
		# Present | Early Entry | Early Exit
		make_checkin(self.emp1, datetime(2023, 1, 3, 7, 30), "IN")
		make_checkin(self.emp1, datetime(2023, 1, 3, 11, 30), "OUT")
		# Present | Late Entry | Early Exit
		make_checkin(self.emp2, datetime(2023, 1, 1, 22, 30), "IN")
		make_checkin(self.emp2, datetime(2023, 1, 2, 1, 30), "OUT")
		# Half Day | Early Entry | Early Exit
		make_checkin(self.emp2, datetime(2023, 1, 2, 21, 30), "IN")
		make_checkin(self.emp2, datetime(2023, 1, 2, 23, 15), "OUT")
		# Absent | Early Entry | Early Exit
		make_checkin(self.emp2, datetime(2023, 1, 3, 21, 30), "IN")
		make_checkin(self.emp2, datetime(2023, 1, 3, 22, 15), "OUT")

		self.shift1.process_auto_attendance()
		self.shift2.process_auto_attendance()

	def test_data(self):
		filters = frappe._dict(
			{
				"company": "_Test Company",
				"from_date": date(2023, 1, 1),
				"to_date": date(2023, 1, 3),
			}
		)
		report = execute(filters)
		data = report[1]
		for i, d in enumerate(data):
			data[i] = {k: d[k] for k in ("shift", "attendance_date", "status", "in_time", "out_time")}
		expected_data = [
			{
				"shift": "Shift 1",
				"attendance_date": date(2023, 1, 1),
				"status": "Present",
				"in_time": time(7, 30),
				"out_time": time(12, 30),
			},
			{
				"shift": "Shift 2",
				"attendance_date": date(2023, 1, 1),
				"status": "Present",
				"in_time": format_datetime(datetime(2023, 1, 1, 22, 30)),
				"out_time": format_datetime(datetime(2023, 1, 2, 1, 30)),
			},
			{
				"shift": "Shift 1",
				"attendance_date": date(2023, 1, 2),
				"status": "Present",
				"in_time": time(8, 30),
				"out_time": time(12, 30),
			},
			{
				"shift": "Shift 2",
				"attendance_date": date(2023, 1, 2),
				"status": "Half Day",
				"in_time": time(21, 30),
				"out_time": time(23, 15),
			},
			{
				"shift": "Shift 1",
				"attendance_date": date(2023, 1, 3),
				"status": "Present",
				"in_time": time(7, 30),
				"out_time": time(11, 30),
			},
			{
				"shift": "Shift 2",
				"attendance_date": date(2023, 1, 3),
				"status": "Absent",
				"in_time": time(21, 30),
				"out_time": time(22, 15),
			},
		]
		self.assertEqual(expected_data, data)

	def test_employment_type_filter(self):
		frappe.db.set_value("Employee", self.emp2, "employment_type", "Contract")

		filters = frappe._dict(
			{
				"company": "_Test Company",
				"from_date": date(2023, 1, 1),
				"to_date": date(2023, 1, 3),
				"employment_type": "Contract",
			}
		)
		data = execute(filters)[1]

		self.assertEqual(len(data), 3)
		self.assertTrue(all(row.employee == self.emp2 for row in data))

	def test_chart(self):
		filters = frappe._dict(
			{
				"company": "_Test Company",
				"from_date": date(2023, 1, 1),
				"to_date": date(2023, 1, 3),
			}
		)
		report = execute(filters)
		chart_data = report[3]["data"]
		expected_labels = ["Shift 1", "Shift 2"]
		self.assertEqual(expected_labels, chart_data["labels"])
		expected_values = [3, 3]
		self.assertEqual(expected_values, chart_data["datasets"][0]["values"])

	def test_report_summary(self):
		filters = frappe._dict(
			{
				"company": "_Test Company",
				"from_date": date(2023, 1, 1),
				"to_date": date(2023, 1, 3),
			}
		)
		report = execute(filters)
		chart_data = get_chart_data(report)

		self.assertEqual(4, chart_data.present_records)
		self.assertEqual(1, chart_data.half_day_records)
		self.assertEqual(1, chart_data.absent_records)
		self.assertEqual(2, chart_data.late_entries)
		self.assertEqual(4, chart_data.early_exits)

	def test_user_permission_on_attendance_records(self):
		manager = frappe.get_doc("Employee", {"user_id": "employee1@example.com"})
		assistant = frappe.get_doc("Employee", {"user_id": "employee2@example.com"})

		filters = frappe._dict(
			{
				"company": "_Test Company",
				"from_date": date(2023, 1, 1),
				"to_date": date(2023, 1, 3),
			}
		)

		frappe.set_user("employee1@example.com")  # only see their own records
		report = execute(filters)
		chart_data = get_chart_data(report)
		self.assertEqual(3, chart_data.total_records)
		self.assertEqual(3, chart_data.present_records)
		self.assertEqual(0, chart_data.half_day_records)
		self.assertEqual(0, chart_data.absent_records)
		self.assertEqual(1, chart_data.late_entries)
		self.assertEqual(1, chart_data.early_exits)

		frappe.set_user("employee2@example.com")  # only see their own records
		report = execute(filters)
		chart_data = get_chart_data(report)

		self.assertEqual(3, chart_data.total_records)
		self.assertEqual(1, chart_data.present_records)
		self.assertEqual(1, chart_data.half_day_records)
		self.assertEqual(1, chart_data.absent_records)
		self.assertEqual(1, chart_data.late_entries)
		self.assertEqual(3, chart_data.early_exits)

		frappe.set_user("Administrator")
		assistant.reports_to = manager.name
		assistant.save()

		frappe.set_user("employee1@example.com")  # see their own and their reporter's records
		report = execute(filters)
		chart_data = get_chart_data(report)

		self.assertEqual(6, chart_data.total_records)
		self.assertEqual(4, chart_data.present_records)
		self.assertEqual(1, chart_data.half_day_records)
		self.assertEqual(1, chart_data.absent_records)
		self.assertEqual(2, chart_data.late_entries)
		self.assertEqual(4, chart_data.early_exits)

		frappe.set_user("Administrator")
		assistant.reports_to = ""
		assistant.save()

	def test_get_attendance_records_without_checkins(self):
		emp = make_employee("test_shift_report@example.com", company="_Test Company")

		mark_attendance(emp, date(2023, 1, 1), "Present", "Shift 1", late_entry=1, early_exit=0)
		mark_attendance(emp, date(2023, 1, 2), "Half Day", "Shift 2", late_entry=0, early_exit=1)
		mark_attendance(emp, date(2023, 1, 2), "Absent", "Shift 1", late_entry=1, early_exit=1)

		filters = frappe._dict(
			{
				"company": "_Test Company",
				"from_date": date(2023, 1, 1),
				"to_date": date(2023, 1, 3),
				"include_attendance_without_checkins": 1,
			}
		)

		report = execute(filters)
		table_data = report[1]
		self.assertEqual(len(table_data), 9)

		chart_data = get_chart_data(report)
		self.assertEqual(chart_data.present_records, 5)
		self.assertEqual(chart_data.half_day_records, 2)
		self.assertEqual(chart_data.absent_records, 2)
		self.assertEqual(chart_data.late_entries, 4)
		self.assertEqual(chart_data.early_exits, 6)

		# filter by shift
		filters["shift"] = "Shift 1"
		report = execute(filters)
		table_data = report[1]
		self.assertEqual(len(table_data), 5)

		chart_data = get_chart_data(report)

		self.assertEqual(chart_data.present_records, 4)
		self.assertEqual(chart_data.half_day_records, 0)
		self.assertEqual(chart_data.absent_records, 1)
		self.assertEqual(chart_data.late_entries, 3)
		self.assertEqual(chart_data.early_exits, 2)

	def test_late_entry_and_early_exit_filters_without_grace_period(self):
		frappe.db.set_value(
			"Attendance", {"employee": self.emp1, "attendance_date": date(2023, 1, 2)}, "late_entry", 0
		)
		frappe.db.set_value(
			"Attendance", {"employee": self.emp1, "attendance_date": date(2023, 1, 3)}, "early_exit", 0
		)
		filters = frappe._dict(
			{
				"company": "_Test Company",
				"from_date": date(2023, 1, 1),
				"to_date": date(2023, 1, 3),
				"employee": self.emp1,
			}
		)

		def get_dates(**kwargs):
			return [d.attendance_date for d in execute(frappe._dict({**filters, **kwargs}))[1]]

		self.assertEqual(get_dates(late_entry=1, consider_grace_period=1), [])
		self.assertEqual(get_dates(late_entry=1), [date(2023, 1, 2)])
		self.assertEqual(get_dates(early_exit=1, consider_grace_period=1), [])
		self.assertEqual(get_dates(early_exit=1), [date(2023, 1, 3)])

	def test_work_from_home_and_leave_are_not_absent_records(self):
		emp = make_employee("test_shift_report_wfh@example.com", company="_Test Company")
		mark_attendance(emp, date(2023, 1, 1), "Work From Home", "Shift 1")
		mark_attendance(emp, date(2023, 1, 2), "On Leave", "Shift 1")

		filters = frappe._dict(
			{
				"company": "_Test Company",
				"from_date": date(2023, 1, 1),
				"to_date": date(2023, 1, 3),
				"employee": emp,
				"include_attendance_without_checkins": 1,
			}
		)
		chart_data = get_chart_data(execute(filters))
		self.assertEqual(chart_data.total_records, 2)
		self.assertEqual(chart_data.present_records, 1)
		self.assertEqual(chart_data.absent_records, 0)

	def test_work_from_home_counts_as_present_in_summary(self):
		emp = make_employee("test_shift_report_wfh_absent@example.com", company="_Test Company")

		mark_attendance(emp, date(2023, 1, 1), "Work From Home", "Shift 1")
		mark_attendance(emp, date(2023, 1, 2), "Absent", "Shift 1")

		filters = frappe._dict(
			{
				"company": "_Test Company",
				"employee": emp,
				"from_date": date(2023, 1, 1),
				"to_date": date(2023, 1, 3),
				"include_attendance_without_checkins": 1,
			}
		)
		chart_data = get_chart_data(execute(filters))

		self.assertEqual(chart_data.total_records, 2)
		self.assertEqual(chart_data.present_records, 1)
		self.assertEqual(chart_data.absent_records, 1)


def get_chart_data(report):
	return frappe._dict(
		total_records=len(report[1]),
		present_records=report[4][0]["value"],
		half_day_records=report[4][1]["value"],
		absent_records=report[4][2]["value"],
		late_entries=report[4][3]["value"],
		early_exits=report[4][4]["value"],
	)


def make_checkin(employee, time, log_type):
	frappe.get_doc(
		{
			"doctype": "Employee Checkin",
			"employee": employee,
			"time": time,
			"log_type": log_type,
		}
	).insert()
