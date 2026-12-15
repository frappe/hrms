import frappe
from frappe.utils import getdate

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.employee_checkin.test_employee_checkin import make_checkin
from hrms.hr.doctype.holiday_list_assignment.test_holiday_list_assignment import (
	create_holiday_list_assignment,
)
from hrms.hr.gantt import get_employee_days_off
from hrms.payroll.doctype.salary_slip.test_salary_slip import make_holiday_list
from hrms.tests.utils import HRMSTestSuite


class TestGantt(HRMSTestSuite):
	def test_weekends_are_off_after_the_holiday_list_ends(self):
		holiday_list = make_holiday_list(
			list_name="_Test Gantt Holidays", from_date="2030-01-01", to_date="2030-06-30"
		)
		employee = make_employee("test_gantt@example.com", company="_Test Company")
		create_holiday_list_assignment("Employee", employee, holiday_list, from_date="2030-01-01")
		checkin = make_checkin(employee, "2030-06-25 09:00:00")
		frappe.get_doc("User", "test_gantt@example.com").add_roles("HR User")

		with self.set_user("test_gantt@example.com"):
			off = get_employee_days_off(
				"Employee Checkin", getdate("2030-06-24"), getdate("2030-07-07"), [checkin.name]
			)

		self.assertEqual(
			off[checkin.name],
			[
				# only the list's Sunday, while it covers the days
				{"from": "2030-06-30", "to": "2030-06-30"},
				{"from": "2030-07-06", "to": "2030-07-07"},
			],
		)
