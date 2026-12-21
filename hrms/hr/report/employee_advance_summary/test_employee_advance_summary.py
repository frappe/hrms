import frappe

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.employee_advance.test_employee_advance import make_employee_advance
from hrms.hr.report.employee_advance_summary.employee_advance_summary import execute
from hrms.tests.utils import HRMSTestSuite


class TestEmployeeAdvanceSummary(HRMSTestSuite):
	def setUp(self):
		self.user = "advance_summary_employee@example.com"
		self.employee = make_employee(self.user, company="_Test Company", create_user_permission=1)
		self.colleague = make_employee("advance_summary_colleague@example.com", company="_Test Company")

		self.advance = make_employee_advance(self.employee).name
		self.colleague_advance = make_employee_advance(self.colleague).name

	def test_report_shows_only_permitted_advances(self):
		with self.set_user(self.user):
			rows = execute(frappe._dict(company="_Test Company"))[1]
			self.assertEqual({row.name for row in rows if row.get("name")}, {self.advance})

			rows = execute(frappe._dict(company="_Test Company", group_by="Employee"))[1]
			titles = {row.title for row in rows}
			self.assertIn(self.advance, titles)
			self.assertNotIn(self.colleague_advance, titles)
			self.assertFalse([title for title in titles if self.colleague in str(title)])

		rows = execute(frappe._dict(company="_Test Company"))[1]
		self.assertTrue({self.advance, self.colleague_advance} <= {row.name for row in rows})
