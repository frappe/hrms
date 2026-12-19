# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from unittest.mock import patch

import frappe

from hrms.hr.doctype.hr_settings.hr_settings import HRSettings
from hrms.tests.utils import HRMSTestSuite


class TestHRSettings(HRMSTestSuite):
	def test_retirement_age_limits(self):
		settings = frappe.get_doc("HR Settings")

		for age, message in ((-5, "cannot be negative"), (150, "cannot be more than")):
			settings.retirement_age = age
			self.assertRaisesRegex(frappe.ValidationError, message, settings.save)
			settings.reload()

		settings.retirement_age = 60
		settings.save()

	def test_frequency_change_confirmation_is_per_save(self):
		hr_settings = frappe.get_doc("HR Settings")

		with patch.object(HRSettings, "validate_frequency_change") as validate_frequency_change:
			hr_settings.set("__proceed_with_frequency_change", 1)
			hr_settings.save()
			validate_frequency_change.assert_not_called()

			hr_settings = frappe.get_doc("HR Settings")
			hr_settings.save()
			validate_frequency_change.assert_called_once()
