# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.tests.utils import FrappeTestCase


class TestHRSettings(FrappeTestCase):
	def test_retirement_age_limits(self):
		settings = frappe.get_doc("HR Settings")

		for age, message in ((-5, "cannot be negative"), (150, "cannot be more than")):
			settings.retirement_age = age
			self.assertRaisesRegex(frappe.ValidationError, message, settings.save)
			settings.reload()

		settings.retirement_age = 60
		settings.save()
