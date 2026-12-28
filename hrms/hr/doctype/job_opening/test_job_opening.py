# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.utils import add_days, getdate

from erpnext.setup.doctype.designation.test_designation import create_designation
from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.job_opening.job_opening import close_expired_job_openings
from hrms.hr.doctype.staffing_plan.test_staffing_plan import make_company
from hrms.hr.report.monthly_attendance_sheet.test_monthly_attendance_sheet import create_branch
from hrms.hr.web_form.job_application.job_application import get_context as get_job_application_context
from hrms.tests.test_utils import create_department, create_shared_company
from hrms.tests.utils import HRMSTestSuite


class TestJobOpening(HRMSTestSuite):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		create_shared_company(
			"_Test Opening Company", abbr="_TOC", parent_company="_Test Company 3", country="Pakistan"
		)

	def test_vacancies_fulfilled(self):
		make_employee("test_job_opening@example.com", company="_Test Opening Company", designation="Designer")

		staffing_plan = frappe.get_doc(
			{
				"doctype": "Staffing Plan",
				"company": "_Test Opening Company",
				"name": "Test",
				"from_date": getdate(),
				"to_date": add_days(getdate(), 10),
			}
		)

		staffing_plan.append(
			"staffing_details",
			{"designation": "Designer", "vacancies": 1, "estimated_cost_per_position": 50000},
		)
		staffing_plan.insert()
		staffing_plan.submit()

		self.assertEqual(staffing_plan.staffing_details[0].number_of_positions, 2)

		# allows creating 1 job opening as per vacancy
		opening_1 = get_job_opening()
		opening_1.insert()

		# vacancies as per staffing plan already fulfilled via job opening and existing employee count
		opening_2 = get_job_opening(job_title="Designer New")
		self.assertRaises(frappe.ValidationError, opening_2.insert)

		# allows updating existing job opening
		opening_1.status = "Closed"
		opening_1.save()

	def test_close_job_opening_after_employee_creation(self):
		staffing_plan = frappe.get_doc(
			{
				"doctype": "Staffing Plan",
				"company": "_Test Opening Company",
				"name": "Test",
				"from_date": getdate(),
				"to_date": add_days(getdate(), 10),
			}
		)

		staffing_plan.append(
			"staffing_details",
			{"designation": "Designer", "vacancies": 1, "estimated_cost_per_position": 50000},
		)
		staffing_plan.insert()
		staffing_plan.submit()

		opening = get_job_opening()
		opening.insert()

		make_employee(
			"test_job_opening_after_hiring@example.com",
			company="_Test Opening Company",
			designation="Designer",
		)

		opening.status = "Closed"
		close_warning = opening.get_close_warning()
		self.assertIn("may not be according to the Staffing Plan", close_warning)
		self.assertNotIn("<table", close_warning)
		self.assertIn("Designer", close_warning)
		self.assertIn("<strong><a", close_warning)
		opening.save()

		self.assertEqual(opening.status, "Closed")

	def test_close_job_opening_under_staffing_plan_shows_warning(self):
		staffing_plan = frappe.get_doc(
			{
				"doctype": "Staffing Plan",
				"company": "_Test Opening Company",
				"name": "Test",
				"from_date": getdate(),
				"to_date": add_days(getdate(), 10),
			}
		)

		staffing_plan.append(
			"staffing_details",
			{"designation": "Designer", "vacancies": 3, "estimated_cost_per_position": 50000},
		)
		staffing_plan.insert()
		staffing_plan.submit()

		opening = get_job_opening(job_title="Designer Under Plan")
		opening.insert()

		opening.status = "Closed"
		self.assertIn("may not be according to the Staffing Plan", opening.get_close_warning())
		opening.save()

		self.assertEqual(opening.status, "Closed")

	def test_close_expired_job_openings(self):
		today = getdate()

		opening_1 = get_job_opening()
		opening_1.posted_on = add_days(today, -2)
		opening_1.closes_on = add_days(today, -1)
		opening_1.insert()

		opening_2 = get_job_opening(job_title="Designer New")
		opening_2.insert()

		close_expired_job_openings()
		opening_1.reload()
		opening_2.reload()

		self.assertEqual(opening_1.status, "Closed")
		self.assertEqual(opening_1.closed_on, today)
		self.assertEqual(opening_2.status, "Open")

	def test_job_application_form_shows_published_job_title(self):
		published = get_job_opening(
			publish=1,
			department=create_department("Design"),
			location=create_branch("Pune"),
			employment_type="Full-time",
			description="Design the product.",
		)
		published.insert()
		unpublished = get_job_opening(job_title="Designer Internal")
		unpublished.insert()

		def get_title(job_opening):
			context = frappe._dict(web_form_doc=frappe._dict())
			frappe.form_dict.job_title = job_opening
			try:
				get_job_application_context(context)
			finally:
				frappe.form_dict.pop("job_title", None)
			return context.web_form_doc.job_opening_title

		self.assertEqual(get_title(published.name), "Designer")
		self.assertIsNone(get_title(unpublished.name))

	def test_publishing_needs_careers_page_details(self):
		opening = get_job_opening(job_title="Unfinished Opening", publish=1)
		self.assertRaises(frappe.ValidationError, opening.insert)

		opening.publish = 0
		opening.insert()
		opening.publish = 1
		self.assertRaises(frappe.ValidationError, opening.save)

	def test_scheduler_closes_a_published_opening_missing_careers_details(self):
		opening = get_job_opening(job_title="Legacy Opening")
		opening.posted_on = add_days(getdate(), -2)
		opening.closes_on = add_days(getdate(), -1)
		opening.insert()
		# published before the careers page needed these details
		opening.db_set("publish", 1)

		close_expired_job_openings()
		self.assertEqual(frappe.db.get_value("Job Opening", opening.name, "status"), "Closed")

	def test_reopening_a_published_opening_needs_careers_page_details(self):
		opening = get_job_opening(job_title="Closed Unfinished Opening", status="Closed")
		opening.insert()
		opening.publish = 1
		opening.save()

		opening.status = "Open"
		self.assertRaises(frappe.ValidationError, opening.save)

	def test_legacy_published_opening_still_edits_and_closes(self):
		opening = get_job_opening(job_title="Legacy Live Opening")
		opening.insert()
		opening.db_set("publish", 1)
		opening.reload()

		opening.vacancies = 3
		opening.save()
		opening.status = "Closed"
		opening.save()
		self.assertEqual(frappe.db.get_value("Job Opening", opening.name, "status"), "Closed")

	def test_duplicate_job_title_gets_unique_route(self):
		opening_1 = get_job_opening(job_title="Designer Route").insert()
		opening_2 = frappe.get_doc(
			{
				"doctype": "Job Opening",
				"job_title": "Designer Route",
				"designation": "Designer",
				"company": "_Test Opening Company",
				"status": "Open",
			}
		).insert()

		self.assertEqual(opening_1.route, "jobs/_test_opening_company/designer-route")
		self.assertEqual(
			opening_2.route, f"{opening_1.route}-{frappe.scrub(opening_2.name).replace('_', '-')}"
		)

	def test_vacancies_checked_against_staffing_plan(self):
		make_staffing_plan(vacancies=2)

		self.assertRaises(
			frappe.ValidationError, get_job_opening(job_title="Designer Three", vacancies=3).insert
		)
		get_job_opening(job_title="Designer Two", vacancies=2).insert()
		self.assertRaises(
			frappe.ValidationError, get_job_opening(job_title="Designer One", vacancies=1).insert
		)

	def test_designation_change_re_resolves_staffing_plan(self):
		make_staffing_plan(vacancies=1)
		opening = get_job_opening(job_title="Designer Plan").insert()
		self.assertEqual(opening.staffing_plan, "_Test Opening Plan")

		opening.designation = create_designation(designation_name="_Test Unplanned Designation").name
		opening.save()

		self.assertFalse(opening.staffing_plan)
		self.assertFalse(opening.planned_vacancies)


def make_hire(job_opening, email_id):
	"""Applicant for the opening with a submitted, accepted Job Offer"""
	from hrms.hr.doctype.job_offer.test_job_offer import create_job_offer
	from hrms.tests.test_utils import create_job_applicant

	frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
	applicant = create_job_applicant(email_id=email_id, applicant_name=email_id.split("@")[0])
	applicant.db_set("job_title", job_opening)
	create_job_offer(job_applicant=applicant.name, status="Accepted").submit()
	return applicant


def make_staffing_plan(vacancies):
	staffing_plan = frappe.get_doc(
		{
			"doctype": "Staffing Plan",
			"company": "_Test Opening Company",
			"name": "_Test Opening Plan",
			"from_date": getdate(),
			"to_date": add_days(getdate(), 10),
		}
	)
	staffing_plan.append(
		"staffing_details",
		{"designation": "Designer", "vacancies": vacancies, "estimated_cost_per_position": 50000},
	)
	staffing_plan.insert()
	staffing_plan.submit()
	return staffing_plan


def get_job_opening(**args):
	args = frappe._dict(args)

	opening = frappe.db.exists("Job Opening", {"job_title": args.job_title or "Designer"})
	if opening:
		return frappe.get_doc("Job Opening", opening)

	opening = frappe.get_doc(
		{
			"doctype": "Job Opening",
			"job_title": "Designer",
			"designation": "Designer",
			"company": "_Test Opening Company",
			"status": "Open",
		}
	)

	opening.update(args)

	return opening
