from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from hrms.api import _download_pdf
from hrms.patches.v16_0.set_default_salary_slip_print_format import execute as migrate_default_print_format
from hrms.setup import set_default_salary_slip_print_format


class TestSalarySlipPrintFormat(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.savepoint("salary_slip_print_format")
		self.addCleanup(self.restore_print_format)
		frappe.db.delete("Property Setter", {"doc_type": "Salary Slip", "property": "default_print_format"})
		frappe.db.set_value("DocType", "Salary Slip", "default_print_format", None)
		frappe.clear_cache(doctype="Salary Slip")

	def restore_print_format(self):
		frappe.db.rollback(save_point="salary_slip_print_format")
		frappe.clear_cache(doctype="Salary Slip")

	def test_uses_classic_when_no_default_is_configured(self):
		set_default_salary_slip_print_format()
		migrate_default_print_format()

		self.assertEqual(frappe.get_meta("Salary Slip").default_print_format, "Salary Slip Classic")
		self.assertEqual(
			frappe.db.count(
				"Property Setter", {"doc_type": "Salary Slip", "property": "default_print_format"}
			),
			1,
		)

	def test_preserves_existing_default(self):
		for value in ("Standard", "Salary Slip Detailed"):
			with self.subTest(value=value):
				frappe.make_property_setter(
					{
						"doctype_or_field": "DocType",
						"doctype": "Salary Slip",
						"property": "default_print_format",
						"property_type": "Data",
						"value": value,
					}
				)
				set_default_salary_slip_print_format()
				self.assertEqual(frappe.get_meta("Salary Slip").default_print_format, value)

	def test_employee_app_uses_default_format(self):
		set_default_salary_slip_print_format()
		with (
			patch("frappe.utils.print_format.download_pdf") as download_pdf,
			patch.dict(frappe.local.response, {"filecontent": b"pdf", "type": "application/pdf"}),
		):
			_download_pdf("Salary Slip", "test-slip")
		download_pdf.assert_called_once_with("Salary Slip", "test-slip", format="Salary Slip Classic")

	def test_preserves_an_existing_empty_override(self):
		frappe.make_property_setter(
			{
				"doctype_or_field": "DocType",
				"doctype": "Salary Slip",
				"property": "default_print_format",
				"property_type": "Data",
				"value": "Standard",
			}
		)
		setter = frappe.db.get_value(
			"Property Setter", {"doc_type": "Salary Slip", "property": "default_print_format"}, "name"
		)
		frappe.db.set_value("Property Setter", setter, "value", "")
		frappe.clear_cache(doctype="Salary Slip")
		set_default_salary_slip_print_format()

		self.assertEqual(frappe.db.get_value("Property Setter", setter, "value"), "")
		self.assertFalse(frappe.get_meta("Salary Slip").default_print_format)

	def test_does_not_select_a_disabled_classic_format(self):
		frappe.db.set_value("Print Format", "Salary Slip Classic", "disabled", 1)
		set_default_salary_slip_print_format()

		self.assertFalse(frappe.get_meta("Salary Slip").default_print_format)
