# Copyright (c) 2024, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
<<<<<<< HEAD
from frappe.tests.utils import FrappeTestCase
=======
from frappe.tests.classes.context_managers import freeze_time
>>>>>>> 05e0690 (fix(shift assignment): check dates against joining and relieving dates)
from frappe.utils import add_days, getdate

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.shift_schedule.shift_schedule import get_or_insert_shift_schedule
from hrms.hr.doctype.shift_type.test_shift_type import setup_shift_type

# On FrappeTestCase, the doctype test records and all
# link-field test record depdendencies are recursively loaded
# Use these module variables to add/remove to/from that list


class TestShiftScheduleAssignment(FrappeTestCase):
	def setUp(self):
		for dt in ["Shift Type", "Shift Schedule", "Shift Schedule Assignment", "Shift Assignment"]:
			frappe.db.delete(dt)

		self.employee = make_employee("test@scheduleassignment.com", company="_Test Company")
		self.shift_type = setup_shift_type(
			shift_type="Test Schedule Assignment", start_time="08:00:00", end_time="12:00:00"
		)
		self.shift_schedule = get_or_insert_shift_schedule(
			self.shift_type.name, "Every Week", ["Monday", "Tuesday", "Wednesday"]
		)

	def tearDown(self):
		frappe.db.rollback()

	def test_existing_shift_assignment_validation(self):
		shift_schedule_assignment = frappe.get_doc(
			{
				"doctype": "Shift Schedule Assignment",
				"employee": self.employee,
				"company": "_Test Company",
				"shift_schedule": self.shift_schedule,
				"shift_status": "Active",
				"create_shifts_after": add_days(getdate(), -10),
			}
		).insert()
		create_shifts_after = shift_schedule_assignment.create_shifts_after

		shift_schedule_assignment.create_shifts(
			add_days(create_shifts_after, 1), add_days(create_shifts_after, 15)
		)

		shift_schedule_assignment.reload()
		shift_schedule_assignment.create_shifts_after = getdate()

		self.assertRaises(frappe.ValidationError, shift_schedule_assignment.save)
		shift_schedule_assignment.reload()
		shift_schedule_assignment.create_shifts_after = add_days(getdate(), 6)

		shift_schedule_assignment.save()
		self.assertEqual(shift_schedule_assignment.create_shifts_after, add_days(getdate(), 6))

	def test_create_shifts_when_end_date_is_last_day_of_schedule_week(self):
		days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
		shift_schedule = get_or_insert_shift_schedule(self.shift_type.name, "Every 3 Weeks", days)
		shift_schedule_assignment = frappe.get_doc(
			{
				"doctype": "Shift Schedule Assignment",
				"employee": self.employee,
				"company": "_Test Company",
				"shift_schedule": shift_schedule,
				"shift_status": "Active",
			}
		).insert()

		# end date falls on Sunday, the last day of a schedule week starting Monday
		shift_schedule_assignment.create_shifts("2026-09-21", "2026-12-20")

		shift_assignments = frappe.get_all(
			"Shift Assignment",
			filters={"shift_schedule_assignment": shift_schedule_assignment.name},
			fields=["start_date", "end_date"],
			order_by="start_date",
		)
		self.assertEqual(
			[(str(d.start_date), str(d.end_date)) for d in shift_assignments],
			[
				("2026-09-21", "2026-09-27"),
				("2026-10-12", "2026-10-18"),
				("2026-11-02", "2026-11-08"),
				("2026-11-23", "2026-11-29"),
				("2026-12-14", "2026-12-20"),
			],
		)
<<<<<<< HEAD
=======

	def test_multi_week_schedule_keeps_its_cycle_when_continued(self):
		days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
		shift_schedule = get_or_insert_shift_schedule(self.shift_type.name, "Every 2 Weeks", days)
		shift_schedule_assignment = frappe.get_doc(
			{
				"doctype": "Shift Schedule Assignment",
				"employee": self.employee,
				"company": "_Test Company",
				"shift_schedule": shift_schedule,
				"shift_status": "Active",
			}
		).insert()

		shift_schedule_assignment.create_shifts("2026-06-01", "2026-06-19")
		shift_schedule_assignment.reload()
		self.assertEqual(str(shift_schedule_assignment.create_shifts_after), "2026-06-19")

		# continuation as done by the scheduler
		shift_schedule_assignment.create_shifts(
			add_days(shift_schedule_assignment.create_shifts_after, 1), "2026-07-17"
		)
		shift_assignments = frappe.get_all(
			"Shift Assignment",
			filters={"shift_schedule_assignment": shift_schedule_assignment.name},
			fields=["start_date", "end_date"],
			order_by="start_date",
		)
		self.assertEqual(
			[(str(d.start_date), str(d.end_date)) for d in shift_assignments],
			[
				("2026-06-01", "2026-06-05"),
				("2026-06-15", "2026-06-19"),
				("2026-06-29", "2026-07-03"),
				("2026-07-13", "2026-07-17"),
			],
		)

	def test_no_shifts_from_cancelled_schedule(self):
		from hrms.hr.doctype.shift_schedule_assignment.shift_schedule_assignment import (
			process_auto_shift_creation,
		)

		shift_schedule = get_or_insert_shift_schedule(self.shift_type.name, "Every Week", ["Friday"])
		shift_schedule_assignment = frappe.get_doc(
			{
				"doctype": "Shift Schedule Assignment",
				"employee": self.employee,
				"company": "_Test Company",
				"shift_schedule": shift_schedule,
				"shift_status": "Active",
				"enabled": 1,
				"create_shifts_after": add_days(getdate(), -1),
			}
		).insert()
		frappe.get_doc("Shift Schedule", shift_schedule).cancel()

		process_auto_shift_creation()
		self.assertFalse(
			frappe.db.exists(
				"Shift Assignment", {"shift_schedule_assignment": shift_schedule_assignment.name}
			)
		)
		self.assertRaises(frappe.ValidationError, shift_schedule_assignment.create_shifts, getdate())

	def test_auto_created_shifts_stop_at_relieving_date(self):
		from hrms.hr.doctype.shift_schedule_assignment.shift_schedule_assignment import (
			process_auto_shift_creation,
		)

		relieving_date = add_days(getdate(), 20)
		frappe.db.set_value("Employee", self.employee, "relieving_date", relieving_date)
		days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
		shift_schedule_assignment = frappe.get_doc(
			{
				"doctype": "Shift Schedule Assignment",
				"employee": self.employee,
				"company": "_Test Company",
				"shift_schedule": get_or_insert_shift_schedule(self.shift_type.name, "Every Week", days),
				"shift_status": "Active",
				"enabled": 1,
				"create_shifts_after": add_days(getdate(), -1),
			}
		).insert()

		process_auto_shift_creation()
		filters = {"shift_schedule_assignment": shift_schedule_assignment.name, "docstatus": 1}
		self.assertEqual(
			frappe.get_all("Shift Assignment", filters, ["start_date", "end_date"], as_list=True),
			((getdate(), relieving_date),),
		)

		comments = {"reference_name": shift_schedule_assignment.name, "comment_type": "Info"}
		self.assertEqual(frappe.db.count("Comment", comments), 1)

		# nothing is left to create once shifts reach the relieving date
		with freeze_time(add_days(relieving_date, 1)):
			process_auto_shift_creation()
		self.assertEqual(frappe.db.count("Shift Assignment", filters), 1)
		self.assertEqual(frappe.db.count("Comment", comments), 1)
>>>>>>> 05e0690 (fix(shift assignment): check dates against joining and relieving dates)
