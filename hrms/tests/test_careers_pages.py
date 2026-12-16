import re

import frappe
from frappe.utils import getdate, set_request
from frappe.website.serve import get_response_content

from hrms.hr.doctype.job_opening.job_opening import format_short_money, get_salary_label
from hrms.hr.doctype.job_opening.test_job_opening import get_job_opening
from hrms.hr.doctype.staffing_plan.test_staffing_plan import make_company
from hrms.hr.report.monthly_attendance_sheet.test_monthly_attendance_sheet import create_branch
from hrms.tests.test_utils import create_department
from hrms.tests.utils import HRMSTestSuite
from hrms.www.jobs.index import (
	FILTERS,
	get_all_filters,
	get_filter_controls,
	get_filters_txt_sort_offset,
	get_hiring_company,
	get_job_openings,
	get_no_of_pages,
	get_published_openings,
)

XSS = "<img src=x onerror=alert(1)//"


def salary(**opening):
	opening = {
		"publish_salary_range": 1,
		"company": "_Test Company",
		"currency": "INR",
		"salary_per": "Year",
		**opening,
	}
	return get_salary_label(frappe._dict(opening))


def render_body(path, query_string=""):
	"""The page after </head>; Frappe's base template puts the title, tag-stripped, in <title>."""
	set_request(method="GET", path=path, query_string=query_string)
	return get_response_content(path).split("</head>", 1)[1]


def get_listed_opening(**args):
	"""An opening with every detail a careers page shows, so publishing it is allowed."""
	make_company("_Test Opening Company", "_TOC")
	details = {
		"department": create_department("Careers"),
		"location": create_branch("Careers Pune"),
		"employment_type": "Full-time",
		"description": "<p>Build things.</p>",
	}
	return get_job_opening(**{**details, **args})


def get_options(controls, name):
	control = next((control for control in controls if control["name"] == name), None)
	return control and {option["value"]: option for option in control["options"]}


class TestCareersPages(HRMSTestSuite):
	def test_salary_is_short_in_lakhs_for_an_indian_company(self):
		self.assertEqual(salary(lower_range=1800000, upper_range=2800000), "₹18L – ₹28L a year")
		self.assertEqual(salary(lower_range=1850000, upper_range=0), "₹18.5L a year")
		self.assertEqual(salary(lower_range=12000000, salary_per="Month"), "₹1.2Cr a month")

	def test_salary_period_is_translated_as_a_whole_phrase(self):
		frappe.get_doc(
			doctype="Translation", language="de", source_text="{0} a year", translated_text="{0} pro Jahr"
		).insert()
		self.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)
		frappe.local.lang = "de"
		self.assertEqual(salary(lower_range=1800000, upper_range=2800000), "₹18L – ₹28L pro Jahr")

	def test_salary_hidden_unless_published_with_amounts(self):
		self.assertEqual(salary(lower_range=1800000, upper_range=2800000, publish_salary_range=0), "")
		self.assertEqual(salary(lower_range=0, upper_range=0), "")

	def test_salary_follows_the_number_system_of_the_country(self):
		self.assertEqual(format_short_money(1800000, "INR", "India"), "₹18L")
		self.assertEqual(format_short_money(1800000, "USD", "United States"), "$1.8M")
		self.assertEqual(format_short_money(65000, "EUR", "Germany"), "€65K")
		self.assertEqual(format_short_money(950, "USD", "United States"), "$950")

	def test_intro_names_company_only_when_single(self):
		openings = [frappe._dict(company="Frappe"), frappe._dict(company="Frappe")]
		self.assertEqual(get_hiring_company(openings), "Frappe")
		openings.append(frappe._dict(company="Other"))
		self.assertEqual(get_hiring_company(openings), "")

	def test_filter_with_one_value_hidden_unless_in_use(self):
		openings = [frappe._dict(location="Pune"), frappe._dict(location="Pune")]
		self.assertIsNone(get_options(get_filter_controls({}, openings, {}), "location"))

		options = get_options(get_filter_controls({"location": ["Pune"]}, openings, {}), "location")
		self.assertTrue(options["Pune"]["selected"])

	def test_filter_keeps_selected_value(self):
		openings = [frappe._dict(location="Pune"), frappe._dict(location="Mumbai")]
		options = get_options(get_filter_controls({"location": ["Mumbai"]}, openings, {}), "location")
		self.assertTrue(options["Mumbai"]["selected"])
		self.assertFalse(options["Pune"]["selected"])

	def test_picking_a_company_keeps_every_select(self):
		openings = [
			frappe._dict(company="Wind Power LLC", location="Austin"),
			frappe._dict(company="Frappe", location="Pune"),
		]
		options = get_options(get_filter_controls({"company": ["Wind Power LLC"]}, openings, {}), "location")
		self.assertEqual(list(options), ["Austin"])

	def test_filters_follow_toolbar_order(self):
		openings = [
			frappe._dict(company="B", department="D1", employment_type="Full-time", location="Pune"),
			frappe._dict(company="A", department="D2", employment_type="Intern", location="Mumbai"),
		]
		controls = get_filter_controls({}, openings, {})
		self.assertEqual([control["name"] for control in controls], list(FILTERS))

	def test_team_label_falls_back_to_department_when_names_repeat(self):
		openings = [
			frappe._dict(department="Design - A"),
			frappe._dict(department="Design - B"),
			frappe._dict(department="Sales - A"),
		]
		team_names = {"Design - A": "Design", "Design - B": "Design", "Sales - A": "Sales"}
		options = get_options(get_filter_controls({}, openings, team_names), "department")
		self.assertEqual(
			{value: option["label"] for value, option in options.items()},
			{"Design - A": "Design - A", "Design - B": "Design - B", "Sales - A": "Sales"},
		)

	def test_request_args_drop_empty_values(self):
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		set_request(method="GET", path="/jobs", query_string="location=&location=Pune&company=&query=dev")
		filters, txt, sort, offset = get_filters_txt_sort_offset()
		self.assertEqual(filters, {"location": ["Pune"]})
		self.assertEqual((txt, sort, offset), ("dev", None, 0))

	def test_page_number_that_is_not_a_positive_number_opens_the_first_page(self):
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		for page, offset in (("abc", 0), ("-3", 0), ("0", 0), ("3", 40)):
			set_request(method="GET", path="/jobs", query_string=f"page={page}")
			self.assertEqual(get_filters_txt_sort_offset()[3], offset, page)

	def test_page_past_the_end_opens_the_last_page(self):
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		opening = get_listed_opening(job_title="Careers Last Page", publish=1).insert()

		body = render_body("/jobs", "query=Careers+Last+Page&page=9")
		self.assertTrue(f'href="/{opening.route}"' in body, "the role is not listed")

	def test_page_buttons_go_to_pages_next_to_the_one_shown(self):
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		for i in range(21):
			get_listed_opening(job_title=f"Careers Paging {i}", publish=1).insert()

		def target(body, label):
			match = re.search(rf'data-page="(-?\d+)"[^>]*aria-label="{label}"', body)
			return match and match.group(1)

		for page, previous, following in (("-2", "0", "2"), ("9", "1", "3")):
			body = render_body("/jobs", f"query=Careers+Paging&page={page}")
			self.assertEqual((target(body, "Previous"), target(body, "Next")), (previous, following), page)

	def test_unpublished_and_closed_openings_stay_hidden(self):
		cases = {"Careers Open": (1, "Open"), "Careers Draft": (0, "Open"), "Careers Closed": (1, "Closed")}
		for title, (publish, status) in cases.items():
			frappe.get_doc({"doctype": "Branch", "branch": title}).insert(ignore_if_duplicate=True)
			opening = get_listed_opening(job_title=title, publish=publish, status=status, location=title)
			if status == "Closed":
				opening.closed_on = getdate()
			opening.insert()

		results = get_job_openings({}, "Careers", team_names={})
		self.assertEqual({d.job_title for d in results} & cases.keys(), {"Careers Open"})

		in_use = {"location": ["Careers Open"]}
		options = get_options(get_filter_controls(in_use, get_published_openings(), {}), "location")
		self.assertIn("Careers Open", options)
		self.assertNotIn("Careers Draft", options)
		self.assertNotIn("Careers Closed", options)

	def test_filters_narrow_the_list_and_the_page_count_alike(self):
		for title in ("Careers Filter Pune", "Careers Filter Goa"):
			frappe.get_doc({"doctype": "Branch", "branch": title}).insert(ignore_if_duplicate=True)
			get_listed_opening(job_title=title, publish=1, location=title).insert()

		in_goa = {"location": ["Careers Filter Goa"]}
		results = get_job_openings(in_goa, "Careers Filter", team_names={})
		self.assertEqual([d.job_title for d in results], ["Careers Filter Goa"])
		self.assertEqual(get_no_of_pages(in_goa, "Careers Filter", 1), 1)

	def test_search_matches_the_text_a_visitor_reads(self):
		get_listed_opening(
			job_title="Careers Search",
			publish=1,
			description="<p><strong>Ship</strong> R&amp;D work,\n100% remote.</p>",
		).insert()

		def found(txt):
			return "Careers Search" in [d.job_title for d in get_job_openings({}, txt, team_names={})]

		self.assertTrue(found("ship r&d"))
		self.assertTrue(found("work, 100% REMOTE"))
		self.assertTrue(found("careers search"))
		self.assertFalse(found("strong"))
		self.assertFalse(found("&amp;"))
		# % and _ are plain characters, not LIKE wildcards
		self.assertFalse(found("Ship%work"))
		self.assertFalse(found("Sh_p"))
		self.assertEqual(get_no_of_pages({}, "Careers Search zzz"), 0)

	def test_older_callers_work_without_the_new_arguments(self):
		opening = get_listed_opening(job_title="Careers Compat", publish=1).insert()
		team = frappe.db.get_value("Department", opening.department, "department_name")

		results = get_job_openings({}, "Careers Compat")
		self.assertEqual([(d.job_title, d.team) for d in results], [("Careers Compat", team)])
		self.assertIn(opening.location, get_all_filters()["location"])

	def test_opening_fields_are_escaped(self):
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		opening = get_listed_opening(
			job_title="Careers Escape", route="jobs/careers-escape", publish=1, description="<p>Hello</p>"
		).insert()
		# Set directly: a Branch name cannot hold "<"
		frappe.db.set_value("Job Opening", opening.name, {"job_title": XSS, "location": XSS})

		jobs = render_body("/jobs", "query=onerror")
		role = render_body("/jobs/careers-escape")
		for body in (jobs, role):
			self.assertIn("&lt;img src=x", body)
			self.assertNotIn("<img src=x", body)
		self.assertIn("<p>Hello</p>", role)
