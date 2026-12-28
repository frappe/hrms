# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors and Contributors
# See license.txt

from urllib.parse import parse_qs, urlparse

import frappe
from frappe.email.doctype.email_template.email_template import get_email_template
from frappe.tests.classes.context_managers import freeze_time
from frappe.utils import add_days, get_weekday, getdate, nowdate

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.job_applicant.job_applicant import get_applicant_to_hire_percentage
from hrms.hr.doctype.job_offer.job_offer import (
	compute_compensation,
	copy_regional_config,
	create_employee_onboarding,
	get_holiday_summary,
	get_leave_allocations,
	get_offer_acceptance_rate,
	get_offer_response_url,
	respond_to_offer,
)
from hrms.hr.doctype.job_offer.job_offer import make_employee as make_employee_from_job_offer
from hrms.hr.doctype.shift_type.test_shift_type import setup_shift_type
from hrms.hr.doctype.staffing_plan.test_staffing_plan import make_company
from hrms.overrides.employee_master import update_job_applicant_and_offer
from hrms.payroll.doctype.salary_structure.test_salary_structure import make_salary_structure
from hrms.payroll.doctype.salary_structure_assignment.salary_structure_assignment import (
	PERIODS_PER_YEAR,
)
from hrms.payroll.doctype.salary_structure_assignment.test_salary_structure_assignment import (
	_make_component,
)
from hrms.setup import create_hiring_email_templates
from hrms.tests.test_utils import create_designation, create_job_applicant
from hrms.tests.utils import HRMSTestSuite, make_user
from hrms.www.job_offer_response import get_context as get_offer_response_context

TAKE_HOME = "Take Home* (Income Tax applicable as per IT Act)"


class TestJobOffer(HRMSTestSuite):
	def setUp(self):
		create_designation(designation_name="Researcher")

	def test_job_offer_creation_against_vacancies(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 1)
		job_applicant = create_job_applicant(email_id="test_job_offer@example.com")
		job_offer = create_job_offer(job_applicant=job_applicant.name, designation="UX Designer")

		create_staffing_plan(
			name="Test No Vacancies",
			staffing_details=[
				{"designation": "UX Designer", "vacancies": 0, "estimated_cost_per_position": 5000}
			],
			company="_Test Company",
		)
		self.assertRaises(frappe.ValidationError, job_offer.submit)

		# test creation of job offer when vacancies are not present
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		job_offer.submit()
		self.assertTrue(frappe.db.exists("Job Offer", job_offer.name))

	def test_job_applicant_update(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		create_staffing_plan()
		job_applicant = create_job_applicant(email_id="test_job_applicants@example.com")
		job_offer = create_job_offer(job_applicant=job_applicant.name)
		job_offer.submit()
		job_applicant.reload()
		self.assertEqual(job_applicant.status, "Hired")

		# status update after rejection
		job_offer.status = "Rejected"
		job_offer.submit()
		job_applicant.reload()
		self.assertEqual(job_applicant.status, "Rejected")
		frappe.db.set_single_value("HR Settings", "check_vacancies", 1)

	def test_draft_job_offer_does_not_move_job_applicant(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		job_applicant = create_job_applicant(email_id="draft_offer@example.com")
		job_offer = create_job_offer(job_applicant=job_applicant.name, status="Accepted")
		job_offer.save()

		job_applicant.reload()
		self.assertEqual(job_applicant.status, "Applied")

		job_offer.submit()
		job_applicant.reload()
		self.assertEqual(job_applicant.status, "Hired")

	def test_cancelled_job_offer_reverts_job_applicant(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		for status in ("Accepted", "Rejected"):
			job_applicant = create_job_applicant(email_id=f"cancel_{status.lower()}@example.com")
			job_offer = create_job_offer(job_applicant=job_applicant.name, status=status)
			job_offer.submit()

			job_applicant.reload()
			self.assertEqual(job_applicant.status, {"Accepted": "Hired", "Rejected": "Rejected"}[status])

			job_offer.cancel()
			job_applicant.reload()
			self.assertEqual(job_applicant.status, "Shortlisted")

	def test_cancelled_job_offer_keeps_newer_applicant_status(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		job_applicant = create_job_applicant(email_id="cancel_newer@example.com")
		job_offer = create_job_offer(job_applicant=job_applicant.name, status="Accepted")
		job_offer.submit()

		frappe.db.set_value("Job Applicant", job_applicant.name, "status", "Rejected")
		job_offer.cancel()

		job_applicant.reload()
		self.assertEqual(job_applicant.status, "Rejected")

	def test_cancel_marks_the_offer_cancelled_and_moves_the_applicant_back(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		job_applicant = create_job_applicant(email_id="test_job_offer_cancel@example.com")
		job_offer = create_job_offer(job_applicant=job_applicant.name, status="Awaiting Response")
		job_offer.submit()
		self.assertEqual(frappe.db.get_value("Job Applicant", job_applicant.name, "status"), "Offered")

		job_offer.cancel()

		self.assertEqual(frappe.db.get_value("Job Offer", job_offer.name, "status"), "Cancelled")
		self.assertEqual(frappe.db.get_value("Job Applicant", job_applicant.name, "status"), "Shortlisted")

	def test_rejected_job_offers_do_not_use_vacancies(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 1)
		create_staffing_plan(
			name="Test Rejected Offers",
			staffing_details=[
				{"designation": "UX Designer", "vacancies": 1, "estimated_cost_per_position": 5000}
			],
			company="_Test Company",
		)
		job_applicant = create_job_applicant(email_id="test_rejected_offer_vacancy@example.com")
		create_job_offer(
			job_applicant=job_applicant.name, designation="UX Designer", status="Rejected"
		).submit()

		another_applicant = create_job_applicant(email_id="test_offer_after_rejection@example.com")
		job_offer = create_job_offer(job_applicant=another_applicant.name, designation="UX Designer")
		job_offer.submit()
		self.assertEqual(job_offer.docstatus, 1)

		third_applicant = create_job_applicant(email_id="test_offer_without_vacancy@example.com")
		self.assertRaises(
			frappe.ValidationError,
			create_job_offer(job_applicant=third_applicant.name, designation="UX Designer").insert,
		)

	def test_recruitment_metrics(self):
		job_applicant1 = create_job_applicant(email_id="test_job_applicant1@example.com")
		job_applicant2 = create_job_applicant(email_id="test_job_applicant2@example.com")
		job_offer = create_job_offer(job_applicant=job_applicant1.name)
		job_offer.status = "Accepted"
		job_offer.submit()

		self.assertEqual(get_applicant_to_hire_percentage().get("value"), 50)

		job_offer = create_job_offer(job_applicant=job_applicant2.name)
		job_offer.status = "Rejected"
		job_offer.submit()

		self.assertEqual(get_offer_acceptance_rate().get("value"), 50)

	def test_status_on_save(self):
		job_applicant = create_job_applicant(email_id="test_job_offer_status@example.com")
		job_offer = create_job_offer(job_applicant=job_applicant.name)
		job_offer.save()
		job_offer.discard()
		job_offer.reload()
		self.assertEqual(job_offer.status, "Cancelled")

	def test_status_moves_from_draft_to_awaiting_response(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		job_offer = create_job_offer(status="Awaiting Response")
		job_offer.save()
		self.assertEqual(job_offer.status, "Draft")

		job_offer.submit()
		self.assertEqual(job_offer.status, "Ready to Send")

		add_offer_email(job_offer, "Received")
		job_offer.reload()
		self.assertEqual(job_offer.status, "Ready to Send")

		add_offer_email(job_offer, "Sent", recipients="hiring.manager@example.com")
		job_offer.reload()
		self.assertEqual(job_offer.status, "Ready to Send")

		add_offer_email(job_offer, "Sent")
		job_offer.reload()
		self.assertEqual(job_offer.status, "Awaiting Response")

	def test_status_set_at_submit_is_kept(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		job_offer = create_job_offer(status="Accepted")
		job_offer.submit()
		self.assertEqual(job_offer.status, "Accepted")

		add_offer_email(job_offer, "Sent")
		job_offer.reload()
		self.assertEqual(job_offer.status, "Accepted")

	def test_submitted_offer_cannot_go_back_to_draft(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		job_offer = create_job_offer(status="Awaiting Response")
		job_offer.submit()

		for status in ("Draft", "Cancelled"):
			job_offer.status = status
			self.assertRaises(frappe.ValidationError, job_offer.save)
			job_offer.reload()
		self.assertEqual(job_offer.status, "Awaiting Response")

	def test_accepted_on_is_the_day_the_offer_was_accepted(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		job_offer = create_job_offer(status="Awaiting Response")
		job_offer.submit()
		self.assertIsNone(job_offer.accepted_on)

		accepted_day = getdate(f"{getdate().year}-03-10")
		with freeze_time(accepted_day):
			job_offer.status = "Accepted"
			job_offer.save()
		self.assertEqual(job_offer.accepted_on, accepted_day)

		job_offer.save()
		self.assertEqual(job_offer.accepted_on, accepted_day, "a later save moved the day")

		job_offer.status = "Awaiting Response"
		job_offer.save()
		self.assertIsNone(job_offer.accepted_on)

	def test_draft_offer_accepted_gets_accepted_on(self):
		job_offer = create_job_offer(status="Accepted")
		job_offer.insert()
		self.assertEqual(job_offer.accepted_on, getdate())

	def test_patch_fills_accepted_on_from_the_change_history(self):
		from hrms.patches.v16_0.set_job_offer_accepted_on import execute

		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		with_history, without_history = (
			create_job_offer(
				applicant_name=name,
				applicant_email=f"{name.lower().replace(' ', '.')}@example.com",
				status="Accepted",
			)
			for name in ("Priya Nair", "Rahul Mehta")
		)
		for offer in (with_history, without_history):
			offer.submit()
			offer.db_set("accepted_on", None)

		accepted_day = getdate(f"{getdate().year}-03-10")
		with freeze_time(accepted_day):
			frappe.get_doc(
				{
					"doctype": "Version",
					"ref_doctype": "Job Offer",
					"docname": with_history.name,
					"data": frappe.as_json({"changed": [["status", "Awaiting Response", "Accepted"]]}),
				}
			).insert(ignore_permissions=True)

		execute()
		self.assertEqual(frappe.db.get_value("Job Offer", with_history.name, "accepted_on"), accepted_day)
		self.assertIsNone(frappe.db.get_value("Job Offer", without_history.name, "accepted_on"))

	def test_job_offer_without_job_applicant(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		job_offer = create_job_offer(
			applicant_name="Walk In Candidate",
			applicant_email="walk_in_candidate@example.com",
			status="Awaiting Response",
		)
		job_offer.submit()

		job_offer.reload()
		self.assertFalse(job_offer.job_applicant)
		self.assertEqual(job_offer.applicant_name, "Walk In Candidate")

	def test_duplicate_job_offer_for_same_email(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		create_job_offer(
			applicant_name="Duplicate Candidate",
			applicant_email="duplicate_candidate@example.com",
			status="Awaiting Response",
		).submit()

		duplicate = create_job_offer(
			applicant_name="Duplicate Candidate",
			applicant_email="duplicate_candidate@example.com",
			status="Awaiting Response",
		)
		self.assertRaises(frappe.ValidationError, duplicate.save)

		# a different email is not a duplicate
		create_job_offer(
			applicant_name="Another Candidate",
			applicant_email="another_candidate@example.com",
			status="Awaiting Response",
		).save()

	def test_duplicate_job_offer_allowed_after_rejection(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		rejected = create_job_offer(
			applicant_name="Reoffered Candidate",
			applicant_email="reoffered_candidate@example.com",
			status="Rejected",
		)
		rejected.submit()

		create_job_offer(
			applicant_name="Reoffered Candidate",
			applicant_email="reoffered_candidate@example.com",
			status="Awaiting Response",
		).save()

	def test_make_employee_without_job_applicant(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		job_offer = create_job_offer(
			applicant_name="Intern Candidate",
			applicant_email="intern_candidate@example.com",
			status="Awaiting Response",
		)
		job_offer.submit()

		employee = make_employee_from_job_offer(job_offer.name)
		self.assertEqual(employee.first_name, "Intern Candidate")
		self.assertEqual(employee.personal_email, "intern_candidate@example.com")
		self.assertEqual(employee.job_offer, job_offer.name)

		employee.date_of_birth = "1990-05-08"
		employee.date_of_joining = nowdate()
		employee.gender = "Female"
		employee.insert()

		job_offer.reload()
		self.assertEqual(job_offer.status, "Accepted")

		job_offer.run_method("onload")
		self.assertEqual(job_offer.get_onload("employee"), employee.name)

	def test_create_employee_onboarding_keeps_offer_joining_date(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		joining = add_days(nowdate(), 10)
		job_offer = create_job_offer(
			applicant_name="Onboarding Candidate",
			applicant_email="onboarding_candidate@example.com",
			status="Accepted",
			date_of_joining=joining,
		)
		job_offer.submit()

		name = create_employee_onboarding(
			job_offer.name, boarding_begins_on=nowdate(), date_of_joining=add_days(nowdate(), 30)
		)

		onboarding = frappe.get_doc("Employee Onboarding", name)
		self.assertEqual(onboarding.job_offer, job_offer.name)
		self.assertEqual(onboarding.employee_name, "Onboarding Candidate")
		self.assertEqual(getdate(onboarding.boarding_begins_on), getdate(nowdate()))
		self.assertEqual(getdate(onboarding.date_of_joining), getdate(joining))

	def test_create_employee_onboarding_fills_missing_joining_date(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		job_offer = create_job_offer(
			applicant_name="Undated Candidate",
			applicant_email="undated_candidate@example.com",
			status="Accepted",
		)
		job_offer.submit()

		joining = add_days(nowdate(), 5)
		name = create_employee_onboarding(
			job_offer.name, boarding_begins_on=nowdate(), date_of_joining=joining
		)

		onboarding = frappe.get_doc("Employee Onboarding", name)
		self.assertEqual(getdate(onboarding.date_of_joining), getdate(joining))

	def test_onload_employee_ignores_unrelated_offers(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		unrelated = create_job_offer(
			applicant_name="Unrelated Candidate",
			applicant_email="unrelated_candidate@example.com",
			status="Awaiting Response",
		)
		unrelated.save()
		unrelated.run_method("onload")
		self.assertFalse(unrelated.get_onload("employee"))

	def test_rejected_job_offer_not_accepted_on_employee_creation(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		job_offer = create_job_offer(
			applicant_name="Rejected Candidate",
			applicant_email="rejected_candidate@example.com",
			status="Rejected",
		)
		job_offer.submit()

		employee = make_employee_from_job_offer(job_offer.name)
		employee.date_of_birth = "1990-05-08"
		employee.date_of_joining = nowdate()
		employee.gender = "Female"
		employee.insert()

		job_offer.reload()
		self.assertEqual(job_offer.status, "Rejected")

	def test_rejected_job_offer_does_not_accept_job_applicant(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		job_applicant = create_job_applicant(email_id="rejected_sync@example.com")
		job_offer = create_job_offer(job_applicant=job_applicant.name, status="Rejected")
		job_offer.submit()

		update_job_applicant_and_offer(frappe._dict({"job_applicant": job_applicant.name}))

		job_applicant.reload()
		job_offer.reload()
		self.assertEqual(job_offer.status, "Rejected")
		self.assertEqual(job_applicant.status, "Rejected")

	def test_reoffered_applicant_accepts_live_job_offer(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		job_applicant = create_job_applicant(email_id="reoffered_pick@example.com")

		rejected = create_job_offer(job_applicant=job_applicant.name, status="Rejected")
		rejected.submit()
		live = create_job_offer(job_applicant=job_applicant.name, status="Awaiting Response")
		live.save()

		update_job_applicant_and_offer(frappe._dict({"job_applicant": job_applicant.name}))

		live.reload()
		rejected.reload()
		self.assertEqual(live.status, "Accepted")
		self.assertEqual(rejected.status, "Rejected")

	def test_working_hours_follow_the_shift(self):
		night = setup_shift_type(
			shift_type="_Test Offer Night Shift", start_time="21:00:00", end_time="06:30:00"
		)
		day = setup_shift_type(shift_type="_Test Offer Day Shift", start_time="10:00:00", end_time="18:30:00")

		applicant = create_job_applicant(email_id="test_offer_typed_hours@example.com")
		typed = create_job_offer(job_applicant=applicant.name, shift_type=day.name, working_hours=8)
		typed.save()
		self.assertEqual(typed.working_hours, 8)

		job_offer = create_job_offer(shift_type=night.name)
		job_offer.save()
		self.assertEqual(job_offer.working_hours, 9.5)

		job_offer.working_hours = 9
		job_offer.save()
		self.assertEqual(job_offer.working_hours, 9)

		job_offer.shift_type = day.name
		job_offer.save()
		self.assertEqual(job_offer.working_hours, 8.5)

	def test_ctc_agrees_with_salary_structure_assignment(self):
		base = 50000
		employee = make_employee("test_offer_ctc@example.com", company="_Test Company")
		structure = make_salary_structure(
			"Test Offer CTC Structure", "Monthly", employee=employee, base=base, currency="INR"
		)
		assignment = frappe.get_last_doc(
			"Salary Structure Assignment", filters={"employee": employee, "docstatus": 1}
		)

		details = compute_from_base(structure.name, base)

		self.assertTrue(details["components"])
		self.assertAlmostEqual(details["ctc"], assignment.ctc, places=2)

	def test_breakup_rows_sum_to_ctc(self):
		base = 50000
		structure = make_salary_structure(
			"Test Offer CTC Sum Structure", "Monthly", base=base, currency="INR"
		)
		details = compute_from_base(structure.name, base)

		component_total = sum(row["yearly"] for row in component_rows(details))
		self.assertAlmostEqual(component_total, details["ctc"], places=2)

	def test_breakup_excludes_deductions(self):
		base = 50000
		structure = make_salary_structure(
			"Test Offer CTC Deduction Structure", "Monthly", base=base, currency="INR"
		)
		deduction_components = {row.salary_component for row in structure.deductions}
		self.assertTrue(deduction_components)

		details = compute_from_base(structure.name, base)
		components = {row["fixed_components"] for row in component_rows(details)}

		self.assertFalse(components & deduction_components)

	def test_breakup_labels_carry_no_abbreviation(self):
		base = 50000
		structure = make_salary_structure(
			"Test Offer CTC Label Structure", "Monthly", base=base, currency="INR"
		)
		details = compute_from_base(structure.name, base)
		self.assertTrue(component_rows(details))

		for row in component_rows(details):
			self.assertNotIn("(", row["fixed_components"])

	def test_breakup_reads_top_to_bottom(self):
		base = 50000
		structure = make_capped_pf_structure("Test Offer Summary Structure")
		details = compute_from_base(structure.name, base)

		labels = [row["fixed_components"] for row in details["components"]]
		self.assertEqual(
			labels,
			[
				"JO Test Basic",
				"Gross Pay",
				"JO Test Employer PF",
				"Total Cost to Company (CTC)",
				TAKE_HOME,
			],
		)
		self.assertEqual([row["is_summary"] for row in details["components"]], [0, 1, 0, 1, 1])

		summaries = summary_rows(details)
		self.assertAlmostEqual(summaries["Gross Pay"]["per_cycle"], base * 0.5, places=2)
		self.assertAlmostEqual(summaries["Total Cost to Company (CTC)"]["yearly"], details["ctc"], places=2)
		self.assertAlmostEqual(
			summaries["Total Cost to Company (CTC)"]["per_cycle"], details["ctc"] / 12, places=2
		)

	def test_zero_components_are_left_out(self):
		base = 50000
		_make_component("JO Test Basic", "JOTB", "Earning", amount_based_on_formula=1, formula="base * 0.5")
		_make_component("JO Test Nil", "JOTN", "Earning", amount_based_on_formula=1, formula="0")
		structure = make_salary_structure(
			"Test Offer Nil Structure",
			"Monthly",
			currency="INR",
			earnings=[
				{
					"salary_component": "JO Test Basic",
					"abbr": "JOTB",
					"amount_based_on_formula": 1,
					"formula": "base * 0.5",
				},
				{
					"salary_component": "JO Test Nil",
					"abbr": "JOTN",
					"amount_based_on_formula": 1,
					"formula": "0",
				},
			],
			deductions=[],
		)
		details = compute_from_base(structure.name, base)

		labels = [row["fixed_components"] for row in details["components"]]
		self.assertIn("JO Test Basic", labels)
		self.assertNotIn("JO Test Nil", labels)

	def test_take_home_nets_off_employee_deductions(self):
		base = 50000
		_make_component("JO Test Basic", "JOTB", "Earning", amount_based_on_formula=1, formula="base * 0.5")
		_make_component("JO Test PT", "JOTPT", "Deduction", amount=200, depends_on_payment_days=0)
		structure = make_salary_structure(
			"Test Offer Take Home Structure",
			"Monthly",
			currency="INR",
			earnings=[
				{
					"salary_component": "JO Test Basic",
					"abbr": "JOTB",
					"amount_based_on_formula": 1,
					"formula": "base * 0.5",
				}
			],
			deductions=[{"salary_component": "JO Test PT", "abbr": "JOTPT", "amount": 200}],
		)
		details = compute_from_base(structure.name, base)

		summaries = summary_rows(details)
		gross = summaries["Gross Pay"]["per_cycle"]
		self.assertAlmostEqual(gross, base * 0.5, places=2)
		self.assertAlmostEqual(summaries[TAKE_HOME]["per_cycle"], gross - 200, places=2)

		self.assertNotIn("JO Test PT", [row["fixed_components"] for row in details["components"]])

	def test_take_home_ignores_deductions_not_included_in_total(self):
		base = 50000
		_make_component("JO Test Basic", "JOTB", "Earning", amount_based_on_formula=1, formula="base * 0.5")
		_make_component(
			"JO Test Memo Deduction",
			"JOTMD",
			"Deduction",
			amount=500,
			depends_on_payment_days=0,
			do_not_include_in_total=1,
		)
		structure = make_salary_structure(
			"Test Offer Memo Deduction Structure",
			"Monthly",
			currency="INR",
			earnings=[
				{
					"salary_component": "JO Test Basic",
					"abbr": "JOTB",
					"amount_based_on_formula": 1,
					"formula": "base * 0.5",
				}
			],
			deductions=[
				{
					"salary_component": "JO Test Memo Deduction",
					"abbr": "JOTMD",
					"amount": 500,
					"do_not_include_in_total": 1,
				}
			],
		)
		details = compute_from_base(structure.name, base)

		summaries = summary_rows(details)
		self.assertAlmostEqual(
			summaries[TAKE_HOME]["per_cycle"], summaries["Gross Pay"]["per_cycle"], places=2
		)

	def test_gross_excludes_employer_contributions(self):
		base = 50000
		structure = make_capped_pf_structure("Test Offer Gross Structure")
		details = compute_from_base(structure.name, base)

		self.assertAlmostEqual(details["gross"], base * 0.5, places=2)

		employer_yearly = 1800 * 12
		self.assertAlmostEqual(details["ctc"] - details["gross"] * 12, employer_yearly, places=2)

	def test_gross_is_set_on_save_without_the_form(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		base = 50000
		structure = make_capped_pf_structure("Test Offer Gross Save Structure")
		applicant = create_job_applicant(email_id="test_offer_gross@example.com")

		offer = create_job_offer(
			job_applicant=applicant.name,
			salary_structure=structure.name,
			calculate_component_amount_from="Base and Variable",
			base=base,
			currency="INR",
		)
		offer.insert()

		self.assertAlmostEqual(offer.gross, base * 0.5, places=2)

	def test_gross_is_cleared_with_the_rest_of_the_compensation(self):
		base = 50000
		structure = make_salary_structure(
			"Test Offer Gross Clear Structure", "Monthly", base=base, currency="INR"
		)
		offer = make_offer_doc(structure.name, calculate_component_amount_from="Base and Variable", base=base)
		offer.set_compensation()
		self.assertGreater(offer.gross, 0)

		offer.salary_structure = None
		offer.set_compensation()
		self.assertFalse(offer.gross)

	def test_hand_edited_break_up_survives_a_re_save(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		base = 50000
		structure = make_capped_pf_structure("Test Offer Manual Rows Structure")
		applicant = create_job_applicant(email_id="test_offer_manual@example.com")

		offer = create_job_offer(
			job_applicant=applicant.name,
			salary_structure=structure.name,
			calculate_component_amount_from="Base and Variable",
			base=base,
			currency="INR",
		)
		offer.insert()
		self.assertIn("JO Test Basic", [row.fixed_components for row in offer.ctc_breakup])

		offer.append(
			"ctc_breakup",
			{"fixed_components": "Joining Bonus", "per_cycle": 5000, "yearly": 60000, "currency": "INR"},
		)
		offer.ctc_breakup = [row for row in offer.ctc_breakup if row.fixed_components != "JO Test Basic"]
		offer.save()

		labels = [row.fixed_components for row in offer.ctc_breakup]
		self.assertIn("Joining Bonus", labels)
		self.assertNotIn("JO Test Basic", labels)

	def test_renegotiating_the_pay_rebuilds_the_break_up(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		structure = make_capped_pf_structure("Test Offer Renegotiate Structure")
		applicant = create_job_applicant(email_id="test_offer_renegotiate@example.com")

		offer = create_job_offer(
			job_applicant=applicant.name,
			salary_structure=structure.name,
			calculate_component_amount_from="Base and Variable",
			base=50000,
			currency="INR",
		)
		offer.insert()

		offer.append(
			"ctc_breakup",
			{"fixed_components": "Joining Bonus", "per_cycle": 5000, "yearly": 60000, "currency": "INR"},
		)
		offer.base = 60000
		offer.save()

		labels = [row.fixed_components for row in offer.ctc_breakup]
		self.assertNotIn("Joining Bonus", labels)
		self.assertIn("JO Test Basic", labels)
		self.assertAlmostEqual(offer.gross, 30000, places=2)

	def test_yearly_uses_periods_per_year(self):
		base = 50000
		structure = make_salary_structure(
			"Test Offer CTC Weekly Structure", "Weekly", base=base, currency="INR"
		)
		details = compute_from_base(structure.name, base)

		periods = PERIODS_PER_YEAR["Weekly"]
		for row in details["components"]:
			self.assertAlmostEqual(row["yearly"], row["per_cycle"] * periods, places=2)

	def test_breakup_without_employer_contributions(self):
		base = 50000
		structure = make_salary_structure(
			"Test Offer CTC No Employer Structure",
			"Monthly",
			base=base,
			currency="INR",
			deductions=[],
		)
		self.assertFalse(structure.employer_contributions)

		details = compute_from_base(structure.name, base)
		earnings_total = sum(row["yearly"] for row in component_rows(details))

		self.assertAlmostEqual(details["ctc"], earnings_total, places=2)
		self.assertAlmostEqual(summary_rows(details)[TAKE_HOME]["yearly"], details["ctc"], places=2)

	def test_returns_nothing_without_base(self):
		structure = make_salary_structure(
			"Test Offer CTC Empty Structure", "Monthly", base=50000, currency="INR"
		)
		details = compute_from_base(structure.name, 0)

		self.assertEqual(details["components"], [])
		self.assertEqual(details["ctc"], 0)

	def test_solves_base_across_an_employer_contribution_cap(self):
		structure = make_capped_pf_structure("Test Offer Cap Structure")

		details = compute_from_ctc(structure.name, 300000)

		self.assertAlmostEqual(details["base"], 46400, delta=0.05)
		self.assertAlmostEqual(details["ctc"], 300000, delta=1)
		self.assertFalse(details["ctc_adjusted"])

		self.assertAlmostEqual(compute_from_base(structure.name, 44642.86)["ctc"], 289457.16, delta=1)

	def test_mode_switch_is_lossless(self):
		base = 50000
		structure = make_salary_structure(
			"Test Offer Mode Switch Structure", "Monthly", base=base, currency="INR"
		)

		from_base = compute_from_base(structure.name, base)
		from_ctc = compute_from_ctc(structure.name, from_base["ctc"], base=base)

		self.assertAlmostEqual(from_ctc["base"], base, places=2)
		self.assertAlmostEqual(from_ctc["ctc"], from_base["ctc"], places=2)
		self.assertFalse(from_ctc["ctc_adjusted"])

	def test_unreachable_ctc_snaps_to_the_achievable_figure(self):
		structure = make_stepped_structure("Test Offer Stepped Structure")

		details = compute_from_ctc(structure.name, 300500)

		self.assertTrue(details["ctc_adjusted"])
		self.assertAlmostEqual(details["ctc"], 312000, delta=1)
		self.assertNotAlmostEqual(details["ctc"], 300500, delta=1)

	def test_ctc_below_a_capped_probe_range_is_still_solved(self):
		formula = "min(base * 3, 60000)"
		_make_component("JO Test Capped", "JOTC", "Earning", amount_based_on_formula=1, formula=formula)
		structure = make_salary_structure(
			"Test Offer Capped Structure",
			"Monthly",
			currency="INR",
			earnings=[
				{
					"salary_component": "JO Test Capped",
					"abbr": "JOTC",
					"amount_based_on_formula": 1,
					"formula": formula,
				}
			],
			deductions=[],
		)

		details = compute_from_ctc(structure.name, 540000)

		self.assertFalse(details["ctc_adjusted"])
		self.assertEqual(details["ctc"], 540000)
		self.assertEqual(details["base"], 15000)

	def test_base_independent_structure_does_not_divide_by_zero(self):
		_make_component("JO Test Flat", "JOTF", "Earning")
		structure = make_salary_structure(
			"Test Offer Flat Structure",
			"Monthly",
			currency="INR",
			earnings=[{"salary_component": "JO Test Flat", "abbr": "JOTF", "amount": 10000}],
			deductions=[],
		)

		details = compute_from_ctc(structure.name, 500000)

		self.assertTrue(details["ctc_adjusted"])
		self.assertAlmostEqual(details["ctc"], 120000, delta=1)

	def test_regional_config_is_carried_onto_the_prospective_assignment(self):
		make_shared_custom_field("test_epf_applicable")
		self.addCleanup(remove_shared_custom_field, "test_epf_applicable")

		offer = make_offer_doc("Irrelevant For This Test", test_epf_applicable=1, ctc=999)
		assignment = frappe.new_doc("Salary Structure Assignment")

		copy_regional_config(offer, assignment)

		self.assertEqual(assignment.get("test_epf_applicable"), 1)
		self.assertFalse(assignment.ctc)

	def test_regional_config_ignores_fields_the_offer_does_not_have(self):
		make_shared_custom_field("test_assignment_only_flag", on_job_offer=False)
		self.addCleanup(remove_shared_custom_field, "test_assignment_only_flag")

		assignment = frappe.new_doc("Salary Structure Assignment")
		assignment.test_assignment_only_flag = 1

		copy_regional_config(make_offer_doc("Irrelevant For This Test"), assignment)

		self.assertEqual(assignment.get("test_assignment_only_flag"), 1)

	def test_offer_without_a_salary_structure_asks_for_no_compensation(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		applicant = create_job_applicant(email_id="test_offer_no_structure@example.com")

		offer = frappe.new_doc("Job Offer")
		offer.update(
			{
				"job_applicant": applicant.name,
				"offer_date": nowdate(),
				"designation": "Researcher",
				"company": "_Test Company",
			}
		)

		self.assertFalse(offer.calculate_component_amount_from)
		self.assertFalse(offer.base)

		offer.insert()

		self.assertFalse(offer.ctc)
		self.assertFalse(offer.ctc_breakup)

		offer.calculate_component_amount_from = "Base and Variable"
		offer.save()

		self.assertFalse(offer.base)
		self.assertFalse(offer.ctc_breakup)

	def test_compensation_is_set_on_save_without_the_form(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		base = 50000
		structure = make_salary_structure("Test Offer Save Structure", "Monthly", base=base, currency="INR")
		applicant = create_job_applicant(email_id="test_offer_save@example.com")

		offer = create_job_offer(
			job_applicant=applicant.name,
			salary_structure=structure.name,
			calculate_component_amount_from="Base and Variable",
			base=base,
			currency="INR",
		)
		offer.insert()

		self.assertTrue(offer.ctc_breakup)
		self.assertGreater(offer.ctc, 0)
		components = [row for row in offer.ctc_breakup if not row.is_summary]
		self.assertAlmostEqual(sum(row.yearly for row in components), offer.ctc, places=2)
		self.assertEqual(
			[row.fixed_components for row in offer.ctc_breakup if row.is_summary],
			["Gross Pay", "Total Cost to Company (CTC)", TAKE_HOME],
		)

	def test_leave_allocations_follow_the_leave_policy(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		policy = make_leave_policy("Test Offer Leave Policy", [("_Test Leave Type", 15)])
		applicant = create_job_applicant(email_id="test_offer_leave@example.com")

		offer = create_job_offer(job_applicant=applicant.name, leave_policy=policy.name)
		offer.insert()

		self.assertEqual(
			[(row.leave_type, row.annual_allocation) for row in offer.leave_allocations],
			[("_Test Leave Type", 15)],
		)

		offer.leave_policy = None
		offer.save()
		self.assertFalse(offer.leave_allocations)

	def test_leave_allocations_skip_leave_without_pay(self):
		if not frappe.db.exists("Leave Type", "_Test Offer LWP"):
			frappe.get_doc(
				{"doctype": "Leave Type", "leave_type_name": "_Test Offer LWP", "is_lwp": 1}
			).insert()
		policy = make_leave_policy(
			"Test Offer LWP Policy", [("_Test Leave Type", 15), ("_Test Offer LWP", 10)]
		)

		self.assertEqual(
			[(row.leave_type, row.annual_allocation) for row in get_leave_allocations(policy.name)],
			[("_Test Leave Type", 15)],
		)

	def test_weekly_off_reads_the_days_not_the_holiday_list_field(self):
		holiday_list = make_holiday_list("Test Offer Weekend List", weekly_offs=["Saturday", "Sunday"])
		frappe.db.set_value("Holiday List", holiday_list, "weekly_off", "")

		summary = get_holiday_summary(holiday_list)

		self.assertEqual(summary["weekly_off_days"], "Saturday, Sunday")

	def test_public_holidays_exclude_weekly_offs(self):
		holiday_list = make_holiday_list("Test Offer Public List", weekly_offs=["Sunday"], public_holidays=3)

		summary = get_holiday_summary(holiday_list)

		self.assertEqual(summary["total_public_holidays"], 3)
		self.assertEqual(summary["weekly_off_days"], "Sunday")

	def test_holiday_summary_is_set_on_save_without_the_form(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		holiday_list = make_holiday_list("Test Offer Saved List", weekly_offs=["Sunday"], public_holidays=2)
		applicant = create_job_applicant(email_id="test_offer_holidays@example.com")

		offer = create_job_offer(job_applicant=applicant.name, holiday_list=holiday_list)
		offer.insert()

		self.assertEqual(offer.weekly_off_days, "Sunday")
		self.assertEqual(offer.total_public_holidays, 2)

	def test_hand_edited_holiday_summary_survives_a_re_save(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		holiday_list = make_holiday_list(
			"Test Offer Manual Summary", weekly_offs=["Sunday"], public_holidays=2
		)
		applicant = create_job_applicant(email_id="test_offer_manual_summary@example.com")

		offer = create_job_offer(job_applicant=applicant.name, holiday_list=holiday_list)
		offer.insert()
		self.assertEqual(offer.weekly_off_days, "Sunday")

		offer.weekly_off_days = "Sunday, alternate Saturday"
		offer.total_public_holidays = 12
		offer.save()

		self.assertEqual(offer.weekly_off_days, "Sunday, alternate Saturday")
		self.assertEqual(offer.total_public_holidays, 12)

	def test_changing_the_holiday_list_replaces_a_hand_edited_summary(self):
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)
		holiday_list = make_holiday_list("Test Offer Summary One", weekly_offs=["Sunday"], public_holidays=2)
		applicant = create_job_applicant(email_id="test_offer_summary_swap@example.com")

		offer = create_job_offer(job_applicant=applicant.name, holiday_list=holiday_list)
		offer.insert()

		offer.weekly_off_days = "Whatever the HR manager typed"
		offer.holiday_list = make_holiday_list(
			"Test Offer Summary Two", weekly_offs=["Saturday", "Sunday"], public_holidays=3
		)
		offer.save()

		self.assertEqual(offer.weekly_off_days, "Saturday, Sunday")
		self.assertEqual(offer.total_public_holidays, 3)

	def test_offer_without_a_holiday_list_or_policy_says_nothing(self):
		self.assertEqual(get_leave_allocations(None), [])
		self.assertEqual(get_holiday_summary(None), {"weekly_off_days": "", "total_public_holidays": 0})


def component_rows(details):
	return [row for row in details["components"] if not row["is_summary"]]


def summary_rows(details):
	return {row["fixed_components"]: row for row in details["components"] if row["is_summary"]}


def make_shared_custom_field(fieldname, on_job_offer=True):
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	definition = {"fieldname": fieldname, "fieldtype": "Check", "label": "Test Statutory Flag"}
	fields = {"Salary Structure Assignment": [{**definition, "insert_after": "base"}]}
	if on_job_offer:
		fields["Job Offer"] = [{**definition, "insert_after": "ctc"}]

	create_custom_fields(fields)
	for doctype in fields:
		frappe.clear_cache(doctype=doctype)


def remove_shared_custom_field(fieldname):
	for doctype in ("Job Offer", "Salary Structure Assignment"):
		frappe.delete_doc_if_exists("Custom Field", f"{doctype}-{fieldname}")
		frappe.clear_cache(doctype=doctype)


def make_offer_doc(salary_structure, **values):
	return frappe.get_doc(
		{
			"doctype": "Job Offer",
			"company": "_Test Company",
			"salary_structure": salary_structure,
			"currency": "INR",
			**values,
		}
	)


def compute_from_base(salary_structure, base):
	return compute_compensation(
		make_offer_doc(salary_structure, calculate_component_amount_from="Base and Variable", base=base)
	)


def compute_from_ctc(salary_structure, ctc, base=None):
	return compute_compensation(
		make_offer_doc(salary_structure, calculate_component_amount_from="CTC", base=base, ctc=ctc)
	)


def make_capped_pf_structure(name):
	_make_component("JO Test Basic", "JOTB", "Earning", amount_based_on_formula=1, formula="base * 0.5")
	_make_component(
		"JO Test Employer PF",
		"JOTEPF",
		"Employer Contribution",
		amount_based_on_formula=1,
		formula="min(JOTB, 15000) * 0.12",
		depends_on_payment_days=0,
	)

	return make_salary_structure(
		name,
		"Monthly",
		currency="INR",
		earnings=[
			{
				"salary_component": "JO Test Basic",
				"abbr": "JOTB",
				"amount_based_on_formula": 1,
				"formula": "base * 0.5",
			}
		],
		deductions=[],
		other_details={
			"employer_contributions": [
				{
					"salary_component": "JO Test Employer PF",
					"abbr": "JOTEPF",
					"amount_based_on_formula": 1,
					"formula": "min(JOTB, 15000) * 0.12",
					"depends_on_payment_days": 0,
				}
			]
		},
	)


def make_stepped_structure(name):
	formula = "round(base / 1000) * 1000"
	_make_component("JO Test Stepped", "JOTS", "Earning", amount_based_on_formula=1, formula=formula)

	return make_salary_structure(
		name,
		"Monthly",
		currency="INR",
		earnings=[
			{
				"salary_component": "JO Test Stepped",
				"abbr": "JOTS",
				"amount_based_on_formula": 1,
				"formula": formula,
			}
		],
		deductions=[],
	)


def add_offer_email(job_offer, sent_or_received, recipients=None):
	return frappe.get_doc(
		{
			"doctype": "Communication",
			"communication_type": "Communication",
			"communication_medium": "Email",
			"sent_or_received": sent_or_received,
			"recipients": recipients or job_offer.applicant_email,
			"subject": "Offer of Employment",
			"content": "Please find attached your offer letter.",
			"reference_doctype": "Job Offer",
			"reference_name": job_offer.name,
		}
	).insert(ignore_permissions=True)


class TestJobOfferResponseLink(HRMSTestSuite):
	def setUp(self):
		super().setUp()
		create_designation(designation_name="Researcher")
		frappe.db.set_single_value("HR Settings", "check_vacancies", 0)

	def make_sent_offer(self, key: str, **kwargs):
		applicant = create_job_applicant(
			applicant_name="Priya Nair", email_id=f"offer_link_{key}@example.com", status="Shortlisted"
		)
		offer = create_job_offer(job_applicant=applicant.name, status="Awaiting Response", **kwargs)
		offer.submit()
		return offer

	def get_key(self, offer) -> str:
		return parse_qs(urlparse(get_offer_response_url(offer.name)).query)["key"][0]

	def respond_as_guest(self, offer, key, answer):
		with self.set_user("Guest"):
			respond_to_offer(offer.name, key, answer)
			self.assertEqual(frappe.session.user, "Guest")

	def test_link_needs_write_access_and_keeps_its_key(self):
		offer = self.make_sent_offer("access")
		url = get_offer_response_url(offer.name)
		self.assertIn(f"/job_offer_response?offer={offer.name}&key=", url)
		self.assertEqual(get_offer_response_url(offer.name), url)

		make_user("offer_link_employee@example.com", "Employee")
		with self.set_user("offer_link_employee@example.com"):
			self.assertRaises(frappe.PermissionError, get_offer_response_url, offer.name)

	def test_candidate_accepts_from_the_link(self):
		offer = self.make_sent_offer("accept")
		self.respond_as_guest(offer, self.get_key(offer), "Accepted")

		offer.reload()
		self.assertEqual(offer.status, "Accepted")
		self.assertEqual(frappe.db.get_value("Job Applicant", offer.job_applicant, "status"), "Hired")
		self.assertTrue(
			frappe.db.exists(
				"Notification Log",
				{
					"for_user": offer.owner,
					"document_name": offer.name,
					"subject": "Priya Nair accepted the offer from the offer email.",
				},
			)
		)

	def test_offer_owner_is_emailed_the_answer(self):
		offer = self.make_sent_offer("owner_email")
		owner = make_user("offer_owner@example.com")
		offer.db_set("owner", owner)
		self.respond_as_guest(offer, self.get_key(offer), "Accepted")

		email = frappe.get_last_doc(
			"Email Queue", filters={"reference_doctype": "Job Offer", "reference_name": offer.name}
		)
		self.assertEqual([row.recipient for row in email.recipients], [owner])

	def test_candidate_declines_from_the_link(self):
		offer = self.make_sent_offer("decline")
		self.respond_as_guest(offer, self.get_key(offer), "Rejected")

		self.assertEqual(frappe.db.get_value("Job Offer", offer.name, "status"), "Rejected")
		self.assertEqual(
			frappe.db.get_value("Job Applicant", offer.job_applicant, ["status", "rejection_reason"]),
			("Rejected", "Declined offer"),
		)

	def test_link_refuses_a_wrong_key_an_unknown_answer_and_a_second_answer(self):
		offer = self.make_sent_offer("refuse")
		key = self.get_key(offer)

		self.assertRaises(frappe.ValidationError, self.respond_as_guest, offer, "not-the-key", "Accepted")
		self.assertRaises(frappe.ValidationError, self.respond_as_guest, offer, key, "Draft")

		self.respond_as_guest(offer, key, "Accepted")
		self.assertRaises(frappe.ValidationError, self.respond_as_guest, offer, key, "Rejected")
		self.assertEqual(frappe.db.get_value("Job Offer", offer.name, "status"), "Accepted")

	def test_link_refuses_an_offer_past_its_valid_till_date(self):
		offer = self.make_sent_offer("expired", offer_valid_till=add_days(nowdate(), 5))
		key = self.get_key(offer)
		offer.db_set("offer_valid_till", add_days(nowdate(), -1))

		self.assertRaises(frappe.ValidationError, self.respond_as_guest, offer, key, "Accepted")
		self.assertEqual(frappe.db.get_value("Job Offer", offer.name, "status"), "Awaiting Response")

	def get_page(self, offer, key, answer=None):
		context = frappe._dict()
		with self.set_user("Guest"):
			frappe.form_dict.update({"offer": offer.name, "key": key, "answer": answer})
			get_offer_response_context(context)
		return context

	def test_page_shows_nothing_for_a_wrong_key(self):
		offer = self.make_sent_offer("page")

		context = self.get_page(offer, "not-the-key")
		self.assertEqual(context.state, "invalid")
		self.assertNotIn("offer", context)

		context = self.get_page(offer, self.get_key(offer))
		self.assertEqual((context.state, context.offer.company), ("open", offer.company))

	def test_page_shows_nothing_for_a_key_sent_as_a_filter(self):
		offer = self.make_sent_offer("filter")
		self.get_key(offer)

		context = self.get_page(offer, ["is", "set"])
		self.assertEqual(context.state, "invalid")
		self.assertNotIn("offer", context)

		self.assertEqual(self.get_page(offer, self.get_key(offer), ["accept"]).step, "choose")

	def test_page_opens_on_the_answer_of_the_email_button(self):
		offer = self.make_sent_offer("step")
		key = self.get_key(offer)

		self.assertEqual(self.get_page(offer, key, "accept").step, "Accepted")
		self.assertEqual(self.get_page(offer, key, "decline").step, "Rejected")
		self.assertEqual(self.get_page(offer, key).step, "choose")
		self.assertEqual(frappe.db.get_value("Job Offer", offer.name, "status"), "Awaiting Response")

	def test_page_footer_names_frappe_hr_unless_the_site_has_its_own(self):
		offer = self.make_sent_offer("footer")
		self.assertIn(">Frappe HR</a>", self.get_page(offer, "not-the-key").footer_powered)

		context = frappe._dict(footer_powered="Powered by Acme")
		with self.set_user("Guest"):
			frappe.form_dict.update({"offer": offer.name, "key": "not-the-key"})
			get_offer_response_context(context)
		self.assertEqual(context.footer_powered, "Powered by Acme")

	def test_offer_letter_template_carries_the_accept_and_decline_buttons(self):
		create_hiring_email_templates()
		offer = self.make_sent_offer("template")
		email = get_email_template("Offer letter", offer.as_dict())
		for answer in ("accept", "decline"):
			url = get_offer_response_url(offer.name, answer)
			self.assertTrue(url.endswith(f"&answer={answer}"))
			self.assertIn(url, email["message"])


def create_job_offer(**args):
	args = frappe._dict(args)
	if not args.job_applicant and not args.applicant_email:
		args.job_applicant = create_job_applicant().name

	if not frappe.db.exists("Designation", args.designation):
		create_designation(designation_name=args.designation)

	job_offer = frappe.get_doc(
		{
			"doctype": "Job Offer",
			"job_applicant": args.job_applicant,
			"offer_date": args.offer_date or nowdate(),
			"designation": args.designation or "Researcher",
			"status": args.status or "Accepted",
			"company": args.company or "_Test Company",
		}
	)
	job_offer.update(args)
	return job_offer


def create_staffing_plan(**args):
	args = frappe._dict(args)
	make_company()
	frappe.db.set_value("Company", "_Test Company", "is_group", 1)
	if frappe.db.exists("Staffing Plan", args.name or "Test"):
		return
	staffing_plan = frappe.get_doc(
		{
			"doctype": "Staffing Plan",
			"name": args.name or "Test",
			"from_date": args.from_date or nowdate(),
			"to_date": args.to_date or add_days(nowdate(), 10),
			"staffing_details": args.staffing_details
			or [{"designation": "Researcher", "vacancies": 1, "estimated_cost_per_position": 50000}],
			"company": args.company or "_Test Company",
		}
	)
	staffing_plan.insert()
	staffing_plan.submit()
	return staffing_plan


def make_leave_policy(title, allocations):
	if frappe.db.exists("Leave Policy", title):
		frappe.delete_doc("Leave Policy", title, force=True)

	for leave_type, _allocation in allocations:
		if not frappe.db.exists("Leave Type", leave_type):
			frappe.get_doc({"doctype": "Leave Type", "leave_type_name": leave_type}).insert()

	return frappe.get_doc(
		{
			"doctype": "Leave Policy",
			"title": title,
			"leave_policy_details": [
				{"leave_type": leave_type, "annual_allocation": allocation}
				for leave_type, allocation in allocations
			],
		}
	).insert()


def make_holiday_list(name, weekly_offs=None, public_holidays=0):
	if frappe.db.exists("Holiday List", name):
		frappe.delete_doc("Holiday List", name, force=True)

	from_date = getdate("2026-01-01")
	to_date = getdate("2026-12-31")

	holidays = []
	for day_name in weekly_offs or []:
		holidays += [
			{"holiday_date": day, "description": day_name, "weekly_off": 1}
			for day in weekdays_between(day_name, from_date, to_date)
		]

	holidays += [
		{"holiday_date": add_days(from_date, 14 * (index + 1)), "description": f"Holiday {index}"}
		for index in range(public_holidays)
	]

	return (
		frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": name,
				"from_date": from_date,
				"to_date": to_date,
				"holidays": holidays,
			}
		)
		.insert()
		.name
	)


def weekdays_between(day_name, from_date, to_date):
	day = getdate(from_date)
	days = []
	while day <= getdate(to_date):
		if get_weekday(day) == day_name:
			days.append(day)
		day = add_days(day, 1)
	return days
