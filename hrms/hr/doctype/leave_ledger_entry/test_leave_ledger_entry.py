# Copyright (c) 2019, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.utils.data import add_to_date, today

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.leave_ledger_entry.leave_ledger_entry import expire_allocation
from hrms.tests.utils import HRMSTestSuite, make_user


class TestLeaveLedgerEntry(HRMSTestSuite):
	def setUp(self):
		emp_id = make_employee("test_leave_allocation@salary.com", company="_Test Company")
		self.employee = frappe.get_doc("Employee", emp_id)

	def test_expire_allocation(self):
		import json

		allocation = {
			"doctype": "Leave Allocation",
			"__islocal": 1,
			"employee": self.employee.name,
			"employee_name": self.employee.employee_name,
			"leave_type": "_Test Leave Type",
			"from_date": today(),
			"to_date": add_to_date(today(), days=30),
			"new_leaves_allocated": 5,
			"docstatus": 1,
		}

		allocation = frappe.get_doc(allocation).save()

		expire_allocation(json.dumps(allocation.as_dict()))
		allocation.reload()

		self.assertEqual(allocation.expired, 1)

	def test_ledger_entry_cannot_be_created_directly(self):
		ledger = {
			"doctype": "Leave Ledger Entry",
			"employee": self.employee.name,
			"leave_type": "_Test Leave Type",
			"transaction_type": "Leave Allocation",
			"leaves": 5,
			"from_date": today(),
			"to_date": add_to_date(today(), days=30),
			"company": self.employee.company,
			"docstatus": 1,
		}

		user = make_user("test_ledger_entry_employee@example.com", "Employee")
		with self.set_user(user):
			self.assertRaises(frappe.PermissionError, frappe.get_doc(ledger).insert)
