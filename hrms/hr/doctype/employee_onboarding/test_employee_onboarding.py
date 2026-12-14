# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.desk.form.linked_with import get_linked_docs_to_delete
from frappe.utils import add_days, getdate

from hrms.controllers.employee_boarding_controller import get_onboarding_details
from hrms.hr.doctype.appointment_letter_template.appointment_letter_template import get_default_template
from hrms.hr.doctype.employee_boarding_template.employee_boarding_template import (
	get_standard_activities,
)
from hrms.hr.doctype.employee_onboarding.employee_onboarding import (
	make_appointment_letter,
	make_employee,
	split_full_name,
)
from hrms.hr.doctype.employee_onboarding.onboarding_activities import STANDARD_ACTIVITIES
from hrms.hr.doctype.job_offer.job_offer import make_employee as make_employee_from_job_offer
from hrms.hr.doctype.job_offer.job_offer import make_employee_onboarding
from hrms.hr.doctype.job_offer.test_job_offer import create_job_offer
from hrms.payroll.doctype.salary_slip.test_salary_slip import make_holiday_list
from hrms.tests.utils import HRMSTestSuite


class TestEmployeeOnboarding(HRMSTestSuite):
	def test_split_full_name(self):
		self.assertEqual(split_full_name("Asha"), ("Asha", "", ""))
		self.assertEqual(split_full_name("Asha Rao"), ("Asha", "", "Rao"))
		self.assertEqual(split_full_name("Asha Bhanu Rao"), ("Asha", "Bhanu", "Rao"))
		self.assertEqual(split_full_name("Asha Bhanu Devi Rao"), ("Asha", "Bhanu", "Devi Rao"))
		self.assertEqual(split_full_name(""), ("", "", ""))

	def test_offer_maps_onto_onboarding(self):
		job_offer = get_job_offer(get_job_applicant().name)
		onboarding = make_employee_onboarding(job_offer.name)

		self.assertEqual(onboarding.job_offer, job_offer.name)
		self.assertEqual(onboarding.employee_name, job_offer.applicant_name)
		self.assertEqual(onboarding.company, job_offer.company)
		self.assertEqual(onboarding.date_of_joining, job_offer.date_of_joining)
		self.assertEqual(onboarding.boarding_begins_on, job_offer.date_of_joining)

	def test_template_rows_become_the_checklist(self):
		onboarding = create_employee_onboarding(submit=False)

		names = [row.activity_name for row in onboarding.activities]
		standard = [activity["activity_name"] for activity in STANDARD_ACTIVITIES]
		self.assertEqual(names, [*standard, "Assign ID Card", "Assign a laptop"])
		self.assertFalse([row for row in onboarding.activities if row.completed or row.skipped or row.status])
		self.assertEqual(get_row(onboarding, "Assign Leave Policy").action, "Assign")
		self.assertEqual(
			get_row(onboarding, "Assign Leave Policy").reference_doctype, "Leave Policy Assignment"
		)
		self.assertEqual(get_row(onboarding, "Assign Leave Policy").depends_on_action, "Create Employee")
		self.assertEqual(get_row(onboarding, "Send Appointment Letter").depends_on_action, "Create Employee")
		self.assertEqual(get_row(onboarding, "Assign ID Card").action, "Manual")

	def test_resaving_keeps_the_rows_without_duplicates(self):
		onboarding = create_employee_onboarding(submit=False)
		onboarding.save()

		names = [row.activity_name for row in onboarding.activities]
		self.assertEqual(len(names), len(set(names)))

	def test_due_date_defaults_to_the_offset_from_onboarding_start(self):
		onboarding = create_employee_onboarding(submit=False)

		self.assertEqual(getdate(get_row(onboarding, "Create User Login").due_date), getdate())
		self.assertEqual(getdate(get_row(onboarding, "Assign a laptop").due_date), add_days(getdate(), 1))

	def test_new_template_starts_with_the_standard_activities_once(self):
		template = make_template("_Test Fresh Template", [{"activity_name": "Order a desk"}])

		standard = [activity["activity_name"] for activity in STANDARD_ACTIVITIES]
		self.assertEqual(
			[row.activity_name for row in template.onboarding_activities], [*standard, "Order a desk"]
		)

		self.assertFalse([row for row in template.onboarding_activities if row.disabled])

	def test_deleting_a_standard_activity_brings_it_back_disabled_in_place(self):
		template = make_template("_Test Trimmed Template", [{"activity_name": "Order a desk"}])
		names = [row.activity_name for row in template.onboarding_activities]

		template.onboarding_activities = [
			row for row in template.onboarding_activities if row.action != "Create Employee"
		]
		template.save()

		self.assertEqual([row.activity_name for row in template.onboarding_activities], names)
		self.assertEqual(
			[row.activity_name for row in template.onboarding_activities if row.disabled], ["Create Employee"]
		)

	def test_a_manual_template_activity_can_be_deleted(self):
		template = make_template("_Test Manual Delete Template", [{"activity_name": "Order a desk"}])

		template.onboarding_activities = [
			row for row in template.onboarding_activities if row.activity_name != "Order a desk"
		]
		template.save()

		self.assertNotIn("Order a desk", [row.activity_name for row in template.onboarding_activities])

	def test_template_prefilled_by_the_form_keeps_one_of_each_standard_activity(self):
		template = make_template("_Test Prefilled Template", get_standard_activities())

		standard = [activity["activity_name"] for activity in STANDARD_ACTIVITIES]
		self.assertEqual([row.activity_name for row in template.onboarding_activities], standard)

	def test_a_standard_activity_removed_before_the_first_save_comes_back_disabled(self):
		activities = [row for row in get_standard_activities() if row["action"] != "Appointment Letter"]
		template = make_template("_Test Prefilled Trimmed Template", activities)

		self.assertTrue(get_row(template, "Send Appointment Letter", "onboarding_activities").disabled)

	def test_upgrade_adds_the_standard_activities_to_old_templates(self):
		from hrms.patches.v16_0.add_standard_activities_to_boarding_templates import execute

		old = make_template("_Test Upgraded Template", [{"activity_name": "Order a desk"}])
		frappe.db.delete("Employee Boarding Activity", {"parent": old.name, "action": ("!=", "Manual")})
		trimmed = make_template("_Test Trimmed Upgrade Template")
		get_row(trimmed, "Send Appointment Letter", "onboarding_activities").disabled = 1
		trimmed.save()

		execute()
		old.reload()
		trimmed.reload()

		standard = [activity["activity_name"] for activity in STANDARD_ACTIVITIES]
		self.assertEqual(
			[row.activity_name for row in old.onboarding_activities], [*standard, "Order a desk"]
		)
		self.assertFalse([row for row in old.onboarding_activities if row.disabled])
		self.assertTrue(get_row(trimmed, "Send Appointment Letter", "onboarding_activities").disabled)

	def test_a_disabled_template_activity_is_not_copied_to_a_new_onboarding(self):
		template = get_test_template()
		get_row(template, "Send Appointment Letter", "onboarding_activities").disabled = 1
		template.save()

		onboarding = create_employee_onboarding(submit=False)
		details = get_onboarding_details(template.name, "onboarding_activities")

		self.assertNotIn("Send Appointment Letter", [row.activity_name for row in onboarding.activities])
		self.assertNotIn("Send Appointment Letter", [row.activity_name for row in details])
		self.assertIn("Create Employee", [row.activity_name for row in details])

	def test_template_rejects_a_duplicate_action(self):
		template = make_template("_Test Duplicate Template")
		template.append(
			"onboarding_activities",
			{
				"activity_name": "Assign Leave Policy again",
				"action": "Assign",
				"reference_doctype": "Leave Policy Assignment",
			},
		)

		with self.assertRaises(frappe.ValidationError):
			template.save()

	def test_new_onboarding_uses_the_newest_matching_template(self):
		make_template("_Test Older Engineer Template", designation="Engineer")
		newest = make_template(
			"_Test Newer Engineer Template", [{"activity_name": "Book a desk"}], designation="Engineer"
		)
		make_template(
			"_Test Other Designation Template", designation=make_designation("_Test Designation Elsewhere")
		)

		onboarding = create_employee_onboarding(submit=False, with_activities=False)

		self.assertEqual(onboarding.employee_boarding_template, newest.name)
		self.assertIn("Book a desk", [row.activity_name for row in onboarding.activities])

	def test_a_blank_template_applies_to_every_onboarding(self):
		blank = make_template("_Test Blank Template")

		onboarding = create_employee_onboarding(submit=False, with_activities=False)

		self.assertEqual(onboarding.employee_boarding_template, blank.name)

	def test_a_template_set_for_another_value_is_never_picked(self):
		make_template("_Test Blank Fallback Template")
		other = make_template("_Test Other Grade Template", employee_grade=make_grade("_Test Other Grade"))

		onboarding = create_employee_onboarding(submit=False, with_activities=False)

		self.assertNotEqual(onboarding.employee_boarding_template, other.name)

	def test_a_template_without_onboarding_activities_is_never_picked(self):
		blank = make_template("_Test Blank Onboarding Template")
		offboarding_only = frappe.new_doc("Employee Boarding Template")
		offboarding_only.title = "_Test Offboarding Only Template"
		offboarding_only.append("offboarding_activities", {"activity_name": "Collect the laptop"})
		offboarding_only.flags.skip_standard_activities = True
		offboarding_only.insert()

		onboarding = create_employee_onboarding(submit=False, with_activities=False)

		self.assertEqual(onboarding.employee_boarding_template, blank.name)

	def test_offboarding_activities_are_manual(self):
		template = make_template("_Test Phase Template")
		template.append(
			"offboarding_activities",
			{"activity_name": "Revoke access", "action": "Assign", "reference_doctype": "Shift Assignment"},
		)
		template.save()

		for row in template.offboarding_activities:
			self.assertEqual((row.action, row.reference_doctype), ("Manual", None))

	def test_offer_defaults_come_from_the_job_offer(self):
		onboarding = create_employee_onboarding(submit=False)
		offer_holiday_list = frappe.db.get_value("Job Offer", onboarding.job_offer, "holiday_list")

		defaults = onboarding.get_offer_defaults()
		self.assertEqual(
			defaults["Holiday List Assignment"], {"fieldname": "holiday_list", "value": offer_holiday_list}
		)
		self.assertNotIn("Shift Assignment", defaults)

	def test_boarding_status_is_pending_until_submit_and_then_follows_the_work(self):
		onboarding = create_employee_onboarding(submit=False)
		onboarding.skip_activity(get_row(onboarding, "Assign Shift Type").name)
		onboarding.reload()
		self.assertEqual(onboarding.boarding_status, "Pending")

		onboarding.submit()
		self.assertEqual(onboarding.boarding_status, "In Process")

		for row in onboarding.activities:
			if not (row.completed or row.skipped):
				onboarding.skip_activity(row.name)
		onboarding.reload()
		self.assertEqual(onboarding.boarding_status, "Completed")

		onboarding.unskip_activity(get_row(onboarding, "Assign Shift Type").name)
		onboarding.reload()
		self.assertEqual(onboarding.boarding_status, "In Process")

	def test_deleting_the_user_keeps_the_onboarding_and_reopens_create_user(self):
		onboarding = create_employee_onboarding(submit=True)
		onboarding.db_set("company_email", "asha.unlink@example.com")
		onboarding.reload()
		onboarding.create_user()
		user = onboarding.user
		onboarding.reload()
		self.assertTrue(get_row(onboarding, "Create User Login").completed)
		blockers = get_linked_docs_to_delete("User", user)["docs"]
		self.assertNotIn("Employee Onboarding", [doc["doctype"] for doc in blockers])

		frappe.delete_doc("User", user)

		onboarding.reload()
		self.assertFalse(frappe.db.exists("User", user))
		self.assertIsNone(onboarding.user)
		self.assertFalse(get_row(onboarding, "Create User Login").completed)

	def test_renaming_the_user_keeps_the_onboarding_on_it(self):
		onboarding = create_employee_onboarding(submit=True)
		onboarding.db_set("company_email", "asha.rename@example.com")
		onboarding.reload()
		onboarding.create_user()
		user = onboarding.user

		frappe.rename_doc("User", user, "asha.renamed@example.com", force=True)

		onboarding.reload()
		self.assertEqual(onboarding.user, "asha.renamed@example.com")
		self.assertTrue(get_row(onboarding, "Create User Login").completed)

	def test_renaming_the_user_keeps_the_employee_request_on_it(self):
		onboarding = create_employee_onboarding(submit=True)
		onboarding.create_user("Personal Email", personal_email="asha.request@example.com")
		user = onboarding.user

		frappe.rename_doc("User", user, "asha.request.renamed@example.com", force=True)

		self.assertEqual(
			frappe.db.get_value("Employee Request", {"employee_onboarding": onboarding.name}, "user"),
			"asha.request.renamed@example.com",
		)

	def test_create_user_uses_the_selected_email(self):
		onboarding = create_employee_onboarding(submit=True)
		onboarding.db_set("company_email", "asha.company@example.com")
		onboarding.db_set("personal_email", "asha.personal@example.com")
		onboarding.reload()

		outcome = onboarding.create_user("Personal Email")
		user = onboarding.user
		self.assertEqual(outcome, "preboarding")

		self.assertEqual(user, "asha.personal@example.com")
		self.assertEqual(onboarding.user, user)
		self.assertEqual(frappe.db.get_value("User", user, "first_name"), "Test")

	def test_create_user_stores_the_email_typed_in_the_dialog(self):
		onboarding = create_employee_onboarding(submit=True)
		self.assertRaises(
			frappe.InvalidEmailAddressError,
			onboarding.create_user,
			"Company Email",
			company_email="not-an-email",
		)

		onboarding.create_user("Personal Email", personal_email=" asha.typed@example.com ")
		user = onboarding.user

		self.assertEqual(user, "asha.typed@example.com")
		self.assertEqual(frappe.db.get_value("Employee Onboarding", onboarding.name, "personal_email"), user)

	def test_a_user_created_after_the_employee_is_linked_to_it_without_preboarding(self):
		onboarding = create_employee_onboarding(submit=True)
		employee = create_onboarding_employee(onboarding)
		onboarding.reload()
		frappe.db.delete("Email Queue")

		outcome = onboarding.create_user("Personal Email", personal_email="asha.late@example.com")
		user = onboarding.user
		self.assertEqual(outcome, "welcome")

		frappe.clear_cache(user=user)
		self.assertEqual(frappe.db.get_value("Employee", employee, "user_id"), user)
		self.assertIn("Employee Self Service", frappe.get_roles(user))
		self.assertNotIn("Preboarding Candidate", frappe.get_roles(user))
		self.assertFalse(frappe.db.exists("Employee Request", {"employee_onboarding": onboarding.name}))
		self.assertFalse(
			frappe.db.exists(
				"Email Queue", {"reference_doctype": onboarding.doctype, "reference_name": onboarding.name}
			)
		)
		self.assertEqual(frappe.db.count("Email Queue"), 1)

	def test_an_employee_made_from_the_job_offer_after_the_user_is_linked_to_it(self):
		onboarding = create_employee_onboarding(submit=True)
		onboarding.create_user("Personal Email", personal_email="asha.offer@example.com")
		user = onboarding.user

		employee = make_employee_from_job_offer(onboarding.job_offer)
		employee.update({"gender": "Female", "date_of_birth": "1990-05-08", "date_of_joining": getdate()})
		employee.insert()

		frappe.clear_cache(user=user)
		self.assertEqual(frappe.db.get_value("Employee", employee.name, "user_id"), user)
		self.assertEqual(
			frappe.db.get_value("Employee Onboarding", onboarding.name, "employee"), employee.name
		)
		self.assertIn("Employee", frappe.get_roles(user))
		self.assertIn("Employee Self Service", frappe.get_roles(user))
		self.assertNotIn("Preboarding Candidate", frappe.get_roles(user))

	def test_an_hr_manager_cannot_link_an_admin_user_by_creating_it_before_the_employee(self):
		admin = get_test_user("asha.admin@example.com")
		frappe.get_doc("User", admin).add_roles("System Manager")
		hr_manager = get_test_user("hr.manager.link@example.com")
		frappe.get_doc("User", hr_manager).add_roles("HR Manager")
		onboarding = create_employee_onboarding(submit=True)

		frappe.set_user(hr_manager)
		self.addCleanup(frappe.set_user, "Administrator")
		onboarding.reload()
		onboarding.create_user("Personal Email", personal_email=admin)
		employee = make_employee_from_job_offer(onboarding.job_offer)
		employee.update({"gender": "Female", "date_of_birth": "1990-05-08", "date_of_joining": getdate()})

		self.assertRaises(frappe.PermissionError, employee.insert)

	def test_a_disabled_login_created_before_the_employee_is_enabled_with_it(self):
		user = get_test_user("asha.rehire@example.com")
		frappe.db.set_value("User", user, "enabled", 0)
		onboarding = create_employee_onboarding(submit=True)
		onboarding.create_user("Personal Email", personal_email=user)

		employee = make_employee_from_job_offer(onboarding.job_offer)
		employee.update({"gender": "Female", "date_of_birth": "1990-05-08", "date_of_joining": getdate()})
		employee.insert()

		self.assertEqual(frappe.db.get_value("Employee", employee.name, "user_id"), user)
		self.assertTrue(frappe.db.get_value("User", user, "enabled"))

	def test_an_employee_set_to_create_its_own_login_takes_the_candidate_login(self):
		onboarding = create_employee_onboarding(submit=True)
		onboarding.create_user("Personal Email", personal_email="asha.candidate.login@example.com")

		employee = make_employee_from_job_offer(onboarding.job_offer)
		employee.update(
			{
				"gender": "Female",
				"date_of_birth": "1990-05-08",
				"date_of_joining": getdate(),
				"company_email": "asha.company.login@example.com",
				"create_user_automatically": 1,
			}
		)
		employee.insert()

		self.assertEqual(frappe.db.get_value("Employee", employee.name, "user_id"), onboarding.user)
		self.assertFalse(frappe.db.exists("User", "asha.company.login@example.com"))

	def test_create_user_adopts_the_user_already_on_the_employee(self):
		onboarding = create_employee_onboarding(submit=True)
		employee = frappe.get_doc("Employee", create_onboarding_employee(onboarding))
		employee.user_id = get_test_user("asha.existing@example.com")
		employee.save()
		onboarding.reload()
		frappe.db.delete("Email Queue")

		outcome = onboarding.create_user("Personal Email", personal_email="asha.another@example.com")
		user = onboarding.user
		self.assertEqual(outcome, "adopted")

		frappe.clear_cache(user=user)
		self.assertEqual(user, "asha.existing@example.com")
		self.assertEqual(frappe.db.get_value("Employee Onboarding", onboarding.name, "user"), user)
		self.assertFalse(frappe.db.exists("User", "asha.another@example.com"))
		self.assertIn("Employee Self Service", frappe.get_roles(user))
		self.assertEqual(frappe.db.count("Email Queue"), 0)

	def test_self_service_role_is_granted_with_the_employee(self):
		onboarding = create_employee_onboarding(submit=True)
		onboarding.db_set("company_email", "asha.ess@example.com")

		onboarding.create_user("Company Email")
		user = onboarding.user
		self.assertNotIn("Employee Self Service", frappe.get_roles(user))

		onboarding.reload()
		create_onboarding_employee(onboarding)

		frappe.clear_cache(user=user)
		self.assertIn("Employee Self Service", frappe.get_roles(user))

	def test_role_profiles_replace_the_roles_and_complete_the_step(self):
		onboarding, user = start_onboarding_with_employee("asha.profiles@example.com")
		profile = make_role_profile("_Test Onboarding Profile", ["Employee Self Service", "Projects User"])

		onboarding.set_user_roles("Role Profiles", role_profiles=[profile])

		onboarding.reload()
		self.assertTrue(get_row(onboarding, "Set Roles and Permissions").completed)
		self.assertEqual([row.role_profile for row in frappe.get_doc("User", user).role_profiles], [profile])
		self.assertNotIn("Employee", get_user_roles(user))
		self.assertIn("Projects User", get_user_roles(user))

	def test_the_role_grid_sets_the_checked_roles(self):
		onboarding, user = start_onboarding_with_employee("asha.roles@example.com")
		frappe.get_doc("User", user).add_roles("Projects Manager")

		onboarding.set_user_roles("Roles", roles=["Employee", "Employee Self Service", "Projects User"])

		onboarding.reload()
		self.assertTrue(get_row(onboarding, "Set Roles and Permissions").completed)
		roles = set(get_user_roles(user))
		self.assertTrue({"Projects User", "Employee", "Employee Self Service"} <= roles)
		self.assertNotIn("Projects Manager", roles)

	def test_allowed_modules_block_every_other_module(self):
		onboarding, user = start_onboarding_with_employee("asha.modules@example.com")

		onboarding.set_user_roles(modules=["HR", "Setup"])

		blocked = [row.module for row in frappe.get_doc("User", user).block_modules]
		self.assertNotIn("HR", blocked)
		self.assertNotIn("Setup", blocked)
		self.assertIn("Accounts", blocked)

	def test_keeping_the_current_roles_completes_the_step(self):
		onboarding, user = start_onboarding_with_employee("asha.keep@example.com")
		roles = get_user_roles(user)

		onboarding.set_user_roles()

		onboarding.reload()
		self.assertTrue(get_row(onboarding, "Set Roles and Permissions").completed)
		self.assertEqual(get_user_roles(user), roles)

	def test_a_role_given_on_the_user_completes_the_step(self):
		onboarding, user = start_onboarding_with_employee("asha.direct@example.com")
		self.assertFalse(get_row(onboarding, "Set Roles and Permissions").completed)

		frappe.get_doc("User", user).add_roles("Projects User")
		onboarding.reload()
		onboarding.sync_activities()

		onboarding.reload()
		self.assertTrue(get_row(onboarding, "Set Roles and Permissions").completed)

	def test_roles_wait_for_the_employee(self):
		onboarding = create_employee_onboarding(submit=True)
		onboarding.db_set("company_email", "asha.noemp@example.com")
		onboarding.create_user("Company Email")

		onboarding.reload()
		self.assertRaises(frappe.ValidationError, onboarding.set_user_roles, "Roles", roles=["Projects User"])

	def test_only_a_user_manager_can_set_roles(self):
		onboarding, _user = start_onboarding_with_employee("asha.perm@example.com")
		hr_manager = get_test_user("hr.manager.roles@example.com")
		frappe.get_doc("User", hr_manager).add_roles("HR Manager")

		frappe.set_user(hr_manager)
		self.addCleanup(frappe.set_user, "Administrator")
		onboarding.reload()
		self.assertTrue(onboarding.has_permission("write"))
		self.assertRaises(
			frappe.PermissionError, onboarding.set_user_roles, "Roles", roles=["System Manager"]
		)

	def test_submitting_starts_the_activities_without_finishing_them(self):
		onboarding = create_employee_onboarding(submit=False)

		onboarding.submit()

		self.assertFalse(get_row(onboarding, "Assign ID Card").completed)
		self.assertFalse(get_row(onboarding, "Create Employee").skipped)

	def test_activities_wait_for_submit(self):
		onboarding = create_employee_onboarding(submit=False)
		onboarding.db_set("company_email", "asha.draft@example.com")
		onboarding.reload()
		manual = get_row(onboarding, "Assign ID Card")

		self.assertRaises(frappe.ValidationError, onboarding.complete_activity, manual.name)
		self.assertRaises(frappe.ValidationError, onboarding.set_activity_progress, manual.name, "Stuck")
		self.assertRaises(frappe.ValidationError, onboarding.create_user)
		self.assertRaises(frappe.ValidationError, make_employee, onboarding.name)

	def test_employee_is_created_from_the_onboarding(self):
		onboarding = create_employee_onboarding(submit=True)
		frappe.get_doc({"doctype": "Employment Type", "employee_type_name": "_Test Employment Type"}).insert(
			ignore_if_duplicate=True
		)
		frappe.db.set_value("Job Offer", onboarding.job_offer, "employment_type", "_Test Employment Type")

		employee = map_employee(onboarding)
		employee.insert()

		self.assertEqual(employee.employment_type, "_Test Employment Type")
		self.assertEqual(employee.employee_name, "Test Engineer")
		self.assertEqual(employee.first_name, "Test")
		self.assertEqual(employee.last_name, "Engineer")
		self.assertEqual(employee.job_offer, onboarding.job_offer)

	def test_employee_waits_for_the_activities_required_before_it(self):
		onboarding = create_onboarding_requiring("Assign ID Card")

		self.assertRaises(frappe.ValidationError, map_employee(onboarding).insert)

		onboarding.complete_activity(get_row(onboarding, "Assign ID Card").name)
		self.assertTrue(map_employee(onboarding).insert().name)

	def test_a_skipped_required_activity_lets_the_employee_be_created(self):
		onboarding = create_onboarding_requiring("Assign ID Card")

		onboarding.skip_activity(get_row(onboarding, "Assign ID Card").name)
		self.assertTrue(map_employee(onboarding).insert().name)

	def test_rows_are_locked_until_the_activities_they_need_are_done(self):
		onboarding = create_onboarding_requiring("Assign ID Card")
		onboarding.onload()
		reasons = onboarding.get_onload("lock_reasons")

		self.assertEqual(reasons[get_row(onboarding, "Create Employee").name], ["Assign ID Card"])
		self.assertEqual(reasons[get_row(onboarding, "Assign Leave Policy").name], ["Create Employee"])
		self.assertNotIn(get_row(onboarding, "Assign ID Card").name, reasons)

		onboarding.skip_activity(get_row(onboarding, "Assign ID Card").name)

		self.assertNotIn(get_row(onboarding, "Create Employee").name, onboarding.get_onload("lock_reasons"))

	def test_set_roles_is_locked_until_the_user_and_the_employee_exist(self):
		onboarding = create_employee_onboarding(submit=True)
		row = get_row(onboarding, "Set Roles and Permissions").name

		self.assertEqual(onboarding.get_lock_reasons()[row], ["Create User Login", "Create Employee"])

		create_onboarding_employee(onboarding)
		onboarding.reload()
		self.assertEqual(onboarding.get_lock_reasons()[row], ["Create User Login"])

		onboarding.create_user("Personal Email", personal_email="asha.locked@example.com")
		onboarding.reload()
		self.assertNotIn(row, onboarding.get_lock_reasons())

	def test_an_activity_needing_the_employee_cannot_be_required_for_it(self):
		for activity in ("Create Employee", "Assign Leave Policy"):
			template = get_test_template()
			get_row(template, activity, "onboarding_activities").required_for_employee_creation = 1
			self.assertRaises(frappe.ValidationError, template.save)

		onboarding = create_employee_onboarding(submit=False)
		get_row(onboarding, "Send Appointment Letter").required_for_employee_creation = 1
		self.assertRaises(frappe.ValidationError, onboarding.save)

	def test_an_employee_from_another_job_offer_is_not_linked(self):
		onboarding = create_employee_onboarding(submit=True)
		employee = map_employee(onboarding)
		employee.job_offer = None
		employee.job_applicant = None
		employee.insert()

		self.assertIsNone(frappe.db.get_value("Employee Onboarding", onboarding.name, "employee"))

	def test_activity_added_on_the_onboarding_is_a_flagged_manual_row(self):
		onboarding = create_employee_onboarding(submit=False)
		onboarding.add_activity("Order a desk")

		onboarding.reload()
		row = get_row(onboarding, "Order a desk")
		self.assertEqual((row.action, row.added_on_onboarding), ("Manual", 1))
		self.assertEqual(getdate(row.due_date), getdate(onboarding.boarding_begins_on))

	def test_a_new_activity_name_is_tidied_and_must_be_new_and_short(self):
		onboarding = create_employee_onboarding(submit=False)
		onboarding.add_activity("  Order   a desk ")
		onboarding.reload()

		self.assertTrue(get_row(onboarding, "Order a desk"))
		for name in ("order A DESK", "   ", "x" * 141):
			self.assertRaises(frappe.ValidationError, onboarding.add_activity, name)

	def test_a_row_write_stops_an_open_form_from_saving_over_it(self):
		onboarding = create_employee_onboarding(submit=False)
		open_form = frappe.get_doc("Employee Onboarding", onboarding.name)

		onboarding.assign_activity(get_row(onboarding, "Assign ID Card").name, "Administrator")

		open_form.boarding_begins_on = add_days(open_form.boarding_begins_on, 1)
		self.assertRaises(frappe.TimestampMismatchError, open_form.save)

	def test_only_activities_added_on_the_onboarding_can_be_removed(self):
		onboarding = create_employee_onboarding(submit=False)
		onboarding.add_activity("Order a desk")
		onboarding.reload()

		onboarding.remove_activity(get_row(onboarding, "Order a desk").name)
		onboarding.reload()
		self.assertNotIn("Order a desk", [row.activity_name for row in onboarding.activities])
		self.assertEqual(
			[row.idx for row in onboarding.activities], list(range(1, len(onboarding.activities) + 1))
		)

		template_row = get_row(onboarding, "Assign ID Card")
		self.assertRaises(frappe.ValidationError, onboarding.remove_activity, template_row.name)

	def test_removing_a_row_renumbers_the_rows_below_it(self):
		onboarding = create_employee_onboarding(submit=False)
		onboarding.add_activity("Order a desk")
		onboarding.add_activity("Book a parking spot")
		onboarding.reload()

		onboarding.remove_activity(get_row(onboarding, "Order a desk").name)
		onboarding.reload()

		self.assertEqual(
			[row.idx for row in onboarding.activities], list(range(1, len(onboarding.activities) + 1))
		)
		self.assertEqual(onboarding.activities[-1].activity_name, "Book a parking spot")

	def test_activities_can_be_reordered(self):
		onboarding = create_employee_onboarding(submit=False)
		names = [row.name for row in onboarding.activities]
		reordered = [names[-1], *names[:-1]]

		onboarding.reorder_activities(reordered)

		onboarding.reload()
		self.assertEqual([row.name for row in onboarding.activities], reordered)
		self.assertEqual([row.idx for row in onboarding.activities], list(range(1, len(names) + 1)))

	def test_reordering_needs_every_activity_once(self):
		onboarding = create_employee_onboarding(submit=False)
		names = [row.name for row in onboarding.activities]

		self.assertRaises(frappe.ValidationError, onboarding.reorder_activities, names[1:])
		self.assertRaises(frappe.ValidationError, onboarding.reorder_activities, [names[0], *names])

	def test_the_plan_is_frozen_once_submitted(self):
		onboarding = create_employee_onboarding(submit=False)
		onboarding.add_activity("Order a desk")
		onboarding.reload()
		onboarding.submit()
		row = get_row(onboarding, "Assign ID Card")

		self.assertRaises(frappe.ValidationError, onboarding.add_activity, "Order a chair")
		self.assertRaises(
			frappe.ValidationError, onboarding.remove_activity, get_row(onboarding, "Order a desk").name
		)
		names = [row.name for row in onboarding.activities]
		self.assertRaises(frappe.ValidationError, onboarding.reorder_activities, names[::-1])
		self.assertRaises(
			frappe.ValidationError, onboarding.set_activity_due_date, row.name, str(add_days(getdate(), 5))
		)

	def test_deleting_a_sent_appointment_letter_reopens_its_row(self):
		onboarding = create_employee_onboarding(submit=False)
		letter = create_appointment_letter(onboarding)
		onboarding.db_set("appointment_letter_sent_on", frappe.utils.now_datetime())
		onboarding.save_activity_states()
		self.assertTrue(get_row(onboarding, "Send Appointment Letter").completed)

		self.assertEqual(get_linked_docs_to_delete("Appointment Letter", letter.name)["docs"], [])
		letter.delete()

		onboarding.reload()
		self.assertIsNone(onboarding.appointment_letter_sent_on)
		self.assertFalse(get_row(onboarding, "Send Appointment Letter").completed)

	def test_deleting_an_onboarding_offers_its_appointment_letter(self):
		onboarding = create_employee_onboarding(submit=False)
		letter = create_appointment_letter(onboarding)

		linked = get_linked_docs_to_delete("Employee Onboarding", onboarding.name)["docs"]
		self.assertIn(letter.name, [doc["name"] for doc in linked])

	def test_appointment_letter_is_built_from_the_onboarding(self):
		onboarding = create_employee_onboarding(submit=False)
		onboarding.db_set("personal_email", "asha@example.com")
		onboarding.reload()

		letter = create_appointment_letter(onboarding)

		self.assertEqual(letter.employee_onboarding, onboarding.name)
		self.assertEqual(letter.job_offer, onboarding.job_offer)
		self.assertEqual(letter.applicant_name, onboarding.employee_name)
		self.assertEqual(letter.applicant_email, "asha@example.com")
		self.assertEqual(getdate(letter.appointment_date), getdate(onboarding.date_of_joining))
		self.assertEqual(
			letter.letter_head, frappe.db.get_value("Job Offer", onboarding.job_offer, "letter_head")
		)
		self.assertIsNone(letter.address)
		self.assertEqual(letter.appointment_letter_template, get_default_template())
		self.assertEqual(
			letter.letter_body,
			frappe.db.get_value("Appointment Letter Template", get_default_template(), "letter_body"),
		)
		self.assertEqual(onboarding.get_appointment_letter(), letter.name)

	def test_linking_the_employee_puts_the_employee_on_the_letter(self):
		onboarding = create_employee_onboarding(submit=True)
		letter = create_appointment_letter(onboarding)

		employee = create_onboarding_employee(onboarding)

		self.assertEqual(frappe.db.get_value("Appointment Letter", letter.name, "employee"), employee)

	def test_emailing_the_letter_from_its_form_marks_the_row_sent(self):
		onboarding = create_employee_onboarding(submit=False)
		onboarding.db_set("personal_email", "asha@example.com")
		onboarding.reload()
		letter = create_appointment_letter(onboarding)

		send_letter_email(letter, "Asha <asha@example.com>")

		onboarding.reload()
		self.assertTrue(onboarding.appointment_letter_sent_on)
		self.assertTrue(get_row(onboarding, "Send Appointment Letter").completed)

	def test_undoing_the_applicant_email_reopens_the_row(self):
		onboarding = create_employee_onboarding(submit=False)
		onboarding.db_set("personal_email", "asha@example.com")
		onboarding.reload()
		letter = create_appointment_letter(onboarding)
		communication = send_letter_email(letter, "Asha <asha@example.com>")

		communication.delete(ignore_permissions=True)

		onboarding.reload()
		self.assertIsNone(onboarding.appointment_letter_sent_on)
		self.assertFalse(get_row(onboarding, "Send Appointment Letter").completed)

	def test_undoing_one_of_two_applicant_emails_keeps_the_row_sent(self):
		onboarding = create_employee_onboarding(submit=False)
		onboarding.db_set("personal_email", "asha@example.com")
		onboarding.reload()
		letter = create_appointment_letter(onboarding)
		send_letter_email(letter, "asha@example.com")
		second = send_letter_email(letter, "Asha <asha@example.com>")

		second.delete(ignore_permissions=True)

		onboarding.reload()
		self.assertTrue(onboarding.appointment_letter_sent_on)
		self.assertTrue(get_row(onboarding, "Send Appointment Letter").completed)

	def test_sending_the_nda_emails_its_print_and_completes_the_row(self):
		onboarding = create_employee_onboarding(submit=True)
		print_format = get_nda_print_format()

		with (
			patch("frappe.attach_print", return_value={"fname": "nda.pdf", "fcontent": b""}) as attach_print,
			patch("frappe.sendmail") as sendmail,
		):
			onboarding.send_nda(print_format, "asha@example.com", "Your NDA", "<p>Please sign it.</p>")

		self.assertEqual(attach_print.call_args.kwargs["print_format"], print_format)
		email = sendmail.call_args.kwargs
		self.assertEqual(email["recipients"], ["asha@example.com"])
		self.assertEqual(email["attachments"], [attach_print.return_value])
		self.assertEqual(
			(email["reference_doctype"], email["reference_name"]), (onboarding.doctype, onboarding.name)
		)

		onboarding.reload()
		self.assertTrue(onboarding.nda_sent_on)
		self.assertTrue(get_row(onboarding, "Send NDA").completed)
		self.assertRaises(
			frappe.ValidationError,
			onboarding.send_nda,
			print_format,
			"asha@example.com",
			"Your NDA",
			"<p>Please sign it.</p>",
		)

	def test_the_nda_is_sent_only_from_a_started_onboarding(self):
		onboarding = create_employee_onboarding(submit=False)

		with patch("frappe.sendmail") as sendmail:
			self.assertRaises(
				frappe.ValidationError,
				onboarding.send_nda,
				get_nda_print_format(),
				"asha@example.com",
				"Your NDA",
				"<p>Please sign it.</p>",
			)
		sendmail.assert_not_called()

	def test_the_nda_needs_an_onboarding_print_format(self):
		onboarding = create_employee_onboarding(submit=True)

		with patch("frappe.sendmail") as sendmail:
			self.assertRaises(
				frappe.ValidationError,
				onboarding.send_nda,
				"Standard Appointment Letter",
				"asha@example.com",
				"Your NDA",
				"<p>Please sign it.</p>",
			)
		sendmail.assert_not_called()

		template = get_test_template()
		template.nda_print_format = "Standard Appointment Letter"
		self.assertRaises(frappe.ValidationError, template.save)

	def test_the_template_nda_print_format_loads_with_the_onboarding(self):
		template = get_test_template()
		template.nda_print_format = get_nda_print_format()
		template.save()

		onboarding = create_employee_onboarding(submit=True)
		onboarding.run_method("onload")

		self.assertEqual(onboarding.get_onload().nda_print_format, template.nda_print_format)

	def test_upgrade_adds_a_disabled_nda_activity_to_templates(self):
		from hrms.patches.v16_0.add_nda_activity_to_boarding_templates import execute

		template = make_template("_Test NDA Upgrade Template")
		frappe.db.delete("Employee Boarding Activity", {"parent": template.name, "action": "NDA"})

		execute()
		template.reload()

		self.assertTrue(get_row(template, "Send NDA", "onboarding_activities").disabled)

	def test_an_employee_saved_outside_the_checklist_completes_its_row(self):
		onboarding = create_employee_onboarding(submit=True)

		employee = map_employee(onboarding).insert()

		onboarding.reload()
		self.assertEqual(onboarding.employee, employee.name)
		self.assertTrue(get_row(onboarding, "Create Employee").completed)

	def test_assignment_row_ticks_from_the_real_assignment(self):
		onboarding = create_employee_onboarding(submit=True)
		employee = create_onboarding_employee(onboarding)

		onboarding.reload()
		self.assertTrue(get_row(onboarding, "Create Employee").completed)
		self.assertFalse(get_row(onboarding, "Assign Holiday List").completed)

		assignment = frappe.get_doc(
			{
				"doctype": "Holiday List Assignment",
				"applicable_for": "Employee",
				"assigned_to": employee,
				"employee_company": onboarding.company,
				"holiday_list": get_boarding_holiday_list(),
				"from_date": getdate(),
			}
		).insert()
		assignment.submit()

		onboarding.reload()
		onboarding.sync_activities()
		onboarding.reload()

		row = get_row(onboarding, "Assign Holiday List")
		self.assertTrue(row.completed)
		self.assertEqual(row.reference_name, assignment.name)

	def test_a_draft_assignment_is_offered_and_its_submit_is_picked_up_on_load(self):
		onboarding = create_employee_onboarding(submit=True)
		employee = create_onboarding_employee(onboarding)
		assignment = frappe.get_doc(
			{
				"doctype": "Holiday List Assignment",
				"applicable_for": "Employee",
				"assigned_to": employee,
				"employee_company": onboarding.company,
				"holiday_list": get_boarding_holiday_list(),
				"from_date": getdate(),
			}
		).insert()

		onboarding.reload()
		onboarding.run_method("onload")
		self.assertEqual(
			onboarding.get_onload().draft_assignments, {"Holiday List Assignment": assignment.name}
		)
		self.assertFalse(onboarding.get_onload().needs_sync)

		assignment.submit()
		onboarding.reload()
		onboarding.run_method("onload")
		self.assertEqual(onboarding.get_onload().draft_assignments, {})
		self.assertTrue(onboarding.get_onload().needs_sync)

	def test_skipping_an_activity_marks_it_skipped(self):
		onboarding = create_employee_onboarding(submit=False)

		onboarding.skip_activity(get_row(onboarding, "Assign Shift Type").name)
		onboarding.reload()

		self.assertTrue(get_row(onboarding, "Assign Shift Type").skipped)

	def test_progress_status_is_set_by_hand_and_survives_a_resave(self):
		onboarding = create_employee_onboarding(submit=True)
		row = get_row(onboarding, "Create Employee")

		onboarding.set_activity_progress(row.name, "Stuck")
		onboarding.reload()
		self.assertEqual(get_row(onboarding, "Create Employee").status, "Stuck")
		self.assertEqual(onboarding.boarding_status, "In Process")

		onboarding.save()
		self.assertEqual(get_row(onboarding, "Create Employee").status, "Stuck")

	def test_progress_status_clears_by_hand_and_when_the_activity_finishes(self):
		onboarding = create_employee_onboarding(submit=True)
		stuck, manual = get_row(onboarding, "Create Employee"), get_row(onboarding, "Assign ID Card")

		onboarding.set_activity_progress(stuck.name, "Stuck")
		onboarding.set_activity_progress(stuck.name, None)
		onboarding.set_activity_progress(manual.name, "In Progress")
		onboarding.complete_activity(manual.name)
		onboarding.reload()

		self.assertFalse(get_row(onboarding, "Create Employee").status)
		self.assertFalse(get_row(onboarding, "Assign ID Card").status)
		self.assertTrue(get_row(onboarding, "Assign ID Card").completed)

	def test_progress_status_cannot_finish_or_reopen_an_activity(self):
		onboarding = create_employee_onboarding(submit=True)
		row = get_row(onboarding, "Assign Shift Type")

		with self.assertRaises(frappe.ValidationError):
			onboarding.set_activity_progress(row.name, "Completed")

		onboarding.skip_activity(row.name)
		onboarding.reload()
		with self.assertRaises(frappe.ValidationError):
			onboarding.set_activity_progress(row.name, "In Progress")

	def test_undoing_a_skip_reopens_the_activity(self):
		onboarding = create_employee_onboarding(submit=False)
		row = get_row(onboarding, "Assign Shift Type")

		onboarding.skip_activity(row.name)
		onboarding.unskip_activity(row.name)
		onboarding.reload()

		self.assertFalse(get_row(onboarding, "Assign Shift Type").skipped)
		self.assertFalse(get_row(onboarding, "Assign Shift Type").completed)

	def test_only_manual_activities_are_completed_by_hand(self):
		onboarding = create_employee_onboarding(submit=True)

		onboarding.complete_activity(get_row(onboarding, "Assign ID Card").name)
		onboarding.reload()
		self.assertTrue(get_row(onboarding, "Assign ID Card").completed)

		with self.assertRaises(frappe.ValidationError):
			onboarding.complete_activity(get_row(onboarding, "Create Employee").name)

	def test_a_manual_activity_marked_done_by_mistake_can_be_reopened(self):
		onboarding = create_employee_onboarding(submit=True)
		onboarding.complete_activity(get_row(onboarding, "Assign ID Card").name)

		onboarding.reopen_activity(get_row(onboarding, "Assign ID Card").name)
		onboarding.reload()

		self.assertFalse(get_row(onboarding, "Assign ID Card").completed)
		with self.assertRaises(frappe.ValidationError):
			onboarding.reopen_activity(get_row(onboarding, "Create Employee").name)

	def test_assignees_get_their_todos_when_the_onboarding_is_submitted(self):
		onboarding = create_employee_onboarding(submit=False)
		first, second = (
			get_test_user("onboarding_first@example.com"),
			get_test_user("onboarding_second@example.com"),
		)
		row = get_row(onboarding, "Create Employee")
		due_date = add_days(getdate(), 5)

		onboarding.assign_activity(row.name, first)
		onboarding.assign_activity(row.name, second)
		onboarding.set_activity_due_date(row.name, str(due_date))
		onboarding.reload()
		self.assertFalse(get_row(onboarding, "Create Employee").todo)
		self.assertFalse(frappe.db.exists("ToDo", {"reference_name": onboarding.name}))

		onboarding.submit()
		onboarding.reload()

		todo = get_row(onboarding, "Create Employee").todo
		self.assertEqual(frappe.db.get_value("ToDo", todo, ["allocated_to", "status"]), (second, "Open"))
		self.assertEqual(getdate(frappe.db.get_value("ToDo", todo, "date")), due_date)
		self.assertEqual(frappe.db.count("ToDo", {"reference_name": onboarding.name}), 1)

	def test_a_new_onboarding_takes_email_assignees_from_its_template(self):
		onboarding = create_employee_onboarding(submit=False)

		self.assertTrue(onboarding.notify_users_by_email)

	def test_assignees_are_emailed_when_the_template_says_so(self):
		self.assertTrue(submit_with_assignee(email_assignees=1).called)

	def test_assignees_are_not_emailed_when_the_template_says_not_to(self):
		self.assertFalse(submit_with_assignee(email_assignees=0).called)

	def test_cancelling_sends_no_notification_when_the_template_says_not_to(self):
		template = get_test_template()
		template.notify_users_by_email = 0
		template.save()
		onboarding = create_employee_onboarding(submit=False)
		row = get_row(onboarding, "Assign ID Card")
		onboarding.assign_activity(row.name, get_test_user("onboarding_quiet@example.com"))
		onboarding.reload()
		onboarding.submit()
		onboarding.reload()
		todo = get_row(onboarding, "Assign ID Card").todo

		with patch("hrms.hr.doctype.employee_onboarding.onboarding_activities.notify_assignment") as notify:
			onboarding.cancel()

		self.assertFalse(notify.called)
		self.assertEqual(frappe.db.get_value("ToDo", todo, "status"), "Cancelled")

	def test_finishing_an_activity_closes_its_todo(self):
		onboarding = create_employee_onboarding(submit=False)
		row = get_row(onboarding, "Assign ID Card")
		onboarding.assign_activity(row.name, get_test_user("onboarding_close@example.com"))
		onboarding.reload()
		onboarding.submit()
		onboarding.reload()
		todo = get_row(onboarding, "Assign ID Card").todo

		onboarding.complete_activity(row.name)

		self.assertEqual(frappe.db.get_value("ToDo", todo, "status"), "Closed")

	def test_an_assignee_without_hr_roles_works_only_on_their_own_activity(self):
		onboarding = create_employee_onboarding(submit=False)
		assignee = get_employee_user("onboarding_it@example.com")
		own, other = get_row(onboarding, "Assign ID Card"), get_row(onboarding, "Assign a laptop")
		onboarding.assign_activity(own.name, assignee)
		onboarding.reload()
		onboarding.submit()

		frappe.set_user(assignee)
		self.addCleanup(frappe.set_user, "Administrator")
		onboarding = frappe.get_doc("Employee Onboarding", onboarding.name, check_permission=True)
		onboarding.set_activity_progress(own.name, "Stuck")
		onboarding.complete_activity(own.name)

		self.assertRaises(frappe.PermissionError, onboarding.complete_activity, other.name)
		self.assertRaises(frappe.PermissionError, onboarding.skip_activity, other.name)
		self.assertRaises(frappe.PermissionError, onboarding.assign_activity, own.name, None)
		onboarding.reload()
		self.assertTrue(get_row(onboarding, "Assign ID Card").completed)
		self.assertFalse(get_row(onboarding, "Assign a laptop").completed)

	def test_reassigning_a_started_activity_hands_over_its_todo_and_access(self):
		onboarding = create_employee_onboarding(submit=False)
		first = get_employee_user("onboarding_from@example.com")
		second = get_employee_user("onboarding_to@example.com")
		row = get_row(onboarding, "Assign ID Card")
		onboarding.assign_activity(row.name, first)
		onboarding.reload()
		onboarding.submit()
		onboarding.reload()
		first_todo = get_row(onboarding, "Assign ID Card").todo
		self.assertTrue(onboarding.has_permission("read", user=first))

		onboarding.assign_activity(row.name, second)
		onboarding.reload()

		second_todo = get_row(onboarding, "Assign ID Card").todo
		self.assertEqual(frappe.db.get_value("ToDo", first_todo, "status"), "Cancelled")
		self.assertEqual(
			frappe.db.get_value("ToDo", second_todo, ["allocated_to", "status"]), (second, "Open")
		)
		self.assertFalse(onboarding.has_permission("read", user=first))
		self.assertTrue(onboarding.has_permission("read", user=second))

		onboarding.complete_activity(row.name)
		self.assertRaises(frappe.ValidationError, onboarding.assign_activity, row.name, first)

	def test_cancelling_closes_the_todos_and_the_amendment_keeps_the_finished_rows(self):
		onboarding = create_employee_onboarding(submit=False)
		row = get_row(onboarding, "Assign ID Card")
		onboarding.assign_activity(row.name, get_test_user("onboarding_amend@example.com"))
		onboarding.skip_activity(get_row(onboarding, "Assign Shift Type").name)
		onboarding.reload()
		onboarding.submit()
		onboarding.reload()
		todo = get_row(onboarding, "Assign ID Card").todo

		onboarding.cancel()

		self.assertEqual(frappe.db.get_value("ToDo", todo, "status"), "Cancelled")

		amended = frappe.copy_doc(onboarding)
		amended.amended_from = onboarding.name
		amended.docstatus = 0
		amended.insert()

		self.assertFalse(any(row.todo for row in amended.activities))
		self.assertTrue(get_row(amended, "Assign Shift Type").skipped)
		self.assertEqual(amended.boarding_status, "Pending")

	def test_the_amendment_keeps_the_employee_request_and_appointment_letter(self):
		onboarding = create_employee_onboarding(submit=True)
		onboarding.create_user("Personal Email", personal_email="asha.amend@example.com")
		onboarding.reload()
		letter = create_appointment_letter(onboarding)
		request = onboarding.get_employee_request()

		onboarding.cancel()
		amended = frappe.copy_doc(onboarding)
		amended.amended_from = onboarding.name
		amended.docstatus = 0
		amended.insert()

		self.assertEqual(amended.get_employee_request().name, request.name)
		self.assertEqual(amended.get_appointment_letter(), letter.name)

	def test_upgrade_carries_task_progress_into_the_activities(self):
		from hrms.patches.v16_0.carry_task_progress_into_onboarding_activities import execute

		onboarding = create_employee_onboarding(submit=True)
		user = get_test_user("task.assignee@example.com")
		project = frappe.get_doc(
			{"doctype": "Project", "project_name": "_Test Onboarding Tasks", "company": onboarding.company}
		).insert()
		cancelled_row = get_row(onboarding, "Assign Shift Type")
		for row in onboarding.activities:
			task = frappe.get_doc({"doctype": "Task", "subject": row.activity_name, "project": project.name})
			task.insert()
			status = "Cancelled" if row.name == cancelled_row.name else "Completed"
			frappe.db.set_value("Task", task.name, "status", status)
			row.db_set({"task": task.name, "user": user, "todo": None})
		laptop_task = get_row(onboarding, "Assign a laptop").task
		todo = frappe.get_doc(
			{
				"doctype": "ToDo",
				"allocated_to": user,
				"reference_type": "Task",
				"reference_name": laptop_task,
				"description": "Assign a laptop",
			}
		).insert(ignore_permissions=True)

		execute()
		execute()
		onboarding.reload()

		self.assertTrue(get_row(onboarding, "Assign Shift Type").skipped)
		self.assertFalse(get_row(onboarding, "Assign Shift Type").completed)
		self.assertTrue(get_row(onboarding, "Assign ID Card").completed)
		self.assertEqual(get_row(onboarding, "Assign a laptop").todo, todo.name)
		self.assertEqual(
			frappe.db.get_value("ToDo", todo.name, ["reference_type", "reference_name"]),
			("Employee Onboarding", onboarding.name),
		)
		self.assertIsNone(get_row(onboarding, "Assign ID Card").todo)
		self.assertEqual(onboarding.boarding_status, "Completed")

	def test_make_employee_refused_once_employee_exists(self):
		onboarding = create_employee_onboarding(submit=True)
		create_onboarding_employee(onboarding)

		self.assertRaises(frappe.ValidationError, make_employee, onboarding.name)

	def test_onboarding_against_rejected_job_offer(self):
		applicant = get_job_applicant()
		job_offer = create_job_offer(job_applicant=applicant.name, company="_Test Company", status="Rejected")
		job_offer.submit()

		onboarding = frappe.new_doc("Employee Onboarding")
		onboarding.job_applicant = applicant.name
		onboarding.job_offer = job_offer.name
		onboarding.date_of_joining = onboarding.boarding_begins_on = getdate()
		onboarding.company = "_Test Company"
		onboarding.employee_name = applicant.applicant_name
		self.assertRaisesRegex(frappe.ValidationError, "must be submitted and Accepted", onboarding.insert)


def get_job_applicant():
	if frappe.db.exists("Job Applicant", "test@engineer.com"):
		return frappe.get_doc("Job Applicant", "test@engineer.com")
	applicant = frappe.new_doc("Job Applicant")
	applicant.applicant_name = "Test Engineer"
	applicant.email_id = "test@engineer.com"
	applicant.designation = "Engineer"
	applicant.status = "Applied"
	applicant.cover_letter = "I am a great Engineer."
	applicant.insert()
	return applicant


def get_job_offer(applicant_name):
	job_offer = frappe.db.exists("Job Offer", {"job_applicant": applicant_name})
	if job_offer:
		return frappe.get_doc("Job Offer", job_offer)

	job_offer = create_job_offer(job_applicant=applicant_name, company="_Test Company")
	job_offer.holiday_list = get_boarding_holiday_list()
	job_offer.save()
	job_offer.submit()
	return job_offer


def get_boarding_holiday_list():
	holiday_list = frappe.get_doc("Holiday List", make_holiday_list("_Test Employee Boarding"))
	holiday_list.holidays = []
	holiday_list.save()
	return holiday_list.name


def create_employee_onboarding(submit=False, with_activities=True):
	applicant = get_job_applicant()
	job_offer = get_job_offer(applicant.name)

	onboarding = frappe.new_doc("Employee Onboarding")
	onboarding.job_applicant = applicant.name
	onboarding.job_offer = job_offer.name
	onboarding.date_of_joining = onboarding.boarding_begins_on = getdate()
	onboarding.company = "_Test Company"
	onboarding.designation = "Engineer"
	onboarding.employee_name = applicant.applicant_name
	if with_activities:
		onboarding.employee_boarding_template = get_test_template().name
	onboarding.insert()
	if submit:
		onboarding.submit()

	return onboarding


def create_onboarding_requiring(activity_name):
	template = get_test_template()
	get_row(template, activity_name, "onboarding_activities").required_for_employee_creation = 1
	template.save()
	return create_employee_onboarding(submit=True)


def map_employee(onboarding):
	employee = make_employee(onboarding.name)
	employee.update({"gender": "Female", "date_of_birth": "1990-05-08"})
	return employee


def create_onboarding_employee(onboarding):
	return map_employee(onboarding).insert().name


def create_appointment_letter(onboarding):
	return make_appointment_letter(onboarding.name).insert()


def send_letter_email(letter, recipients):
	communication = frappe.get_doc(
		{
			"doctype": "Communication",
			"communication_type": "Communication",
			"communication_medium": "Email",
			"sent_or_received": "Sent",
			"subject": "Letter of Appointment",
			"recipients": recipients,
			"reference_doctype": "Appointment Letter",
			"reference_name": letter.name,
		}
	).insert(ignore_permissions=True)
	letter.on_communication_update(communication)
	return communication


def get_nda_print_format():
	name = "_Test Onboarding NDA"
	if not frappe.db.exists("Print Format", name):
		frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": name,
				"doc_type": "Employee Onboarding",
				"module": "HR",
				"custom_format": 1,
				"print_format_type": "Jinja",
				"html": "<p>{{ doc.employee_name }} agrees to keep our secrets.</p>",
			}
		).insert()
	return name


def get_row(doc, activity_name, table="activities"):
	return next(row for row in doc.get(table) if row.activity_name == activity_name)


def submit_with_assignee(email_assignees):
	template = get_test_template()
	template.notify_users_by_email = email_assignees
	template.save()
	onboarding = create_employee_onboarding(submit=False)
	row = get_row(onboarding, "Assign ID Card")
	onboarding.assign_activity(row.name, get_test_user("onboarding_email@example.com"))
	onboarding.reload()

	with patch("hrms.hr.doctype.employee_onboarding.onboarding_activities.notify_assignment") as notify:
		onboarding.submit()

	onboarding.reload()
	assert get_row(onboarding, "Assign ID Card").todo
	return notify


def get_test_user(email):
	if not frappe.db.exists("User", email):
		frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0]}).insert(
			ignore_permissions=True
		)
	return email


def get_employee_user(email):
	frappe.get_doc("User", get_test_user(email)).add_roles("Employee")
	return email


def start_onboarding_with_employee(email):
	onboarding = create_employee_onboarding(submit=True)
	onboarding.db_set("company_email", email)
	onboarding.create_user("Company Email")
	user = onboarding.user
	create_onboarding_employee(onboarding)
	onboarding.reload()
	return onboarding, user


def get_user_roles(user):
	return sorted(frappe.get_all("Has Role", {"parent": user, "parenttype": "User"}, pluck="role"))


def make_role_profile(name, roles):
	if not frappe.db.exists("Role Profile", name):
		frappe.get_doc(
			{"doctype": "Role Profile", "role_profile": name, "roles": [{"role": role} for role in roles]}
		).insert()
	return name


def get_test_template():
	name = frappe.db.get_value("Employee Boarding Template", {"title": "_Test Engineering Onboarding"})
	if name:
		return frappe.get_doc("Employee Boarding Template", name)
	return make_template(
		"_Test Engineering Onboarding",
		[
			{"activity_name": "Assign ID Card", "role": "HR User", "begin_on": 0, "duration": 1},
			{"activity_name": "Assign a laptop", "role": "HR User", "begin_on": 1, "duration": 1},
		],
	)


def make_template(title, activities=None, **fields):
	template = frappe.new_doc("Employee Boarding Template")
	template.title = title
	template.update(fields)
	for activity in activities or []:
		template.append("onboarding_activities", activity)
	return template.insert()


def make_designation(name):
	if not frappe.db.exists("Designation", name):
		frappe.get_doc({"doctype": "Designation", "designation_name": name}).insert()
	return name


def make_grade(name):
	if not frappe.db.exists("Employee Grade", name):
		frappe.get_doc({"doctype": "Employee Grade", "__newname": name}).insert()
	return name
