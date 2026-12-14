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
	def test_retirement_age_limits(self):
		settings = frappe.get_doc("HR Settings")

<<<<<<< HEAD
		self.assertRaises(frappe.NonNegativeError, hr_settings.save)
>>>>>>> a60a75c (fix: do not allow letters or negative numbers in Retirement Age)
=======
		for age, message in ((-5, "cannot be negative"), (150, "cannot be more than")):
			settings.retirement_age = age
			self.assertRaisesRegex(frappe.ValidationError, message, settings.save)
			settings.reload()

		settings.retirement_age = 60
		settings.save()
>>>>>>> 4a63814 (test(hr_settings): test retirement age limits)
