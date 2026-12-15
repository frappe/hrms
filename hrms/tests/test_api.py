import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.api import get_leave_applications, get_shift_requests
from hrms.hr.doctype.leave_type.test_leave_type import create_leave_type
from hrms.hr.doctype.shift_request.test_shift_request import make_shift_request
from hrms.hr.doctype.shift_type.test_shift_type import setup_shift_type


class TestAPI(FrappeTestCase):
	def test_team_requests_include_approved_and_rejected_drafts(self):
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
