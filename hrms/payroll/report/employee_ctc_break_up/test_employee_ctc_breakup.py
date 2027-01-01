from unittest.mock import patch

import frappe
from frappe.utils import add_months, flt, get_first_day, get_year_start, getdate

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.payroll.doctype.employee_tax_exemption_declaration.test_employee_tax_exemption_declaration import (
	create_payroll_period,
)
from hrms.payroll.doctype.salary_slip.salary_slip import SalarySlip
from hrms.payroll.doctype.salary_structure.test_salary_structure import (
	create_salary_structure_assignment,
	make_salary_structure,
)
from hrms.payroll.doctype.salary_structure_assignment.salary_structure_assignment import PERIODS_PER_YEAR
from hrms.payroll.report.employee_ctc_break_up.employee_ctc_break_up import (
	SalaryBreakupReport,
	execute,
	validate_employee_access,
)
from hrms.tests.utils import HRMSTestSuite, make_company_restricted_user


class TestEmployeeCTCBreakup(HRMSTestSuite):
	"""
	`make_salary_structure` has the following setup
	    Earning Components:
	        - Basic (base set in salary structure assignment)
	        - HRA (fixed 3000)
	        - Special Allowance (base/2)
	    Deduction Components:
	        - Professional Tax (fixed 200)
	    Income Tax Details (only applicable if test_tax is set to True in salary structure):
	        - Slabs
	            - 0 to 250000: 0%
	            - 250000 to 500000: 5% if annual taxable income exceeds 50000 else 0%
	            - 500000 to 1000000: 20%
	            - Above 1000000: 30%
	        - Tax exemption of 50000
	        - 4% cess
	"""

	def test_ctc_summary_cards(self):
		test_data = {
			"Monthly": {
				# if
				"ctc": 1116000,
				"base": 60000,
				"currency": "INR",
				# test
				"annual_ctc": "₹ 1,116,000.00",
				"per_cycle_ctc": 93000,
				"gross_pay": 93000,
				"net_pay": 92800,  # gross pay - professional tax
			},
			"Fortnightly": {
				# if
				"ctc": 648000,
				"base": 16000,
				"currency": "USD",
				# test
				"annual_ctc": "$ 648,000.00",
				"per_cycle_ctc": 24923.08,
				"gross_pay": 27000,
				"net_pay": 26800,  # gross pay - professional tax
			},
		}

		for payroll_frequency, data in test_data.items():
			employee = make_employee(f"test_ctc{payroll_frequency}@example.com", company="_Test Company")
			salary_structure = make_salary_structure(
				"Test CTC Breakup", payroll_frequency=payroll_frequency, currency=data.get("currency")
			)
			salary_structure_assignment = create_salary_structure_assignment(
				employee, salary_structure.name, base=data.get("base"), currency=data.get("currency")
			)
			salary_structure_assignment.db_set("ctc", data.get("ctc"))

			ctc_breakup = SalaryBreakupReport(employee, salary_structure_assignment.name)

			self.assertEqual(ctc_breakup.format_currency(ctc_breakup.ctc), data["annual_ctc"])
			self.assertEqual(ctc_breakup.get_per_cycle_ctc(), data["per_cycle_ctc"])
			self.assertEqual(ctc_breakup.gross_pay, data["gross_pay"])
			self.assertEqual(ctc_breakup.net_pay, data["net_pay"])
			self.assertEqual(ctc_breakup.cycle_multiplier, PERIODS_PER_YEAR[payroll_frequency])

	def test_ctc_breakup_of_an_earlier_assignment(self):
		employee = make_employee("test_ctc_promotion@example.com", company="_Test Company")
		salary_structure = make_salary_structure(
			"Test CTC Breakup", payroll_frequency="Monthly", currency="INR"
		)
		year_start = get_year_start(getdate())
		first_assignment = create_salary_structure_assignment(
			employee, salary_structure.name, base=60000, currency="INR", from_date=year_start
		)
		create_salary_structure_assignment(
			employee,
			salary_structure.name,
			base=75000,
			currency="INR",
			from_date=add_months(year_start, 1),
			allow_duplicate=True,
		)

		frappe.flags.posting_date = add_months(year_start, 2)
		self.addCleanup(frappe.flags.pop, "posting_date", None)
		ctc_breakup = SalaryBreakupReport(employee, first_assignment.name)

		# Basic (base) + HRA (3000) + Special Allowance (base/2) of the first assignment
		self.assertEqual(ctc_breakup.gross_pay, 93000)

	def test_income_tax_net_pay_calculation_at_the_start_of_payroll_period(self):
		employee = make_employee("test_ctc@example.com", company="_Test Company")
		salary_structure = make_salary_structure(
			"Test CTC Breakup with Tax", payroll_frequency="Monthly", currency="INR", test_tax=True
		)
		salary_structure_assignment = create_salary_structure_assignment(
			employee, salary_structure.name, base=60000, currency="INR", from_date=get_year_start(getdate())
		)
		salary_structure_assignment.ctc = 1116000
		salary_structure_assignment.save()

		"""With the given setup, the annual tax will be,
            taxable_income = 1116000 (total earnings) - 2400 (Professional Tax) - 50000 (Tax Exemption) = 1063600
            Tax amount = 12500 (5% of 250000) + 100000 (20% of 500000) + 19080(30% of 63600) = 131580
            Cess = 4% of tax = 5263.2
            Total tax amount = 136843.2
            Monthly tax = flt(136843.25 / 12) = 11404
            Monthly net pay = Gross pay - Professional Tax - Monthly tax = 93000 - 200 - 11404 = 81396
        """
		monthly_income_tax = 11404
		annual_tax = flt(monthly_income_tax * 12, 2)
		frappe.flags.posting_date = get_year_start(getdate())
		ctc_breakup = SalaryBreakupReport(employee, salary_structure_assignment.name)
		self.assertEqual(ctc_breakup.net_pay, 81396)
		ctc_breakup.get_data()
		income_tax_row = ctc_breakup.tax_components[-1]
		self.assertEqual(income_tax_row.get("per_cycle"), monthly_income_tax)
		self.assertEqual(income_tax_row.get("annual"), annual_tax)

	def test_income_tax_net_pay_calculation_at_the_end_of_payroll_period(self):
		employee = make_employee("test_ctc@example.com", company="_Test Company")
		salary_structure = make_salary_structure(
			"Test CTC Breakup with Tax", payroll_frequency="Monthly", currency="INR", test_tax=True
		)
		salary_structure_assignment = create_salary_structure_assignment(
			employee, salary_structure.name, base=60000, currency="INR", from_date=get_year_start(getdate())
		)
		salary_structure_assignment.ctc = 1116000
		salary_structure_assignment.save()

		"""With the given setup, the annual tax will be for last two months,
            taxable_income = 186000 (total earnings) - 400 (Professional Tax) - 50000 (Tax Exemption) = 135600
            Tax amount = 0 (taxable earning < 250000)
            Monthly net pay = Gross pay - Professional Tax - Monthly tax = 93000 - 200 - 11404 = 81396
        """
		monthly_income_tax = annual_tax = 0

		frappe.flags.posting_date = add_months(get_year_start(getdate()), 10)
		ctc_breakup = SalaryBreakupReport(employee, salary_structure_assignment.name)
		self.assertEqual(ctc_breakup.net_pay, 92800)
		ctc_breakup.get_data()
		income_tax_row = ctc_breakup.tax_components[-1]
		self.assertEqual(income_tax_row.get("per_cycle"), monthly_income_tax)
		self.assertEqual(income_tax_row.get("annual"), annual_tax)

	def test_report(self):
		employee = make_employee("test_ctc@example.com", company="_Test Company")
		salary_structure = make_salary_structure(
			"Test CTC Breakup with Tax", payroll_frequency="Monthly", currency="INR", test_tax=True
		)
		salary_structure_assignment = create_salary_structure_assignment(
			employee, salary_structure.name, base=60000, currency="INR", from_date=get_year_start(getdate())
		)
		salary_structure_assignment.ctc = 1116000
		salary_structure_assignment.save()
		frappe.flags.posting_date = get_year_start(getdate())
		ctc_breakup = SalaryBreakupReport(employee, salary_structure_assignment.name)
		data = ctc_breakup.get_data()
		self.assertEqual(len(data), 12)

		earning_components = ctc_breakup.earning_components
		deduction_components = ctc_breakup.deduction_components
		tax_components = ctc_breakup.tax_components
		employer_contribution_components = ctc_breakup.employer_contribution_components
		net_pay_row = ctc_breakup.total_net_earnings
		gross_pay_row = ctc_breakup.total_gross_earnings

		earning_components_totals = earning_components[0]
		self.assertEqual(earning_components_totals.get("salary_component"), "Earnings")
		self.assertEqual(earning_components_totals.get("type"), "")
		self.assertEqual(earning_components_totals.get("formula"), "")
		self.assertEqual(earning_components_totals.get("per_cycle"), 93000)
		self.assertEqual(earning_components_totals.get("annual"), 1116000)
		self.assertEqual(earning_components_totals.get("percent_of_ctc"), 100)

		basic_earning_component = earning_components[1]
		self.assertEqual(basic_earning_component.get("salary_component"), "Basic Salary (BS)")
		self.assertEqual(basic_earning_component.get("type"), "Formula")
		self.assertEqual(basic_earning_component.get("formula"), "base")
		self.assertEqual(basic_earning_component.get("per_cycle"), 60000)
		self.assertEqual(basic_earning_component.get("annual"), 720000)
		self.assertEqual(basic_earning_component.get("percent_of_ctc"), 64.52)

		hra_earning_component = earning_components[2]
		self.assertEqual(hra_earning_component.get("salary_component"), "HRA (H)")
		self.assertEqual(hra_earning_component.get("type"), "Fixed")
		self.assertEqual(hra_earning_component.get("formula"), 3000)
		self.assertEqual(hra_earning_component.get("per_cycle"), 3000)
		self.assertEqual(hra_earning_component.get("annual"), 36000)
		self.assertEqual(hra_earning_component.get("percent_of_ctc"), 3.23)

		special_allowance_earning_component = earning_components[3]
		self.assertEqual(
			special_allowance_earning_component.get("salary_component"), "Special Allowance (SA)"
		)
		self.assertEqual(special_allowance_earning_component.get("type"), "Formula")
		self.assertEqual(special_allowance_earning_component.get("formula"), "BS\n*.5")
		self.assertEqual(special_allowance_earning_component.get("per_cycle"), 30000)
		self.assertEqual(special_allowance_earning_component.get("annual"), 360000)
		self.assertEqual(special_allowance_earning_component.get("percent_of_ctc"), 32.26)

		deduction_components_totals = deduction_components[0]
		self.assertEqual(deduction_components_totals.get("salary_component"), "Deductions")
		self.assertEqual(deduction_components_totals.get("type"), "")
		self.assertEqual(deduction_components_totals.get("formula"), "")
		self.assertEqual(deduction_components_totals.get("per_cycle"), 200)
		self.assertEqual(deduction_components_totals.get("annual"), 2400)
		self.assertEqual(deduction_components_totals.get("percent_of_ctc"), 0.22)

		professional_tax_deduction_component = deduction_components[1]
		self.assertEqual(
			professional_tax_deduction_component.get("salary_component"), "Professional Tax (PT)"
		)
		self.assertEqual(professional_tax_deduction_component.get("type"), "Fixed")
		self.assertEqual(professional_tax_deduction_component.get("formula"), 200)
		self.assertEqual(professional_tax_deduction_component.get("per_cycle"), 200)
		self.assertEqual(professional_tax_deduction_component.get("annual"), 2400)
		self.assertEqual(professional_tax_deduction_component.get("percent_of_ctc"), 0.22)

		tax_components_totals = tax_components[0]
		self.assertEqual(tax_components_totals.get("salary_component"), "Tax Deductions")
		self.assertEqual(tax_components_totals.get("type"), "")
		self.assertEqual(tax_components_totals.get("formula"), "")
		self.assertEqual(tax_components_totals.get("per_cycle"), 11404)
		self.assertEqual(tax_components_totals.get("annual"), 136848)
		self.assertEqual(tax_components_totals.get("percent_of_ctc"), 12.26)

		self.assertEqual(net_pay_row[0].get("salary_component"), "Total Net Earnings")
		self.assertEqual(net_pay_row[0].get("per_cycle"), 81396)
		self.assertEqual(net_pay_row[0].get("annual"), 976752)
		self.assertEqual(net_pay_row[0].get("percent_of_ctc"), 87.52)

		self.assertEqual(gross_pay_row[0].get("salary_component"), "Total Gross Earnings")
		self.assertEqual(gross_pay_row[0].get("per_cycle"), 93000)
		self.assertEqual(gross_pay_row[0].get("annual"), 1116000)
		self.assertEqual(gross_pay_row[0].get("percent_of_ctc"), 100)

		self.assertEqual(len(employer_contribution_components), 1)
		self.assertEqual(
			employer_contribution_components[0].get("salary_component"), "Employer Contributions"
		)
		self.assertEqual(employer_contribution_components[0].get("per_cycle"), 0)
		self.assertEqual(employer_contribution_components[0].get("annual"), 0)

		self.assertEqual(
			flt(
				basic_earning_component.get("percent_of_ctc")
				+ hra_earning_component.get("percent_of_ctc")
				+ special_allowance_earning_component.get("percent_of_ctc"),
				0,
			),
			earning_components_totals.get("percent_of_ctc"),
		)
		self.assertEqual(
			professional_tax_deduction_component.get("percent_of_ctc"),
			deduction_components_totals.get("percent_of_ctc"),
		)
		self.assertEqual(
			net_pay_row[0].get("percent_of_ctc")
			+ tax_components_totals.get("percent_of_ctc")
			+ deduction_components_totals.get("percent_of_ctc"),
			earning_components_totals.get("percent_of_ctc"),
		)

	def test_employer_contributions_section(self):
		employee = make_employee("test_ctc@example.com", company="_Test Company")

		for component, abbr, depends_on_payment_days in (
			("Test CTC Employer PF", "TCEPF", 1),
			("Test CTC Employer NPS", "TCENPS", 0),
		):
			if frappe.db.exists("Salary Component", component):
				frappe.delete_doc("Salary Component", component, force=True)
			frappe.get_doc(
				{
					"doctype": "Salary Component",
					"salary_component": component,
					"salary_component_abbr": abbr,
					"type": "Employer Contribution",
					"depends_on_payment_days": depends_on_payment_days,
				}
			).insert()

		salary_structure = make_salary_structure(
			"Test CTC Breakup with Employer Contribution",
			payroll_frequency="Monthly",
			currency="INR",
			other_details={
				"employer_contributions": [
					{"salary_component": "Test CTC Employer PF", "abbr": "TCEPF", "amount": 6000},
					{
						"salary_component": "Test CTC Employer NPS",
						"abbr": "TCENPS",
						"amount_based_on_formula": 1,
						"formula": "BS * 0.12",
					},
				]
			},
		)
		salary_structure_assignment = create_salary_structure_assignment(
			employee, salary_structure.name, base=60000, currency="INR", from_date=get_year_start(getdate())
		)
		salary_structure_assignment.ctc = 1274400
		salary_structure_assignment.save()

		frappe.flags.posting_date = get_year_start(getdate())
		ctc_breakup = SalaryBreakupReport(employee, salary_structure_assignment.name)
		data = ctc_breakup.get_data()

		employer_components = ctc_breakup.employer_contribution_components
		self.assertEqual(data[-2], ctc_breakup.total_net_earnings[0])
		self.assertEqual(data[-1], ctc_breakup.total_gross_earnings[0])
		self.assertEqual(data[-2 - len(employer_components) : -2], employer_components)

		totals_row = employer_components[0]
		self.assertEqual(totals_row.get("salary_component"), "Employer Contributions")
		self.assertTrue(totals_row.get("bold"))
		self.assertEqual(totals_row.get("per_cycle"), 13200)
		self.assertEqual(totals_row.get("annual"), 158400)

		pf_row = employer_components[1]
		self.assertEqual(pf_row.get("salary_component"), "Test CTC Employer PF (TCEPF)")
		self.assertEqual(pf_row.get("type"), "Fixed")
		self.assertEqual(pf_row.get("per_cycle"), 6000)
		self.assertEqual(pf_row.get("annual"), 72000)
		self.assertEqual(pf_row.get("percent_of_ctc"), flt(72000 * 100 / 1274400, 2))

		nps_row = employer_components[2]
		self.assertEqual(nps_row.get("salary_component"), "Test CTC Employer NPS (TCENPS)")
		self.assertEqual(nps_row.get("type"), "Formula")
		self.assertEqual(nps_row.get("formula"), "BS * 0.12")
		self.assertEqual(nps_row.get("per_cycle"), 7200)
		self.assertEqual(nps_row.get("annual"), 86400)
		self.assertEqual(nps_row.get("percent_of_ctc"), flt(86400 * 100 / 1274400, 2))

	def test_employer_contributions_match_salary_slip(self):
		employee = make_employee("test_ctc_rounding@example.com", company="_Test Company")
		for component, abbr in (("Test CTC Retention", "TCRET"), ("Test CTC Regional Fund", "TCREG")):
			frappe.get_doc(
				{
					"doctype": "Salary Component",
					"salary_component": component,
					"salary_component_abbr": abbr,
					"type": "Employer Contribution",
					"depends_on_payment_days": 0,
					"round_to_the_nearest_integer": 1,
				}
			).insert()

		salary_structure = make_salary_structure(
			"Test CTC Breakup with Rounded Contribution",
			payroll_frequency="Monthly",
			currency="INR",
			other_details={
				"employer_contributions": [
					{
						"salary_component": "Test CTC Retention",
						"abbr": "TCRET",
						"amount_based_on_formula": 1,
						"formula": "base * 0.0833",
					},
				]
			},
		)
		assignment = create_salary_structure_assignment(
			employee, salary_structure.name, base=19667, currency="INR", from_date=get_year_start(getdate())
		)

		def add_regional_row(slip):
			slip.append(
				"employer_contributions", {"salary_component": "Test CTC Regional Fund", "amount": 500}
			)

		frappe.flags.posting_date = get_year_start(getdate())
		with patch.object(SalarySlip, "apply_regional_employer_contributions", add_regional_row):
			ctc_breakup = SalaryBreakupReport(employee, assignment.name)
		ctc_breakup.get_data()

		self.assertEqual(
			[
				(row["salary_component"], row["type"], row["per_cycle"])
				for row in ctc_breakup.employer_contribution_components
			],
			[
				("Employer Contributions", "", 2138),
				("Test CTC Retention (TCRET)", "Formula", 1638),
				("Test CTC Regional Fund (TCREG)", "Fixed", 500),
			],
		)

	def test_ctc_validation(self):
		employee = make_employee("test_ctc@example.com", company="_Test Company")
		salary_structure = make_salary_structure(
			"Test CTC Breakup with Tax", payroll_frequency="Monthly", currency="INR", test_tax=True
		)
		salary_structure_assignment = create_salary_structure_assignment(
			employee, salary_structure.name, base=60000, currency="INR", from_date=get_year_start(getdate())
		)
		# salary structure assignment auto calculates ctc on save, removing it manually for the test
		salary_structure_assignment.db_set("ctc", 0)
		self.assertRaises(
			frappe.ValidationError, SalaryBreakupReport, employee, salary_structure_assignment.name
		)
		salary_structure_assignment.db_set("ctc", 1116000)
		ctc_breakup = SalaryBreakupReport(employee, salary_structure_assignment.name)
		self.assertEqual(ctc_breakup.ctc, 1116000)

	def test_report_uses_selected_assignment(self):
		employee = make_employee("test_ctc_revision@example.com", company="_Test Company")
		salary_structure = make_salary_structure(
			"Test CTC Breakup Revision", payroll_frequency="Monthly", currency="INR"
		)
		old_assignment = create_salary_structure_assignment(
			employee,
			salary_structure.name,
			base=40000,
			currency="INR",
			from_date=get_first_day(add_months(getdate(), -3)),
		)
		create_salary_structure_assignment(
			employee,
			salary_structure.name,
			base=60000,
			currency="INR",
			from_date=get_first_day(getdate()),
			allow_duplicate=True,
		)

		frappe.flags.posting_date = None
		ctc_breakup = SalaryBreakupReport(employee, old_assignment.name)
		ctc_breakup.get_data()
		basic = next(
			row for row in ctc_breakup.earning_components if row["salary_component"] == "Basic Salary (BS)"
		)
		self.assertEqual(basic["per_cycle"], 40000)

	def test_assignment_of_another_employee(self):
		employee = make_employee("test_ctc@example.com", company="_Test Company")
		other_employee = make_employee("test_ctc_other@example.com", company="_Test Company")
		salary_structure = make_salary_structure(
			"Test CTC Breakup", payroll_frequency="Monthly", currency="INR"
		)
		salary_structure_assignment = create_salary_structure_assignment(
			other_employee, salary_structure.name, base=60000, currency="INR"
		)

		self.assertRaises(
			frappe.ValidationError, SalaryBreakupReport, employee, salary_structure_assignment.name
		)

	def test_user_permissions_apply_to_hr_users(self):
		employee = make_employee("test_ctc@example.com", company="_Test Company")
		other_employee = make_employee("test_ctc_other@example.com", company="_Test Company")
		salary_structure = make_salary_structure(
			"Test CTC Breakup", payroll_frequency="Monthly", currency="INR"
		)
		salary_structure_assignment = create_salary_structure_assignment(
			other_employee, salary_structure.name, base=60000, currency="INR"
		)

		hr_user = frappe.get_doc("User", "test_ctc@example.com")
		hr_user.add_roles("HR User")
		if not frappe.db.exists(
			"User Permission", {"user": hr_user.name, "allow": "Employee", "for_value": employee}
		):
			frappe.get_doc(
				{
					"doctype": "User Permission",
					"user": hr_user.name,
					"allow": "Employee",
					"for_value": employee,
					"apply_to_all_doctypes": 1,
				}
			).insert(ignore_permissions=True)

		frappe.set_user(hr_user.name)
		try:
			self.assertRaises(
				frappe.PermissionError,
				validate_employee_access,
				other_employee,
				salary_structure_assignment.name,
			)
		finally:
			frappe.set_user("Administrator")

	def test_report_needs_read_access_to_the_employee(self):
		employee = make_employee("test_ctc_access@example.com", company="_Test Company")
		salary_structure = make_salary_structure("Test CTC Breakup", payroll_frequency="Monthly")
		assignment = create_salary_structure_assignment(
			employee, salary_structure.name, base=60000, from_date=get_year_start(getdate())
		)
		assignment.ctc = 1116000
		assignment.save()
		filters = {"employee": employee, "salary_structure_assignment": assignment.name}

		self.assertTrue(execute(filters)[1])

		user = make_company_restricted_user(
			"test_ctc_access_hr@example.com", "_Test Company with perpetual inventory", "HR User"
		)
		with self.set_user(user):
			self.assertRaises(frappe.PermissionError, execute, filters)

	def test_profile_card_shows_employee_details_as_text(self):
		employee = make_employee("test_ctc_card@example.com", company="_Test Company")
		frappe.db.set_value(
			"Employee",
			employee,
			{"employee_name": "<img src=x onerror=alert(1)//", "image": "/files/a.png onerror=alert(2)"},
		)
		salary_structure = make_salary_structure("Test CTC Breakup", payroll_frequency="Monthly")
		assignment = create_salary_structure_assignment(
			employee, salary_structure.name, base=60000, from_date=get_year_start(getdate())
		)

		message = SalaryBreakupReport(employee, assignment.name).get_message()

		self.assertIn("&lt;img src=x onerror=alert(1)//", message)
		self.assertIn('src="/files/a.png onerror=alert(2)"', message)
		self.assertNotIn("<img src=x", message)
