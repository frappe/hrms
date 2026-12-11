# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

<<<<<<< HEAD
from frappe.tests.utils import FrappeTestCase


class TestHRSettings(FrappeTestCase):
	pass
=======
import frappe

from hrms.tests.utils import HRMSTestSuite


class TestHRSettings(HRMSTestSuite):
	def test_retirement_age_cannot_be_negative(self):
		hr_settings = frappe.get_single("HR Settings")
		hr_settings.retirement_age = -5

		self.assertRaises(frappe.NonNegativeError, hr_settings.save)
>>>>>>> a60a75c (fix: do not allow letters or negative numbers in Retirement Age)
