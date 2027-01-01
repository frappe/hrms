import frappe
from frappe.utils import add_days, getdate

from erpnext.setup.doctype.employee.employee import InactiveEmployeeStatusError
from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.api.roster import (
	FILTER_DOCTYPES,
	break_shift,
	get_permitted_filter_doctypes,
	get_shifts,
	insert_shift,
)
from hrms.hr.doctype.shift_assignment.shift_assignment import OverlappingShiftError
from hrms.hr.doctype.shift_schedule.shift_schedule import get_or_insert_shift_schedule
from hrms.tests.utils import HRMSTestSuite


class TestRoster(HRMSTestSuite):
	def test_get_shifts_returns_shift_type_details(self):
		date = getdate()
		employee_name = f"_Test Roster Employee {frappe.generate_hash(length=8)}"
		employee = create_employee(employee_name)
		shift_type = create_shift_type(
			f"_Test Roster Shift {frappe.generate_hash(length=8)}",
			start_time="10:00:00",
			end_time="18:00:00",
			color="Violet",
		)
		shift_assignment = create_shift_assignment(shift_type.name, employee.name, date)

		shifts = get_shifts(add_days(date, -1), add_days(date, 1), {"employee_name": employee_name}, {})

		self.assertEqual(len(shifts[employee.name]), 1)
		self.assertEqual(shifts[employee.name][0]["name"], shift_assignment.name)
		self.assertEqual(str(shifts[employee.name][0]["start_time"]), "10:00:00")
		self.assertEqual(str(shifts[employee.name][0]["end_time"]), "18:00:00")
		self.assertEqual(shifts[employee.name][0]["color"], "Violet")

	def test_insert_shift_merges_assignment_without_shift_location(self):
		employee = create_employee(f"_Test Roster Location {frappe.generate_hash(length=8)}").name
		shift_type = create_shift_type(
			f"_Test Location Shift {frappe.generate_hash(length=8)}", "09:00:00", "18:00:00", "Blue"
		).name
		assignment = make_shift_assignment(employee, shift_type, "2027-11-01", "2027-11-04")

		insert_shift(employee, "_Test Company", shift_type, "2027-11-05", "2027-11-05", "Active", "")
		insert_shift(employee, "_Test Company", shift_type, "2027-11-06", "2027-11-06", "Active", None)

		self.assertEqual(str(assignment.reload().end_date), "2027-11-06")
		self.assertEqual(frappe.db.count("Shift Assignment", {"employee": employee}), 1)

	def test_insert_shift_skips_draft_and_scheduled_assignments(self):
		employee = create_employee(f"_Test Roster Adjacent {frappe.generate_hash(length=8)}").name
		shift_type = create_shift_type(
			f"_Test Adjacent Shift {frappe.generate_hash(length=8)}", "09:00:00", "18:00:00", "Red"
		).name
		draft = make_shift_assignment(employee, shift_type, "2027-11-01", "2027-11-04", submit=False)
		submitted = make_shift_assignment(employee, shift_type, "2027-11-06", "2027-11-09")
		scheduled = make_shift_assignment(
			employee,
			shift_type,
			"2027-11-11",
			"2027-11-14",
			shift_schedule_assignment=make_shift_schedule_assignment(employee, shift_type),
		)

		insert_shift(employee, "_Test Company", shift_type, "2027-11-05", "2027-11-05", "Active")
		insert_shift(employee, "_Test Company", shift_type, "2027-11-15", "2027-11-15", "Active")

		draft.reload()
		self.assertEqual((draft.docstatus, str(draft.end_date)), (0, "2027-11-04"))
		self.assertEqual(str(submitted.reload().start_date), "2027-11-05")
		self.assertEqual(str(scheduled.reload().end_date), "2027-11-14")
		self.assertTrue(
			frappe.db.exists(
				"Shift Assignment",
				{
					"employee": employee,
					"start_date": "2027-11-15",
					"shift_schedule_assignment": ["is", "not set"],
					"docstatus": 1,
				},
			)
		)

	def test_break_shift_keeps_shift_schedule_assignment(self):
		employee = create_employee(f"_Test Roster Break {frappe.generate_hash(length=8)}").name
		shift_type = create_shift_type(
			f"_Test Break Shift {frappe.generate_hash(length=8)}", "09:00:00", "18:00:00", "Green"
		).name
		shift_schedule_assignment = make_shift_schedule_assignment(employee, shift_type)
		assignment = make_shift_assignment(
			employee,
			shift_type,
			"2027-11-01",
			"2027-11-05",
			shift_schedule_assignment=shift_schedule_assignment,
		)

		break_shift(assignment.name, "2027-11-03")

		self.assertEqual(
			frappe.db.get_value(
				"Shift Assignment",
				{"employee": employee, "start_date": "2027-11-04", "docstatus": 1},
				"shift_schedule_assignment",
			),
			shift_schedule_assignment,
		)

	def test_insert_shift_ignores_cancelled_assignment(self):
		"""Cancelled Shift Assignments should not block or be mutated by insert_shift."""
		employee_name = f"_Test Roster Cancel {frappe.generate_hash(length=8)}"
		employee = create_employee(employee_name)
		shift_type = create_shift_type(
			f"_Test Cancel Shift {frappe.generate_hash(length=8)}",
			start_time="08:00:00",
			end_time="17:00:00",
			color="Red",
		)

		# Create a shift assignment with a date range, submit it, then cancel it
		original = frappe.get_doc(
			{
				"doctype": "Shift Assignment",
				"employee": employee.name,
				"company": "_Test Company",
				"shift_type": shift_type.name,
				"start_date": "2026-07-01",
				"end_date": "2026-07-10",
			}
		)
		original.submit()
		original.cancel()
		original.reload()
		self.assertEqual(original.docstatus, 2)
		original_end_date = original.end_date

		# Attempt to insert an adjacent shift (Jul 11 = day after Jul 10)
		insert_shift(
			employee=employee.name,
			company="_Test Company",
			shift_type=shift_type.name,
			start_date="2026-07-11",
			end_date="2026-07-20",
			status="Active",
		)

		# The cancelled record must remain untouched
		original.reload()
		self.assertEqual(original.end_date, original_end_date)

		# A new, non-cancelled assignment must exist for the new range
		new_assignment = frappe.db.exists(
			"Shift Assignment",
			{
				"employee": employee.name,
				"start_date": "2026-07-11",
				"end_date": "2026-07-20",
				"docstatus": ["!=", 2],
			},
		)
		self.assertTrue(new_assignment)

	@HRMSTestSuite.change_settings("HR Settings", {"allow_multiple_shift_assignments": 1})
	def test_insert_shift_validates_dates_added_to_adjacent_assignment(self):
		employee = create_employee(f"_Test Roster Overlap {frappe.generate_hash(length=8)}").name
		morning = create_shift_type(
			f"_Test Morning {frappe.generate_hash(length=8)}", "09:00:00", "18:00:00", "Blue"
		).name
		afternoon = create_shift_type(
			f"_Test Afternoon {frappe.generate_hash(length=8)}", "14:00:00", "21:00:00", "Red"
		).name

		before = submit_shift_assignment(employee, morning, "2027-12-14", "2027-12-17")
		after = submit_shift_assignment(employee, morning, "2027-12-22", "2027-12-24")
		submit_shift_assignment(employee, afternoon, "2027-12-18", "2027-12-18")
		submit_shift_assignment(employee, afternoon, "2027-12-21", "2027-12-21")

		for date in ("2027-12-18", "2027-12-21"):
			with self.subTest(date=date):
				self.assertRaises(
					OverlappingShiftError,
					insert_shift,
					employee,
					"_Test Company",
					morning,
					date,
					date,
					"Active",
				)

		self.assertEqual(str(before.reload().end_date), "2027-12-17")
		self.assertEqual(str(after.reload().start_date), "2027-12-22")

	def test_insert_shift_validates_employee_and_dates_before_extending(self):
		employee = create_employee(f"_Test Roster Extend {frappe.generate_hash(length=8)}").name
		shift_type = create_shift_type(
			f"_Test Extend Shift {frappe.generate_hash(length=8)}", "09:00:00", "18:00:00", "Green"
		).name
		assignment = submit_shift_assignment(employee, shift_type, "2027-12-01", "2027-12-04")

		self.assertRaises(
			frappe.ValidationError,
			insert_shift,
			employee,
			"_Test Company",
			shift_type,
			"2027-12-05",
			"2027-12-03",
			"Active",
		)

		frappe.db.set_value("Employee", employee, "status", "Inactive")
		self.assertRaises(
			InactiveEmployeeStatusError,
			insert_shift,
			employee,
			"_Test Company",
			shift_type,
			"2027-12-05",
			"2027-12-05",
			"Active",
		)
		self.assertEqual(str(assignment.reload().end_date), "2027-12-04")

	def test_insert_shift_merges_adjacent_assignments(self):
		employee = create_employee(f"_Test Roster Merge {frappe.generate_hash(length=8)}").name
		shift_type = create_shift_type(
			f"_Test Merge Shift {frappe.generate_hash(length=8)}", "09:00:00", "18:00:00", "Orange"
		).name
		before = submit_shift_assignment(employee, shift_type, "2027-12-01", "2027-12-04")
		after = submit_shift_assignment(employee, shift_type, "2027-12-06", "2027-12-09")

		insert_shift(employee, "_Test Company", shift_type, "2027-12-05", "2027-12-05", "Active")

		self.assertEqual(str(before.reload().end_date), "2027-12-09")
		self.assertFalse(frappe.db.exists("Shift Assignment", after.name))

	def test_permitted_filter_doctypes(self):
		"""The roster loads only filters the user can list, so a user without HR roles
		gets no permission errors from filter doctypes like Branch and Designation."""
		self.assertEqual(get_permitted_filter_doctypes(), list(FILTER_DOCTYPES))

		user = "roster_filters@test.com"
		make_employee(user, company="_Test Company")
		self.assertNotIn("HR User", frappe.get_roles(user))

		frappe.set_user(user)
		self.addCleanup(frappe.set_user, "Administrator")
		permitted = get_permitted_filter_doctypes()

		self.assertNotIn("Branch", permitted)
		self.assertNotIn("Designation", permitted)
		self.assertIn("Shift Type", permitted)
		for doctype in permitted:
			frappe.get_list(doctype, fields=["name"], limit=1)

	def test_insert_shift_merge_is_validated(self):
		from hrms.hr.doctype.shift_assignment.shift_assignment import MultipleShiftError

		employee = create_employee(f"_Test Roster Merge {frappe.generate_hash(length=8)}")
		day = create_shift_type(
			f"_Test Merge Day {frappe.generate_hash(length=8)}", "09:00:00", "17:00:00", "Blue"
		)
		mid = create_shift_type(
			f"_Test Merge Mid {frappe.generate_hash(length=8)}", "12:00:00", "20:00:00", "Red"
		)
		first = create_shift_assignment(day.name, employee.name, "2026-11-02")
		create_shift_assignment(mid.name, employee.name, "2026-11-04")

		frappe.db.set_single_value("HR Settings", "allow_multiple_shift_assignments", 0)
		frappe.db.savepoint("before_merge")
		self.assertRaises(
			MultipleShiftError,
			insert_shift,
			employee.name,
			"_Test Company",
			day.name,
			"2026-11-03",
			"2026-11-04",
			"Active",
		)
		frappe.db.rollback(save_point="before_merge")

		insert_shift(employee.name, "_Test Company", day.name, "2026-11-03", "2026-11-03", "Active")
		first.reload()
		self.assertEqual(str(first.end_date), "2026-11-03")


def create_employee(employee_name: str):
	create_company()
	if not frappe.db.exists("Gender", "Female"):
		frappe.get_doc({"doctype": "Gender", "gender": "Female"}).insert()

	return frappe.get_doc(
		{
			"doctype": "Employee",
			"first_name": employee_name,
			"company": "_Test Company",
			"gender": "Female",
			"date_of_birth": "1990-01-01",
			"date_of_joining": "2020-01-01",
			"status": "Active",
		}
	).insert()


def create_company():
	if frappe.db.exists("Company", "_Test Company"):
		return

	frappe.get_doc(
		{
			"doctype": "Company",
			"company_name": "_Test Company",
			"default_currency": "INR",
			"country": "India",
		}
	).insert()


def create_shift_type(shift_type: str, start_time: str, end_time: str, color: str):
	return frappe.get_doc(
		{
			"doctype": "Shift Type",
			"__newname": shift_type,
			"start_time": start_time,
			"end_time": end_time,
			"color": color,
		}
	).insert()


def make_shift_assignment(
	employee: str,
	shift_type: str,
	start_date: str,
	end_date: str,
	submit: bool = True,
	shift_schedule_assignment: str | None = None,
):
	shift_assignment = frappe.get_doc(
		{
			"doctype": "Shift Assignment",
			"employee": employee,
			"company": "_Test Company",
			"shift_type": shift_type,
			"start_date": start_date,
			"end_date": end_date,
			"shift_schedule_assignment": shift_schedule_assignment,
		}
	)
	if submit:
		shift_assignment.submit()
	else:
		shift_assignment.insert()
	return shift_assignment


def make_shift_schedule_assignment(employee: str, shift_type: str) -> str:
	return (
		frappe.get_doc(
			{
				"doctype": "Shift Schedule Assignment",
				"shift_schedule": get_or_insert_shift_schedule(shift_type, "Every Week", ["Monday"]),
				"employee": employee,
				"company": "_Test Company",
				"shift_status": "Active",
				"enabled": 0,
			}
		)
		.insert()
		.name
	)


def create_shift_assignment(shift_type: str, employee: str, date: str):
	shift_assignment = frappe.get_doc(
		{
			"doctype": "Shift Assignment",
			"employee": employee,
			"company": "_Test Company",
			"shift_type": shift_type,
			"start_date": date,
			"end_date": date,
		}
	)
	shift_assignment.submit()
	return shift_assignment


def submit_shift_assignment(employee: str, shift_type: str, start_date: str, end_date: str):
	shift_assignment = frappe.get_doc(
		{
			"doctype": "Shift Assignment",
			"employee": employee,
			"company": "_Test Company",
			"shift_type": shift_type,
			"start_date": start_date,
			"end_date": end_date,
		}
	)
	shift_assignment.submit()
	return shift_assignment
