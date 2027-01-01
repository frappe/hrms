from datetime import timedelta

import frappe
from frappe.utils import now_datetime

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.api import (
	get_checkin_state,
	get_company_currencies,
	get_expense_approval_details,
	get_holidays_for_employee,
	get_leave_approval_details,
	get_shift_request_approvers,
)
from hrms.hr.doctype.employee_checkin.test_employee_checkin import make_checkin
from hrms.overrides.employee_master import get_timeline_data
from hrms.tests.utils import HRMSTestSuite, make_company_restricted_user
from hrms.utils.holiday_list import get_holiday_list_for_employee


class TestAPI(HRMSTestSuite):
	def test_get_company_currencies_respects_company_scope(self):
		companies = get_company_currencies()
		self.assertIn("_Test Company", companies)
		self.assertIn("_Test Company 1", companies)
		self.assertEqual(
			companies["_Test Company"][0], frappe.db.get_value("Company", "_Test Company", "default_currency")
		)

		user = "test_scoped_employee@example.com"
		make_employee(user, company="_Test Company")
		make_company_restricted_user(user, "_Test Company", role="Employee")
		frappe.set_user(user)
		try:
			companies = get_company_currencies()
		finally:
			frappe.set_user("Administrator")

		self.assertEqual(list(companies), ["_Test Company"])

	def test_get_timeline_data_only_for_employee(self):
		employee = make_employee("test_timeline_employee@example.com", company="_Test Company")
		self.assertIn("timeline_data", get_timeline_data("Employee", employee))
		self.assertRaises(frappe.ValidationError, get_timeline_data, "Company", "_Test Company")

	def test_employee_can_load_own_holidays_and_approvers(self):
		user = "test_pwa_employee@example.com"
		employee = make_employee(user, company="_Test Company")
		self.assertTrue(frappe.db.get_value("Employee", employee, "department"))
		self.assertTrue(get_holiday_list_for_employee(employee, raise_exception=False))

		frappe.set_user(user)
		try:
			self.assertIsInstance(get_holidays_for_employee(employee), list)
			self.assertIn("department_approvers", get_leave_approval_details(employee))
			self.assertIn("department_approvers", get_expense_approval_details(employee))
			get_shift_request_approvers(employee)
		finally:
			frappe.set_user("Administrator")

	def test_team_requests_include_approved_and_rejected_drafts(self):
		from frappe.utils import add_days, nowdate

		from hrms.api import get_leave_applications, get_shift_requests
		from hrms.hr.doctype.leave_type.test_leave_type import create_leave_type
		from hrms.hr.doctype.shift_request.test_shift_request import make_shift_request
		from hrms.hr.doctype.shift_type.test_shift_type import setup_shift_type

		approver = "Administrator"
		approver_employee = make_employee("test_team_requests_approver@example.com", company="_Test Company")
		employee = make_employee("test_team_requests_employee@example.com", company="_Test Company")
		frappe.db.set_value("Employee", employee, "shift_request_approver", approver)
		setup_shift_type(shift_type="Day Shift")
		leave_type = create_leave_type(leave_type_name="_Test Team Requests LWP", is_lwp=1).name

		def make_leave_application(status, from_date):
			return frappe.get_doc(
				doctype="Leave Application",
				employee=employee,
				leave_type=leave_type,
				from_date=from_date,
				to_date=from_date,
				leave_approver=approver,
				status=status,
			).insert()

		# an approved or rejected request stays a draft until the approver submits it
		pending_shifts, pending_leaves = [], []
		for i, (shift_status, leave_status) in enumerate(
			[("Draft", "Open"), ("Approved", "Approved"), ("Rejected", "Rejected")]
		):
			from_date = add_days(nowdate(), 10 * i)
			pending_shifts.append(
				make_shift_request(
					approver=approver,
					employee=employee,
					status=shift_status,
					from_date=from_date,
					to_date=from_date,
					do_not_submit=1,
				).name
			)
			pending_leaves.append(make_leave_application(leave_status, from_date).name)

		submitted_shift = make_shift_request(
			approver=approver,
			employee=employee,
			from_date=add_days(nowdate(), 40),
			to_date=add_days(nowdate(), 40),
		).name
		withdrawn_leave = make_leave_application("Open", add_days(nowdate(), 50))
		withdrawn_leave.db_set("status", "Cancelled")

		shifts = {
			d.name for d in get_shift_requests(approver_employee, approver_id=approver, for_approval=True)
		}
		self.assertLessEqual(set(pending_shifts), shifts)
		self.assertNotIn(submitted_shift, shifts)

		leaves = {
			d.name for d in get_leave_applications(approver_employee, approver_id=approver, for_approval=True)
		}
		self.assertLessEqual(set(pending_leaves), leaves)
		self.assertNotIn(withdrawn_leave.name, leaves)

	def test_get_checkin_state(self):
		user = "test_checkin_state@example.com"
		employee = make_employee(user, company="_Test Company")
		time = now_datetime().replace(microsecond=0)

		def get_state():
			frappe.set_user(user)
			try:
				return get_checkin_state()
			finally:
				frappe.set_user("Administrator")

		self.assertEqual(get_state(), {"last_log": None, "next_log_type": "IN"})

		make_checkin(employee, time - timedelta(hours=8), log_type="IN")
		state = get_state()
		self.assertEqual(state["last_log"].log_type, "IN")
		self.assertEqual(state["next_log_type"], "OUT")

		make_checkin(employee, time - timedelta(hours=4), log_type="OUT")
		self.assertEqual(get_state()["next_log_type"], "IN")

		# same time: the log created last wins
		make_checkin(employee, time, log_type="IN")
		make_checkin(employee, time, log_type="OUT")
		state = get_state()
		self.assertEqual(state["last_log"].log_type, "OUT")
		self.assertEqual(state["next_log_type"], "IN")

		# another employee's logs are not used
		other_employee = make_employee("test_checkin_state_other@example.com", company="_Test Company")
		make_checkin(other_employee, time + timedelta(hours=1), log_type="IN")
		self.assertEqual(get_state()["next_log_type"], "IN")

		frappe.set_user("Administrator")
		self.assertRaisesRegex(frappe.PermissionError, "Employee not found", get_checkin_state)
