import frappe

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.tests.utils import HRMSTestSuite


class TestEmployeeMaster(HRMSTestSuite):
	def setUp(self):
		self.user = "test_employee_own_record@example.com"
		self.employee = make_employee(self.user, company="_Test Company", create_user_permission=1)
		frappe.get_doc("User", self.user).add_roles("Employee", "Employee Self Service")

	def test_employee_cannot_set_own_approvers(self):
		with self.set_user(self.user):
			for field in ("leave_approver", "expense_approver"):
				doc = frappe.get_doc("Employee", self.employee)
				doc.set(field, self.user)
				self.assertRaises(frappe.PermissionError, doc.save)

		roles = frappe.get_roles(self.user)
		self.assertNotIn("Leave Approver", roles)
		self.assertNotIn("Expense Approver", roles)

	def test_employee_cannot_remove_own_user_permissions(self):
		with self.set_user(self.user):
			doc = frappe.get_doc("Employee", self.employee)
			doc.create_user_permission = 0
			self.assertRaises(frappe.PermissionError, doc.save)

		self.assertTrue(
			frappe.db.exists(
				"User Permission", {"user": self.user, "allow": "Employee", "for_value": self.employee}
			)
		)

	def test_employee_can_update_own_details(self):
		with self.set_user(self.user):
			doc = frappe.get_doc("Employee", self.employee)
			doc.cell_number = "9876543210"
			doc.save()

	def test_hr_can_set_approvers(self):
		approver = "test_employee_approver@example.com"
		make_employee(approver, company="_Test Company")

		doc = frappe.get_doc("Employee", self.employee)
		doc.leave_approver = approver
		doc.save()

		self.assertIn("Leave Approver", frappe.get_roles(approver))
