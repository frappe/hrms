# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.desk.form.linked_with import get_submitted_linked_docs
from frappe.utils import add_days, add_months, fmt_money, get_first_day, getdate

from erpnext.setup.doctype.employee.employee import InactiveEmployeeStatusError

from hrms.hr.doctype.employee_promotion.employee_promotion import (
	calculate_revised_base,
	get_revised_salary_details,
	get_salary_on,
	make_salary_structure_assignment,
)
from hrms.payroll.doctype.salary_structure.test_salary_structure import (
	create_salary_structure_assignment,
	make_employee,
	make_salary_structure,
)
from hrms.payroll.doctype.salary_structure_assignment.test_salary_structure_assignment import (
	_make_component,
)
from hrms.tests.utils import HRMSTestSuite


class TestEmployeePromotion(HRMSTestSuite):
	def test_cancel_preserves_other_employees_and_earlier_history(self):
		employees = []
		promotions = []
		for index in range(2):
			employee = frappe.get_doc(
				"Employee",
				make_employee(
					f"promotion_history_scope_{index}@example.com",
					company="_Test Company",
					date_of_joining=add_days(getdate(), -30),
					designation="Software Developer",
				),
			)
			employee.append(
				"internal_work_history",
				{"designation": "Project Manager", "from_date": add_days(getdate(), -30)},
			)
			employee.append(
				"internal_work_history",
				{"designation": "Software Developer", "from_date": add_days(getdate(), -20)},
			)
			employee.save()
			promotion = frappe.get_doc(
				{
					"doctype": "Employee Promotion",
					"employee": employee.name,
					"promotion_date": getdate(),
					"promotion_details": [
						{
							"property": "Designation",
							"fieldname": "designation",
							"current": "Software Developer",
							"new": "Project Manager",
						}
					],
				}
			).submit()
			employees.append(employee.reload())
			promotions.append(promotion)

		other_history = [row.as_dict() for row in employees[1].internal_work_history]
		retained_names = [row.name for row in employees[0].internal_work_history[:-1]]
		promotions[0].cancel()

		self.assertEqual(
			[row.as_dict() for row in employees[1].reload().internal_work_history], other_history
		)
		self.assertEqual([row.name for row in employees[0].reload().internal_work_history], retained_names)
		self.assertIsNone(employees[0].internal_work_history[-1].to_date)

	def test_submit_before_promotion_date(self):
		employee = make_employee("employee@promotions.com", company="_Test Company")
		promotion = frappe.get_doc(
			{
				"doctype": "Employee Promotion",
				"employee": employee,
				"promotion_details": [
					{
						"property": "Designation",
						"current": "Software Developer",
						"new": "Project Manager",
						"fieldname": "designation",
					}
				],
			}
		)
		promotion.promotion_date = add_days(getdate(), 1)
		self.assertRaises(frappe.DocstatusTransitionError, promotion.submit)

		promotion.promotion_date = getdate()
		promotion.submit()
		self.assertEqual(promotion.docstatus, 1)

	def test_employee_history(self):
		for grade in ["L1", "L2"]:
			frappe.get_doc({"doctype": "Employee Grade", "__newname": grade}).insert()

		employee = make_employee(
			"test_employee_promotion@example.com",
			company="_Test Company",
			date_of_birth=getdate("30-09-1980"),
			date_of_joining=getdate("01-10-2021"),
			designation="Software Developer",
			grade="L1",
			salary_currency="INR",
			ctc="500000",
		)

		promotion = frappe.get_doc(
			{
				"doctype": "Employee Promotion",
				"employee": employee,
				"promotion_date": getdate(),
				"revised_ctc": "1000000",
				"promotion_details": [
					{
						"property": "Designation",
						"current": "Software Developer",
						"new": "Project Manager",
						"fieldname": "designation",
					},
					{"property": "Grade", "current": "L1", "new": "L2", "fieldname": "grade"},
				],
			}
		).submit()

		# employee fields updated
		employee = frappe.get_doc("Employee", employee)
		self.assertEqual(employee.grade, "L2")
		self.assertEqual(employee.designation, "Project Manager")
		self.assertEqual(employee.ctc, 1000000)

		# internal work history updated
		self.assertEqual(employee.internal_work_history[0].designation, "Software Developer")
		self.assertEqual(employee.internal_work_history[0].from_date, getdate("01-10-2021"))

		self.assertEqual(employee.internal_work_history[1].designation, "Project Manager")
		self.assertEqual(employee.internal_work_history[1].from_date, getdate())

		promotion.cancel()
		employee.reload()

		# fields restored
		self.assertEqual(employee.grade, "L1")
		self.assertEqual(employee.designation, "Software Developer")
		self.assertEqual(employee.ctc, 500000)

		# internal work history updated on cancellation
		self.assertEqual(len(employee.internal_work_history), 1)
		self.assertEqual(employee.internal_work_history[0].designation, "Software Developer")
		self.assertEqual(employee.internal_work_history[0].from_date, getdate("01-10-2021"))

	def test_cancel_only_removes_own_work_history(self):
		if not frappe.db.exists("Branch", "_Test Promotion Branch"):
			frappe.get_doc({"doctype": "Branch", "branch": "_Test Promotion Branch"}).insert()

		other = make_employee(
			"promotion_other@example.com",
			company="_Test Company",
			date_of_joining=getdate("01-01-2020"),
			designation="Software Developer",
		)
		other = frappe.get_doc("Employee", other)
		other.append(
			"internal_work_history", {"designation": "Software Developer", "from_date": "2020-01-01"}
		)
		other.append("internal_work_history", {"designation": "Project Manager", "from_date": "2021-01-01"})
		other.save()

		employee = make_employee(
			"promotion_own@example.com",
			company="_Test Company",
			date_of_joining=getdate("01-01-2020"),
			designation="Software Developer",
			branch="_Test Promotion Branch",
		)
		promotion = create_promotion(employee, getdate(), "Software Developer", "Project Manager")

		new_row = frappe.get_doc("Employee", employee).internal_work_history[-1]
		self.assertEqual(new_row.designation, "Project Manager")
		self.assertEqual(new_row.branch, "_Test Promotion Branch")

		promotion.cancel()

		self.assertEqual(len(frappe.get_doc("Employee", employee).internal_work_history), 1)
		other.reload()
		self.assertEqual(
			[row.designation for row in other.internal_work_history],
			["Software Developer", "Project Manager"],
		)

	def test_back_dated_promotion(self):
		employee = make_employee(
			"promotion_back_dated@example.com",
			company="_Test Company",
			date_of_joining=getdate("01-01-2020"),
			designation="Software Developer",
			ctc=100000,
		)
		later_date, earlier_date = add_days(getdate(), -10), add_days(getdate(), -100)
		later = create_promotion(employee, later_date, "Software Developer", "Manager", revised_ctc=200000)
		create_promotion(employee, earlier_date, "Software Developer", "Project Manager", revised_ctc=150000)

		doc = frappe.get_doc("Employee", employee)
		self.assertEqual(doc.designation, "Manager")
		self.assertEqual(doc.ctc, 200000)
		self.assertEqual(
			[(row.designation, row.from_date, row.to_date) for row in doc.internal_work_history],
			[
				("Software Developer", getdate("01-01-2020"), add_days(earlier_date, -1)),
				("Project Manager", earlier_date, add_days(later_date, -1)),
				("Manager", later_date, None),
			],
		)

		later.cancel()
		doc.reload()
		self.assertEqual(doc.designation, "Project Manager")
		self.assertEqual(doc.ctc, 150000)
		self.assertEqual(
			[(row.designation, row.to_date) for row in doc.internal_work_history],
			[("Software Developer", add_days(earlier_date, -1)), ("Project Manager", None)],
		)

	def test_promotion_for_left_employee(self):
		employee = make_employee(
			"promotion_left@example.com", company="_Test Company", date_of_joining=getdate("01-01-2020")
		)
		frappe.db.set_value(
			"Employee", employee, {"status": "Left", "relieving_date": add_days(getdate(), -30)}
		)

		promotion = frappe.get_doc(
			{
				"doctype": "Employee Promotion",
				"employee": employee,
				"promotion_date": getdate(),
				"promotion_details": [
					{
						"property": "Designation",
						"current": "Software Developer",
						"new": "Project Manager",
						"fieldname": "designation",
					}
				],
			}
		)
		self.assertRaises(InactiveEmployeeStatusError, promotion.insert)

	def test_current_salary_comes_from_assignment(self):
		employee, assignment = setup_employee_with_assignment("promotion_current@example.com")
		frappe.db.set_value("Employee", employee, "ctc", 500000)

		promotion = make_promotion(employee)

		self.assertEqual(promotion.current_salary_structure_assignment, assignment.name)
		self.assertEqual(promotion.current_salary_structure, assignment.salary_structure)
		self.assertEqual(promotion.salary_structure, assignment.salary_structure)
		self.assertEqual(promotion.current_base, 50000)
		self.assertEqual(promotion.current_ctc, 1032000)

	def test_revised_ctc_is_calculated_from_revised_base(self):
		employee, _assignment = setup_employee_with_assignment("promotion_revised@example.com")

		promotion = make_promotion(employee, revised_base=60000, revised_ctc=1)

		self.assertEqual(promotion.revised_ctc, 1226400)

		details = get_revised_salary_details(promotion.as_dict())
		self.assertEqual(details.ctc, 1226400)
		self.assertEqual(
			[row["fixed_components"] for row in details.components],
			[row.fixed_components for row in promotion.ctc_breakup],
		)

	def test_revised_salary_details_follow_unsaved_inputs(self):
		employee, _assignment = setup_employee_with_assignment("promotion_live@example.com")
		promotion = make_promotion(employee, revised_base=60000)

		unsaved = promotion.as_dict()
		unsaved["revised_base"] = 70000
		details = get_revised_salary_details(unsaved)

		# Basic 70,000 + HRA 35,000 + Special 5,000 + Employer PF 8,400 = 1,18,400 a month
		self.assertEqual(details.ctc, 1420800)
		self.assertEqual(details.components[0]["per_cycle"], 70000)
		self.assertEqual(frappe.db.get_value("Employee Promotion", promotion.name, "revised_base"), 60000)

	def test_revised_base_is_solved_from_revised_ctc(self):
		employee, _assignment = setup_employee_with_assignment("promotion_ctc_first@example.com")

		promotion = make_promotion(employee, revised_ctc=1226400)

		self.assertEqual(promotion.revised_base, 60000)
		self.assertEqual(promotion.revised_ctc, 1226400)
		result = calculate_revised_base(promotion.as_dict())
		self.assertEqual((result.base, result.ctc, result.adjusted), (60000, 1226400, False))
		self.assertEqual(
			[row["fixed_components"] for row in result.components],
			[row.fixed_components for row in promotion.ctc_breakup],
		)

	def test_last_edited_revised_field_wins(self):
		employee, _assignment = setup_employee_with_assignment("promotion_both_ways@example.com")
		promotion = make_promotion(employee, revised_base=60000)

		promotion.revised_ctc = 1323600
		promotion.save()
		self.assertEqual(promotion.revised_base, 65000)

		promotion.revised_base = 70000
		promotion.save()
		self.assertEqual(promotion.revised_ctc, 1420800)

	def test_unreachable_revised_ctc_is_adjusted(self):
		employee, _assignment = setup_employee_with_assignment("promotion_ctc_adjusted@example.com")
		promotion = make_promotion(employee, revised_base=60000)

		# the fixed EP Test Special alone costs 60,000 a year
		promotion.revised_ctc = 30000
		result = calculate_revised_base(promotion.as_dict())

		self.assertTrue(result.adjusted)
		self.assertGreaterEqual(result.ctc, 60000)
		self.assertEqual(
			get_revised_salary_details({**promotion.as_dict(), "revised_base": result.base}).ctc, result.ctc
		)

		promotion.save()
		self.assertEqual(promotion.revised_base, result.base)
		self.assertEqual(promotion.revised_ctc, result.ctc)

	def test_revised_ctc_uses_promoted_grade(self):
		for grade in ["EP Test G1", "EP Test G2"]:
			if not frappe.db.exists("Employee Grade", grade):
				frappe.get_doc({"doctype": "Employee Grade", "__newname": grade}).insert()

		employee, _assignment = setup_employee_with_assignment("promotion_grade@example.com")
		frappe.db.set_value("Employee", employee, "grade", "EP Test G1")
		structure = make_promotion_structure(
			"EP Test Grade Structure",
			extra_earnings=[
				{
					"salary_component": "EP Test Bonus",
					"abbr": "EPTX",
					"condition": 'grade == "EP Test G2"',
					"amount": 10000,
				}
			],
		)

		promotion = make_promotion(
			employee,
			salary_structure=structure.name,
			revised_base=60000,
			promotion_details=[
				{"property": "Grade", "fieldname": "grade", "current": "EP Test G1", "new": "EP Test G2"}
			],
		)

		self.assertEqual(promotion.revised_ctc, 1346400)
		self.assertEqual(frappe.db.get_value("Employee", employee, "grade"), "EP Test G1")

	def test_ctc_breakup_is_filled_from_revised_base(self):
		employee, _assignment = setup_employee_with_assignment("promotion_breakup@example.com")

		promotion = make_promotion(employee, revised_base=60000)

		rows = [(r.fixed_components, r.per_cycle, r.yearly, r.is_summary) for r in promotion.ctc_breakup]
		self.assertEqual(
			rows,
			[
				("EP Test Basic", 60000, 720000, 0),
				("EP Test HRA", 30000, 360000, 0),
				("EP Test Special", 5000, 60000, 0),
				("Gross Pay", 95000, 1140000, 1),
				("EP Test Employer PF", 7200, 86400, 0),
				("Total Cost to Company (CTC)", 102200, 1226400, 1),
				("Take Home* (Income Tax applicable as per IT Act)", 95000, 1140000, 1),
			],
		)
		self.assertEqual(promotion.ctc_breakup[-2].yearly, promotion.revised_ctc)
		self.assertEqual({r.currency for r in promotion.ctc_breakup}, {"INR"})

	def test_ctc_breakup_is_empty_without_revised_base(self):
		# with a salary structure, a CTC alone gets a solved base, so start without one
		employee = make_employee("promotion_no_breakup@example.com", company="_Test Company")

		promotion = make_promotion(employee, revised_ctc=1500000)
		self.assertFalse(promotion.revised_base)
		self.assertEqual(promotion.ctc_breakup, [])

		promotion.salary_structure = make_promotion_structure("EP Test Structure").name
		promotion.revised_base = 60000
		promotion.save()
		self.assertTrue(promotion.ctc_breakup)

		promotion.salary_structure = None
		promotion.save()
		self.assertEqual(promotion.ctc_breakup, [])

	def test_employee_email_is_fetched_for_the_letter(self):
		employee, _assignment = setup_employee_with_assignment("promotion_email@example.com")
		frappe.db.set_value("Employee", employee, {"prefered_email": None, "user_id": None})
		frappe.db.set_value("Employee", employee, "company_email", "priya@company.example.com")
		self.assertEqual(make_promotion(employee).employee_email, "priya@company.example.com")

		frappe.db.set_value("Employee", employee, "prefered_email", "priya@example.com")
		self.assertEqual(make_promotion(employee).employee_email, "priya@example.com")

	def test_promotion_letters_render(self):
		employee, _assignment = setup_employee_with_assignment("promotion_letter@example.com")
		promotion = make_promotion(employee, revised_base=60000)

		def render(print_format):
			return frappe.get_print("Employee Promotion", promotion.name, print_format, doc=promotion)

		revised_ctc = fmt_money(1226400)
		with_breakup = render("Promotion Letter with Salary Break-up")
		self.assertIn("PROMOTION LETTER", with_breakup)
		self.assertIn("promoted to <b>Project Manager</b>,", with_breakup)
		self.assertNotIn("Software Developer", with_breakup)
		self.assertIn(revised_ctc, with_breakup)
		self.assertIn("EP Test HRA", with_breakup)
		self.assertIn("ACCEPTANCE", with_breakup)

		plain = render("Promotion Letter")
		self.assertIn("promoted to <b>Project Manager</b>,", plain)
		self.assertNotIn("Software Developer", plain)
		self.assertIn(revised_ctc, plain)
		self.assertIn("monthly take-home", plain)
		self.assertIn("DECLARATION OF ACCEPTANCE", plain)
		self.assertNotIn("EP Test HRA", plain)
		self.assertNotIn("Led the analytics revamp", plain)

		promotion.terms = '<div class="ql-editor read-mode"><p><br></p></div>'
		self.assertNotIn("ADDITIONAL TERMS", render("Promotion Letter with Salary Break-up"))

		promotion.terms = "<p>Led the analytics revamp.</p><script>alert(1)</script>"
		for print_format in ("Promotion Letter", "Promotion Letter with Salary Break-up"):
			letter = render(print_format)
			self.assertIn("Led the analytics revamp", letter)
			self.assertNotIn("<script>alert(1)</script>", letter)

	def test_promotion_letters_name_role_and_team(self):
		analytics = make_department("EP Analytics")
		platform = make_department("EP Platform")
		employee, _assignment = setup_employee_with_assignment("promotion_team@example.com")
		frappe.db.set_value(
			"Employee", employee, {"department": analytics, "designation": "Software Developer"}
		)
		letters = ("Promotion Letter", "Promotion Letter with Salary Break-up")

		def render(promotion, print_format):
			return frappe.get_print("Employee Promotion", promotion.name, print_format, doc=promotion)

		promoted = make_promotion(employee)
		for print_format in letters:
			letter = render(promoted, print_format)
			self.assertIn("to <b>Project Manager</b>", letter)
			self.assertIn("You will be part of the <b>EP Analytics</b> team.", letter)

		moved = make_promotion(
			employee,
			promotion_details=[
				{"property": "Department", "current": analytics, "new": platform, "fieldname": "department"}
			],
		)
		for print_format in letters:
			letter = render(moved, print_format)
			self.assertIn(
				"Your role will be <b>Software Developer</b> in the <b>EP Platform</b> team.", letter
			)
			self.assertNotIn("department will change", letter)

		make_grades("EP Test G1", "EP Test G2")
		regraded = make_promotion(
			employee,
			promotion_details=[
				{"property": "Grade", "current": "EP Test G1", "new": "EP Test G2", "fieldname": "grade"}
			],
		)
		for print_format in letters:
			letter = render(regraded, print_format)
			self.assertIn("promoted to <b>EP Test G2</b>,", letter)
			self.assertNotIn("EP Test G1", letter)
			self.assertNotIn("Your role will be", letter)
			self.assertNotIn("NEW ROLE", letter)

	def test_promotion_letters_name_two_changes_and_list_more(self):
		analytics = make_department("EP Analytics")
		platform = make_department("EP Platform")
		make_grades("EP Test G1", "EP Test G2")
		if not frappe.db.exists("Branch", "EP Pune"):
			frappe.get_doc({"doctype": "Branch", "branch": "EP Pune"}).insert()
		manager = make_employee("promotion_manager@example.com", company="_Test Company")
		manager_name = frappe.db.get_value("Employee", manager, "employee_name")
		employee, _assignment = setup_employee_with_assignment("promotion_many@example.com")

		def row(prop, fieldname, current, new):
			return {"property": prop, "fieldname": fieldname, "current": current, "new": new}

		def letters(promotion):
			return [
				frappe.get_print("Employee Promotion", promotion.name, print_format, doc=promotion)
				for print_format in ("Promotion Letter", "Promotion Letter with Salary Break-up")
			]

		branch = row("Branch", "branch", "", "EP Pune")
		reports_to = row("Reports To", "reports_to", "", manager)

		# two changes are named in the opening sentence
		for letter in letters(make_promotion(employee, promotion_details=[branch, reports_to])):
			self.assertIn("Your branch will be <b>EP Pune</b>.", letter)
			self.assertIn(f"You will report to <b>{manager_name}</b>.", letter)
			self.assertNotIn("NEW ROLE", letter)
			self.assertNotIn("<li>", letter)

		# more than two are all listed, and the opening sentence names none of them
		many = make_promotion(
			employee,
			promotion_details=[
				row("Designation", "designation", "Software Developer", "Project Manager"),
				row("Grade", "grade", "EP Test G1", "EP Test G2"),
				row("Department", "department", analytics, platform),
				branch,
				reports_to,
			],
		)
		plain, breakup = letters(many)
		self.assertIn("you have been promoted, with effect from", plain)
		self.assertIn("Your new role details are as follows.", plain)
		self.assertIn("<li>Designation: <b>Project Manager</b></li>", plain)
		self.assertIn("<li>Department: <b>EP Platform</b></li>", plain)
		self.assertIn(f"<li>Reports To: <b>{manager_name}</b></li>", plain)

		self.assertIn("you have been promoted, with effect from", breakup)
		self.assertIn("NEW ROLE", breakup)
		for value in ("Project Manager", "EP Test G2", "EP Platform", "EP Pune", manager_name):
			self.assertIn(f">{value}</td>", breakup)
		for letter in (plain, breakup):
			self.assertNotIn(manager, letter)
			self.assertNotIn(platform, letter)
			self.assertNotIn("EP Test G1", letter)

	def test_submit_does_not_create_assignment(self):
		employee, _assignment = setup_employee_with_assignment("promotion_no_auto@example.com")

		promotion = make_promotion(employee, revised_base=60000)
		promotion.submit()

		self.assertEqual(frappe.db.count("Salary Structure Assignment", {"employee": employee}), 1)

	def test_button_opens_unsaved_assignment_and_cancel_cancels_it(self):
		employee, old_assignment = setup_employee_with_assignment("promotion_submit@example.com")
		frappe.db.set_value("Employee", employee, "ctc", 500000)

		promotion = make_promotion(employee, revised_base=60000)
		self.assertRaises(frappe.ValidationError, make_salary_structure_assignment, promotion.name)
		promotion.submit()

		new_assignment = make_salary_structure_assignment(promotion.name)
		self.assertTrue(new_assignment.is_new())
		self.assertEqual(new_assignment.employee_promotion, promotion.name)
		self.assertEqual(
			new_assignment.employee_name, frappe.db.get_value("Employee", employee, "employee_name")
		)
		self.assertEqual(new_assignment.designation, "Project Manager")
		self.assertEqual(frappe.db.count("Salary Structure Assignment", {"employee": employee}), 1)
		self.assertEqual(frappe.db.get_value("Employee", employee, "ctc"), 1226400)

		new_assignment.insert()
		new_assignment.submit()

		self.assertEqual(new_assignment.from_date, getdate(promotion.promotion_date))
		self.assertEqual(new_assignment.base, 60000)
		self.assertEqual(new_assignment.ctc, 1226400)
		self.assertEqual(new_assignment.payroll_payable_account, old_assignment.payroll_payable_account)
		self.assertEqual(new_assignment.income_tax_slab, old_assignment.income_tax_slab)
		self.assertEqual(new_assignment.variable, old_assignment.variable)
		self.assertEqual(get_salary_on(employee, promotion.promotion_date).name, new_assignment.name)
		self.assertEqual(frappe.db.get_value("Employee", employee, "ctc"), 1226400)

		promotion.cancel()

		self.assertEqual(
			frappe.db.get_value("Salary Structure Assignment", new_assignment.name, "docstatus"), 2
		)
		self.assertEqual(get_salary_on(employee, promotion.promotion_date).name, old_assignment.name)
		self.assertEqual(frappe.db.get_value("Employee", employee, "ctc"), 1032000)

	def test_assignment_can_be_cancelled_on_its_own_and_created_again(self):
		employee, _assignment = setup_employee_with_assignment("promotion_link@example.com")
		promotion = make_promotion(employee, revised_base=60000)
		promotion.submit()

		first = make_salary_structure_assignment(promotion.name).insert()
		first.submit()
		self.assertEqual(promotion.get_salary_structure_assignment().name, first.name)

		# Desk runs this check before it cancels a document
		get_submitted_linked_docs("Salary Structure Assignment", first.name)
		first.cancel()
		self.assertIsNone(promotion.get_salary_structure_assignment())

		second = make_salary_structure_assignment(promotion.name).insert()
		self.assertEqual(second.employee_promotion, promotion.name)

	def test_assignment_is_created_once(self):
		employee, _assignment = setup_employee_with_assignment("promotion_once@example.com")
		promotion = make_promotion(employee, revised_base=60000)
		promotion.submit()
		first = make_salary_structure_assignment(promotion.name)
		second = make_salary_structure_assignment(promotion.name)
		first.insert()

		self.assertRaisesRegex(
			frappe.ValidationError, "already created", make_salary_structure_assignment, promotion.name
		)
		self.assertRaisesRegex(frappe.ValidationError, "already has", second.insert)

	def test_duplicate_of_assignment_drops_promotion_link(self):
		employee, _assignment = setup_employee_with_assignment("promotion_duplicate@example.com")
		promotion = make_promotion(employee, revised_base=60000)
		promotion.submit()
		assignment = make_salary_structure_assignment(promotion.name).insert()

		# Duplicate in Desk skips no_copy fields, like copy_doc with ignore_no_copy=False
		duplicate = frappe.copy_doc(assignment, ignore_no_copy=False)

		self.assertFalse(duplicate.employee_promotion)

	def test_button_needs_permission_to_create_assignment(self):
		employee, _assignment = setup_employee_with_assignment("promotion_no_perm@example.com")
		promotion = make_promotion(employee, revised_base=60000)
		promotion.submit()

		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		self.assertRaises(frappe.PermissionError, make_salary_structure_assignment, promotion.name)

	def test_assignment_must_match_promotion_employee(self):
		employee, _assignment = setup_employee_with_assignment("promotion_match@example.com")
		other, _other_assignment = setup_employee_with_assignment("promotion_other@example.com")
		promotion = make_promotion(employee, revised_base=60000)
		promotion.submit()

		assignment = make_salary_structure_assignment(promotion.name)
		assignment.employee = other

		self.assertRaisesRegex(frappe.ValidationError, "must be submitted", assignment.insert)

	def test_form_knows_when_assignment_is_a_draft(self):
		employee, _assignment = setup_employee_with_assignment("promotion_draft_flag@example.com")
		promotion = make_promotion(employee, revised_base=60000)
		promotion.submit()
		draft = make_salary_structure_assignment(promotion.name).insert()

		promotion.run_method("onload")
		self.assertEqual(promotion.get_onload().salary_structure_assignment.docstatus, 0)

		draft.submit()
		promotion.run_method("onload")
		self.assertEqual(promotion.get_onload().salary_structure_assignment.docstatus, 1)

	def test_cancel_deletes_draft_assignment(self):
		employee, _assignment = setup_employee_with_assignment("promotion_draft@example.com")
		promotion = make_promotion(employee, revised_base=60000)
		promotion.submit()
		draft = make_salary_structure_assignment(promotion.name).insert()

		promotion.cancel()

		self.assertFalse(frappe.db.exists("Salary Structure Assignment", draft.name))

	def test_no_assignment_without_revised_base(self):
		# without a salary structure, there is nothing to solve the base from
		employee = make_employee("promotion_no_structure@example.com", company="_Test Company")

		promotion = make_promotion(employee, revised_ctc=1500000)
		self.assertFalse(promotion.revised_base)
		self.assertEqual(promotion.revised_ctc, 1500000)
		promotion.submit()

		self.assertRaisesRegex(
			frappe.ValidationError, "Revised Base first", make_salary_structure_assignment, promotion.name
		)
		self.assertEqual(frappe.db.get_value("Employee", employee, "ctc"), 1500000)

	def test_assignment_on_promotion_date_blocks_creation(self):
		employee, assignment = setup_employee_with_assignment("promotion_same_date@example.com")

		promotion = make_promotion(employee, promotion_date=assignment.from_date, revised_base=60000)
		promotion.submit()

		self.assertRaisesRegex(
			frappe.ValidationError,
			"change the Promotion Date",
			make_salary_structure_assignment,
			promotion.name,
		)

	def test_later_assignment_blocks_creation(self):
		employee, assignment = setup_employee_with_assignment("promotion_later@example.com")
		create_salary_structure_assignment(
			employee,
			assignment.salary_structure,
			from_date=get_first_day(add_months(getdate(), 1)),
			company="_Test Company",
			base=55000,
			allow_duplicate=True,
		)

		promotion = make_promotion(employee, revised_base=60000)
		promotion.submit()

		self.assertRaisesRegex(
			frappe.ValidationError,
			"change the Promotion Date",
			make_salary_structure_assignment,
			promotion.name,
		)

	def test_work_history_keeps_unchanged_branch_and_department(self):
		if not frappe.db.exists("Branch", "_Test Promotion Branch"):
			frappe.get_doc({"doctype": "Branch", "branch": "_Test Promotion Branch"}).insert()
		department = frappe.db.get_value("Department", {"company": "_Test Company", "is_group": 0})
		self.assertTrue(department)

		employee = make_employee(
			"test_promotion_branch@example.com",
			company="_Test Company",
			date_of_joining=getdate("01-10-2021"),
			designation="Software Developer",
			branch="_Test Promotion Branch",
			department=department,
		)

		promotion = frappe.get_doc(
			{
				"doctype": "Employee Promotion",
				"employee": employee,
				"promotion_date": getdate(),
				"promotion_details": [
					{
						"property": "Designation",
						"current": "Software Developer",
						"new": "Project Manager",
						"fieldname": "designation",
					}
				],
			}
		).submit()

		history = frappe.get_doc("Employee", employee).internal_work_history[-1]
		self.assertEqual(
			(history.designation, history.branch, history.department),
			("Project Manager", "_Test Promotion Branch", department),
		)

		promotion.cancel()
		self.assertEqual(len(frappe.get_doc("Employee", employee).internal_work_history), 1)


def create_promotion(employee, promotion_date, current, new, revised_ctc=0):
	return frappe.get_doc(
		{
			"doctype": "Employee Promotion",
			"employee": employee,
			"promotion_date": promotion_date,
			"revised_ctc": revised_ctc,
			"promotion_details": [
				{"property": "Designation", "current": current, "new": new, "fieldname": "designation"}
			],
		}
	).submit()


def setup_employee_with_assignment(user):
	employee = make_employee(user, company="_Test Company")
	structure = make_promotion_structure("EP Test Structure")
	assignment = create_salary_structure_assignment(
		employee,
		structure.name,
		from_date=get_first_day(add_months(getdate(), -2)),
		company="_Test Company",
		base=50000,
	)
	return employee, assignment


def make_grades(*grades):
	for grade in grades:
		if not frappe.db.exists("Employee Grade", grade):
			frappe.get_doc({"doctype": "Employee Grade", "__newname": grade}).insert()


def make_department(department_name):
	name = frappe.db.get_value("Department", {"department_name": department_name, "company": "_Test Company"})
	if name:
		return name

	return (
		frappe.get_doc(
			{"doctype": "Department", "department_name": department_name, "company": "_Test Company"}
		)
		.insert()
		.name
	)


def make_promotion_structure(name, extra_earnings=None):
	components = [
		("EP Test Basic", "EPTB", "Earning"),
		("EP Test HRA", "EPTH", "Earning"),
		("EP Test Special", "EPTS", "Earning"),
		("EP Test Bonus", "EPTX", "Earning"),
		("EP Test Employer PF", "EPTE", "Employer Contribution"),
	]
	for component, abbr, component_type in components:
		if not frappe.db.exists("Salary Component", component):
			_make_component(component, abbr, component_type, depends_on_payment_days=0)

	def row(component, abbr, formula=None, amount=0):
		return {
			"salary_component": component,
			"abbr": abbr,
			"amount_based_on_formula": 1 if formula else 0,
			"formula": formula,
			"amount": amount,
			"depends_on_payment_days": 0,
		}

	return make_salary_structure(
		name,
		"Monthly",
		currency="INR",
		earnings=[
			row("EP Test Basic", "EPTB", "base"),
			row("EP Test HRA", "EPTH", "base * 0.5"),
			row("EP Test Special", "EPTS", amount=5000),
			*(extra_earnings or []),
		],
		deductions=[],
		other_details={"employer_contributions": [row("EP Test Employer PF", "EPTE", "EPTB * 0.12")]},
	)


def make_promotion(employee, **values):
	promotion = frappe.get_doc(
		{
			"doctype": "Employee Promotion",
			"employee": employee,
			"promotion_date": getdate(),
			"promotion_details": [
				{
					"property": "Designation",
					"current": "Software Developer",
					"new": "Project Manager",
					"fieldname": "designation",
				}
			],
			**values,
		}
	)
	return promotion.insert()
