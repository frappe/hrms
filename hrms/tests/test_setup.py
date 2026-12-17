import json

import frappe
from frappe.tests import IntegrationTestCase

from hrms.patches.v16_0.add_hiring_email_templates import execute
from hrms.patches.v16_0.replace_status_hiring_pipeline_board import execute as replace_status_board
from hrms.patches.v16_0.set_interview_applicant_name import execute as set_interview_applicant_name
from hrms.patches.v16_0.show_status_in_job_applicant_list import execute as show_status_in_list
from hrms.setup import (
	HIRING_EMAIL_TEMPLATES,
	OFFER_EMAIL_TEMPLATES,
	create_hiring_email_templates,
	set_hiring_email_template_defaults,
)


class TestHiringDefaults(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)

	def reference(self, template):
		return frappe.db.get_value("Email Template", template, "reference_doctype")

	def test_seed_patch_is_idempotent(self):
		frappe.db.delete("Email Template", {"name": "Offer follow-up"})
		execute()
		execute()
		self.assertEqual(frappe.db.count("Email Template", {"name": "Offer follow-up"}), 1)
		for template in HIRING_EMAIL_TEMPLATES:
			self.assertEqual(self.reference(template), "Job Applicant")

	def test_offer_templates_are_scoped_to_job_offer(self):
		execute()
		for template in OFFER_EMAIL_TEMPLATES:
			self.assertEqual(self.reference(template), "Job Offer")

	def make_template(self, name, reference_doctype=None):
		# a shipped template may be linked from Notifications, so it is reset rather than deleted
		if frappe.db.exists("Email Template", name):
			frappe.db.set_value("Email Template", name, "reference_doctype", reference_doctype)
			return
		frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": name,
				"subject": name,
				"response": name,
				"reference_doctype": reference_doctype,
			}
		).insert(ignore_permissions=True)

	def test_patch_scopes_only_blank_templates(self):
		# a fresh site may not have these shipped templates
		self.make_template("Interview Reminder")
		self.make_template("Leave Application Notification")
		self.make_template("Leave Status Notification", "Employee")
		execute()
		self.assertEqual(self.reference("Interview Reminder"), "Interview")
		self.assertEqual(self.reference("Leave Application Notification"), "Leave Application")
		self.assertEqual(self.reference("Leave Status Notification"), "Employee")

	def test_status_hiring_pipeline_is_replaced_by_the_standard_board(self):
		frappe.flags.in_migrate = True
		self.addCleanup(setattr, frappe.flags, "in_migrate", False)
		frappe.delete_doc("Kanban Board", "Hiring Pipeline", force=True, ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Kanban Board",
				"kanban_board_name": "Hiring Pipeline",
				"reference_doctype": "Job Applicant",
				"field_name": "status",
			}
		).insert(ignore_permissions=True)

		replace_status_board()
		replace_status_board()
		board = frappe.db.get_value(
			"Kanban Board", "Hiring Pipeline", ["field_name", "is_standard"], as_dict=True
		)
		self.assertEqual((board.field_name, board.is_standard), ("status", "Yes"))

	def test_interview_applicant_name_is_filled_once(self):
		applicant = frappe.get_doc(
			{
				"doctype": "Job Applicant",
				"applicant_name": "Named Later",
				"email_id": "named.later@example.com",
			}
		).insert()
		interview = frappe.get_doc(
			{"doctype": "Interview", "job_applicant": applicant.name, "scheduled_on": frappe.utils.nowdate()}
		)
		interview.flags.ignore_validate = True
		interview.insert(ignore_mandatory=True)
		interview.db_set("applicant_name", None)

		set_interview_applicant_name()
		set_interview_applicant_name()
		self.assertEqual(frappe.db.get_value("Interview", interview.name, "applicant_name"), "Named Later")

	def test_hr_settings_start_with_the_shipped_templates(self):
		create_hiring_email_templates()
		frappe.db.set_single_value("HR Settings", "offer_email_template", None)
		frappe.db.set_single_value("HR Settings", "rejection_email_template", "Offer follow-up")

		set_hiring_email_template_defaults()

		self.assertEqual(frappe.db.get_single_value("HR Settings", "offer_email_template"), "Offer letter")
		self.assertEqual(
			frappe.db.get_single_value("HR Settings", "rejection_email_template"), "Offer follow-up"
		)

	def set_list_columns(self, *fieldnames):
		columns = json.dumps(
			[{"fieldname": fieldname, "label": fieldname.title()} for fieldname in fieldnames]
		)
		if frappe.db.exists("List View Settings", "Job Applicant"):
			frappe.db.set_value("List View Settings", "Job Applicant", "fields", columns)
		else:
			frappe.get_doc(
				{"doctype": "List View Settings", "name": "Job Applicant", "fields": columns}
			).insert(ignore_permissions=True)

	def get_list_columns(self):
		columns = json.loads(frappe.db.get_value("List View Settings", "Job Applicant", "fields"))
		return [column["fieldname"] for column in columns]

	def test_saved_list_columns_show_status_instead_of_the_indicator(self):
		self.set_list_columns("applicant_name", "status_field", "source")

		show_status_in_list()
		show_status_in_list()

		self.assertEqual(self.get_list_columns(), ["applicant_name", "status", "source"])

	def test_saved_list_columns_with_status_drop_the_indicator(self):
		self.set_list_columns("status", "status_field", "source")
		show_status_in_list()
		self.assertEqual(self.get_list_columns(), ["status", "source"])
