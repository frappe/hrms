# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.email.doctype.notification.notification import get_context

from hrms.hr.doctype.training_event.test_training_event import (
	create_training_event,
	create_training_program,
)
from hrms.hr.doctype.training_feedback.test_training_feedback import create_training_feedback
from hrms.payroll.doctype.salary_structure.test_salary_structure import make_employee
from hrms.tests.utils import HRMSTestSuite, make_user


class TestTrainingResult(HRMSTestSuite):
	def setUp(self):
		self.user = make_user("training-manager@example.com")
		create_training_program("Basic Training")
		self.employee = make_employee("robert_loan@trainig.com", company="_Test Company")
		self.employee2 = make_employee("suzie.tan@trainig.com", company="_Test Company")
		self.employee3 = make_employee("training_late@trainig.com", company="_Test Company")
		self.training_event = create_training_event(
			[
				{"employee": self.employee, "attendance": "Present"},
				{"employee": self.employee2, "attendance": "Present"},
			]
		)
		self.training_event.submit()

	def test_amend_cancelled_training_result(self):
		result = create_training_result(self.training_event.name, [self.employee], grade="C").insert()
		with self.set_user(self.user):
			result.submit()
			for grade in ("B", "A"):
				result.cancel()
				amended = frappe.copy_doc(result)
				amended.docstatus = 0
				amended.amended_from = result.name
				amended.employees[0].grade = grade
				amended.insert()
				amended.submit()
				amended.reload()

				self.assertEqual(amended.docstatus, 1)
				self.assertEqual(amended.training_event, result.training_event)
				self.assertEqual(amended.employees[0].grade, grade)
				self.assertEqual(result.reload().docstatus, 2)
				result = amended

	def test_duplicate_active_training_result(self):
		result = create_training_result(self.training_event.name, [self.employee], grade="C").insert()
		with self.set_user(self.user):
			for docstatus in (0, 1):
				with self.subTest(docstatus=docstatus):
					if docstatus:
						result.submit()
					else:
						result.employees[0].grade = "B"
						result.save()

					duplicate = frappe.copy_doc(result)
					duplicate.docstatus = 0
					self.assertRaises(frappe.UniqueValidationError, duplicate.insert)

	def test_event_and_attendee_status_on_submit(self):
		create_training_feedback(self.training_event.name, self.employee2).submit()
		create_training_result(self.training_event.name, [self.employee, self.employee2]).submit()

		self.training_event.reload()
		self.assertEqual(self.training_event.event_status, "Completed")
		statuses = {d.employee: d.status for d in self.training_event.employees}
		self.assertEqual(statuses[self.employee], "Completed")
		self.assertEqual(statuses[self.employee2], "Feedback Submitted")

	def test_employee_validations(self):
		result = create_training_result(self.training_event.name, [self.employee, self.employee3])
		self.assertRaises(frappe.ValidationError, result.insert)

		result = create_training_result(self.training_event.name, [self.employee, self.employee])
		self.assertRaises(frappe.ValidationError, result.insert)

	def test_cancel_restores_event_and_attendee_status(self):
		create_training_feedback(self.training_event.name, self.employee2).submit()
		result = create_training_result(self.training_event.name, [self.employee, self.employee2])
		result.submit()

		frappe.db.set_value("Employee", self.employee, "status", "Left")
		result.cancel()

		self.training_event.reload()
		self.assertEqual(self.training_event.event_status, "Scheduled")
		statuses = {d.employee: d.status for d in self.training_event.employees}
		self.assertEqual(statuses[self.employee], "Open")
		self.assertEqual(statuses[self.employee2], "Feedback Submitted")

	def test_training_feedback_notification(self):
		frappe.reload_doc("hr", "notification", "training_feedback", force=True)
		notification = frappe.get_doc("Notification", "Training Feedback")
		result = frappe.get_doc({"doctype": "Training Result", "training_event": "Test Training Event"})
		context = get_context(result)
		notification.load_standard_properties(context)

		message = frappe.render_template(notification.message, context, restrict_globals=True)
		self.assertIn("Test Training Event", message)
		self.assertIn("Please share your feedback", message)

	def test_submit_completes_training_event(self):
		create_training_program("Basic Training")
		employees = [
			make_employee(f"training-result-{i}@example.com", company="_Test Company") for i in range(3)
		]
		event = create_training_event(
			[
				{"employee": employees[0], "attendance": "Present"},
				{"employee": employees[1], "attendance": "Absent"},
				{"employee": employees[2], "attendance": "Present", "status": "Feedback Submitted"},
			],
			event_name="Training Completion Event",
		)
		event.submit()
		result = frappe.get_doc(
			{
				"doctype": "Training Result",
				"training_event": event.name,
				"employees": [{"employee": employee} for employee in employees],
			}
		).insert()
		result.submit()
		event.reload()

		self.assertEqual(event.event_status, "Completed")
		self.assertEqual([row.status for row in event.employees], ["Completed", "Open", "Feedback Submitted"])


def create_training_result(event, employees, grade="A"):
	return frappe.get_doc(
		{
			"doctype": "Training Result",
			"training_event": event,
			"employees": [{"employee": employee, "hours": 2, "grade": grade} for employee in employees],
		}
	)
