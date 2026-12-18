# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from datetime import date

import frappe

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.leave_allocation.test_leave_allocation import create_leave_allocation
from hrms.hr.doctype.leave_control_panel.leave_control_panel import LeaveControlPanel
from hrms.hr.doctype.leave_period.test_leave_period import create_leave_period
from hrms.hr.doctype.leave_policy.test_leave_policy import create_leave_policy
from hrms.tests.test_utils import create_shared_company
from hrms.tests.utils import HRMSTestSuite


class TestLeaveControlPanel(HRMSTestSuite):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = create_shared_company("Test Leave Control Panel")

	def setUp(self):
		self.create_records()

	def create_records(self):
		self.leave_period = create_leave_period(date(2030, 1, 1), date(2030, 12, 31), self.company)
		self.leave_policy = create_leave_policy(leave_type="Casual Leave", annual_allocation=10)
		self.leave_policy.submit()

		self.emp1 = make_employee(
			"employee1@example.com",
			company=self.company,
		)
		self.emp2 = make_employee(
			"employee2@example.com",
			company=self.company,
		)
		self.emp3 = make_employee(
			"employee3@example.com",
			company=self.company,
		)
		self.emp4 = make_employee(
			"employee4@example.com",
			company=self.company,
			date_of_joining=date(2030, 1, 5),
		)

	def test_allocation_based_on_leave_type(self):
		args = {
			"doctype": "Leave Control Panel",
			"dates_based_on": "Custom Range",
			"from_date": date(2030, 4, 1),
			"to_date": date(2030, 4, 30),
			"allocate_based_on_leave_policy": 0,
			"leave_type": "Sick Leave",
			"no_of_days": 5,
		}
		lcp = LeaveControlPanel(args)
		lcp.allocate_leave([self.emp1, self.emp2])

		leave_allocations = frappe.get_list(
			"Leave Allocation",
			filters={"employee": ["in", [self.emp1, self.emp2]]},
			fields=["leave_type", "total_leaves_allocated", "from_date", "to_date"],
		)
		self.assertEqual(leave_allocations[0], leave_allocations[1])
		self.assertEqual(leave_allocations[0].leave_type, args["leave_type"])
		self.assertEqual(leave_allocations[0].total_leaves_allocated, args["no_of_days"])
		self.assertEqual(leave_allocations[0].from_date, args["from_date"])
		self.assertEqual(leave_allocations[0].to_date, args["to_date"])

	def test_allocation_based_on_leave_policy_assignment(self):
		args = {
			"doctype": "Leave Control Panel",
			"dates_based_on": "Leave Period",
			"leave_period": self.leave_period.name,
			"allocate_based_on_leave_policy": 1,
			"leave_policy": self.leave_policy.name,
		}
		lcp = LeaveControlPanel(args)
		lcp.allocate_leave([self.emp3])

		lpa = frappe.get_value(
			"Leave Policy Assignment",
			{"employee": self.emp3},
			["leave_policy", "leave_period", "effective_from", "effective_to"],
			as_dict=1,
		)
		self.assertEqual(lpa.leave_policy, self.leave_policy.name)
		self.assertEqual(lpa.leave_period, self.leave_period.name)
		self.assertEqual(lpa.effective_from, self.leave_period.from_date)
		self.assertEqual(lpa.effective_to, self.leave_period.to_date)

	def test_allocation_based_on_joining_date(self):
		doj = date(2030, 1, 5)
		to_date = date(2030, 12, 31)

		arg = {
			"doctype": "Leave Control Panel",
			"dates_based_on": "Joining Date",
			"to_date": to_date,
			"allocate_based_on_leave_policy": 1,
			"leave_policy": self.leave_policy.name,
		}

		lcp = LeaveControlPanel(arg)
		lcp.allocate_leave([self.emp4])

		lpa = frappe.get_value(
			"Leave Policy Assignment",
			{"employee": self.emp4},
			["leave_policy", "leave_period", "effective_from", "effective_to"],
			as_dict=1,
		)
		self.assertEqual(lpa.leave_policy, self.leave_policy.name)
		self.assertEqual(lpa.effective_from, doj)
		self.assertEqual(lpa.effective_to, to_date)

	def test_get_employees(self):
		allocation = create_leave_allocation(
			employee=self.emp1,
			leave_type="Casual Leave",
			from_date=self.leave_period.from_date,
			to_date=self.leave_period.to_date,
		)
		allocation.submit()

		args = {
			"doctype": "Leave Control Panel",
			"company": self.company,
			"dates_based_on": "Leave Period",
			"leave_period": self.leave_period.name,
			"allocate_based_on_leave_policy": 1,
			"leave_policy": self.leave_policy.name,
		}
		advanced_filters = [["Employee", "date_of_joining", "<", date(2030, 1, 5)]]
		lcp = LeaveControlPanel(args)
		employees = lcp.get_employees(advanced_filters)
		employee_names = [d.name for d in employees]

		# employee already having an allocation
		self.assertNotIn(self.emp1, employee_names)
		# advanced filter applied
		self.assertNotIn(self.emp4, employee_names)
		self.assertEqual(len(employees), 2)

	def test_employees_joining_after_period_are_not_listed(self):
		future_joiner = make_employee(
			"employee5@example.com",
			company=self.company,
			date_of_joining=date(2031, 2, 1),
		)
		args = {
			"doctype": "Leave Control Panel",
			"company": self.company,
			"dates_based_on": "Leave Period",
			"leave_period": self.leave_period.name,
			"allocate_based_on_leave_policy": 1,
			"leave_policy": self.leave_policy.name,
		}
		employee_names = [d.name for d in LeaveControlPanel(args).get_employees([])]

		self.assertIn(self.emp1, employee_names)
		self.assertNotIn(future_joiner, employee_names)

	def test_allocate_leave_returns_result_and_sets_leave_period(self):
		args = {
			"doctype": "Leave Control Panel",
			"dates_based_on": "Leave Period",
			"leave_period": self.leave_period.name,
			"allocate_based_on_leave_policy": 0,
			"leave_type": "Sick Leave",
			"no_of_days": 5,
		}
		result = LeaveControlPanel(args).allocate_leave([self.emp1])

		self.assertEqual(len(result["success"]), 1)
		self.assertEqual(result["failure"], [])
		self.assertEqual(
			frappe.db.get_value(
				"Leave Allocation", {"employee": self.emp1, "leave_type": "Sick Leave"}, "leave_period"
			),
			self.leave_period.name,
		)
