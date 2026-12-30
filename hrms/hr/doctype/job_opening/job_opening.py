# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

# For license information, please see license.txt


import frappe
from frappe import _
from frappe.model.naming import set_name_from_naming_options
from frappe.utils import cint, date_diff, flt, get_link_to_form, getdate, nowdate, pretty_date, strip_html
from frappe.utils.nestedset import get_descendants_of
from frappe.website.website_generator import WebsiteGenerator

from hrms.hr.doctype.staffing_plan.staffing_plan import (
	get_active_staffing_plan_details,
	get_designation_counts,
)
from hrms.utils import set_powered_by


class JobOpening(WebsiteGenerator):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		closed_on: DF.Date | None
		closes_on: DF.Date | None
		company: DF.Link
		currency: DF.Link | None
		department: DF.Link | None
		description: DF.TextEditor | None
		designation: DF.Link
		employment_type: DF.Link | None
		job_application_route: DF.Data | None
		job_opening_template: DF.Link | None
		job_requisition: DF.Link | None
		job_title: DF.Data
		location: DF.Link | None
		lower_range: DF.Currency
		planned_vacancies: DF.Int
		posted_on: DF.Datetime | None
		prevent_duplicate_applicant: DF.Check
		publish: DF.Check
		publish_applications_received: DF.Check
		publish_salary_range: DF.Check
		route: DF.Data | None
		salary_per: DF.Literal["Month", "Year"]
		staffing_plan: DF.Link | None
		status: DF.Literal["Open", "Closed"]
		upper_range: DF.Currency
		vacancies: DF.Int
	# end: auto-generated types

	website = frappe._dict(
		template="templates/generators/job_opening.html",
		condition_field="publish",
		page_title_field="job_title",
	)

	def autoname(self):
		set_name_from_naming_options(frappe.get_meta(self.doctype).autoname, self)

	def validate(self):
		if not self.route:
			self.set_route()
		self.update_closing_date()
		self.validate_dates()
		self.validate_current_vacancies()
		self.validate_published_details()

	def validate_published_details(self):
		"""Publishing an opening needs the details the careers page shows. Checked when it goes live
		(published, or reopened while published), so an older live opening still saves and closes."""
		previous = self.get_doc_before_save()
		was_live = previous and previous.publish and previous.status != "Closed"
		if not self.publish or self.status == "Closed" or was_live:
			return

		has_value = {
			"department": self.department,
			"location": self.location,
			"employment_type": self.employment_type,
			"description": strip_html(self.description or "").strip(),
		}
		missing = [self.meta.get_label(field) for field, value in has_value.items() if not value]
		if missing:
			frappe.throw(
				_("Add {0} before publishing this opening on the website.").format(
					frappe.utils.comma_and([frappe.bold(_(label)) for label in missing])
				),
				title=_("Missing details"),
			)

	def on_update(self):
		self.update_job_requisition_status()

	def set_route(self):
		route = f"jobs/{frappe.scrub(self.company)}/{frappe.scrub(self.job_title).replace('_', '-')}"
		if frappe.db.exists("Job Opening", {"route": route, "name": ("!=", self.name)}):
			route = f"{route}-{frappe.scrub(self.name).replace('_', '-')}"
		self.route = route

	def update_closing_date(self):
		old_doc = self.get_doc_before_save()
		if not old_doc:
			return

		if old_doc.status == "Open" and self.status == "Closed":
			self.closes_on = None
			if not self.closed_on:
				self.closed_on = getdate()

		elif old_doc.status == "Closed" and self.status == "Open":
			self.closed_on = None

	def validate_dates(self):
		if self.status == "Open":
			self.validate_from_to_dates("posted_on", "closes_on")
		if self.status == "Closed":
			self.validate_from_to_dates("posted_on", "closed_on")

	@frappe.whitelist()
	def get_close_warning(self):
		if not self.is_opening_being_closed():
			return

		if not self.staffing_plan:
			return

		return _(
			"Closing this Job Opening for {1} may not be according to the Staffing Plan {0}.<br><br>"
			"Do you want to close this Job Opening?"
		).format(
			frappe.bold(get_link_to_form("Staffing Plan", self.staffing_plan)),
			frappe.bold(self.designation),
		)

	def validate_current_vacancies(self):
		if self.status == "Closed":
			return

		if (
			self.staffing_plan
			and not self.is_new()
			and (self.has_value_changed("designation") or self.has_value_changed("company"))
		):
			self.staffing_plan = None
			self.planned_vacancies = 0

		if not self.staffing_plan:
			staffing_plan = get_active_staffing_plan_details(self.company, self.designation)
			if staffing_plan:
				self.staffing_plan = staffing_plan[0].name
				self.planned_vacancies = staffing_plan[0].vacancies
		elif not self.planned_vacancies:
			self.planned_vacancies = frappe.db.get_value(
				"Staffing Plan Detail",
				{"parent": self.staffing_plan, "designation": self.designation},
				"vacancies",
			)

		if self.staffing_plan and self.planned_vacancies:
			number_of_positions = frappe.db.get_value(
				"Staffing Plan Detail",
				{"parent": self.staffing_plan, "designation": self.designation},
				"number_of_positions",
			)
			if number_of_positions is None:
				return

			designation_counts = get_designation_counts(self.designation, self.company, self.name)
			required_count = (
				designation_counts["employee_count"]
				+ self.get_vacancies_in_other_open_openings()
				+ (cint(self.vacancies) or 1)
			)

			if required_count > number_of_positions:
				frappe.throw(
					_(
						"Job Openings for the designation {0} are already open or the hiring is complete as per the Staffing Plan {1}"
					).format(
						frappe.bold(self.designation), get_link_to_form("Staffing Plan", self.staffing_plan)
					),
					title=_("All vacancies filled"),
				)

	def get_vacancies_in_other_open_openings(self):
		company_set = get_descendants_of("Company", self.company)
		company_set.append(self.company)

		Opening = frappe.qb.DocType("Job Opening")
		vacancies = (
			frappe.qb.from_(Opening)
			.select(Opening.vacancies)
			.where(
				(Opening.designation == self.designation)
				& (Opening.status == "Open")
				& (Opening.company.isin(company_set))
				& (Opening.name != self.name)
			)
		).run(pluck=True)

		return sum(cint(v) or 1 for v in vacancies)

	def is_opening_being_closed(self):
		if self.is_new() or self.status != "Closed":
			return False

		return frappe.db.get_value(self.doctype, self.name, "status") == "Open"

	def get_hired_count(self) -> int:
		"""Hired through an accepted offer, or as an employee made straight from the applicant."""
		return frappe.db.count("Job Applicant", {"job_title": self.name, "status": "Hired"})

	def update_job_requisition_status(self):
		if self.status != "Closed" or not self.job_requisition or self.flags.closed_by_scheduler:
			return

		job_requisition = frappe.get_doc("Job Requisition", self.job_requisition)
		# filled only once the opening has hired as many as the requisition asked for
		if self.get_hired_count() < cint(job_requisition.no_of_positions):
			return
		if self.has_value_changed("status") or job_requisition.status == "Filled":
			job_requisition.status = "Filled"
			job_requisition.completed_on = self.closed_on or job_requisition.completed_on or getdate()
			job_requisition.flags.ignore_permissions = True
			job_requisition.flags.ignore_mandatory = True
			job_requisition.save()

	def get_context(self, context):
		set_powered_by(context)
		context.no_of_applications = frappe.db.count("Job Applicant", {"job_title": self.name})
		context.parents = [{"route": "jobs", "title": _("All Jobs")}]
		context.posted_on = pretty_date(self.posted_on)
		context.team = get_team_names([self.department]).get(self.department, self.department)
		context.salary = get_salary_label(self)
		context.days_left = (
			date_diff(self.closes_on, nowdate()) if self.status == "Open" and self.closes_on else None
		)


# countries that read large numbers in lakhs and crores; the same split as desk number cards
# (get_number_system in frappe/public/js/frappe/utils/utils.js)
INDIAN_NUMBER_SYSTEM = ("Bangladesh", "India", "Myanmar", "Pakistan")


def get_salary_label(opening) -> str:
	"""The published salary range, shortened the way the company's country reads numbers (₹18L, $1.8M)."""
	if not opening.publish_salary_range or not (opening.lower_range or opening.upper_range):
		return ""

	country = frappe.get_cached_value("Company", opening.company, "country") if opening.company else None
	amounts = [
		format_short_money(amount, opening.currency, country)
		for amount in (opening.lower_range, opening.upper_range)
		if amount
	]
	# whole phrases, so each language can word and order them its own way
	label = _("{0} a month") if opening.salary_per == "Month" else _("{0} a year")
	return label.format(" – ".join(amounts))


def format_short_money(amount: float, currency: str | None, country: str | None) -> str:
	number = shorten_number(amount, country)
	symbol = (frappe.db.get_value("Currency", currency, "symbol", cache=True) or currency) if currency else ""
	if not symbol:
		return number
	if frappe.db.get_value("Currency", currency, "symbol_on_right", cache=True):
		return f"{number} {symbol}"
	return f"{symbol}{number}" if len(symbol) == 1 else f"{symbol} {number}"


def shorten_number(amount: float, country: str | None) -> str:
	"""18,00,000 is "18L" in India and 1,800,000 is "1.8M" elsewhere, to one decimal."""
	for divisor, unit in get_number_units(country):
		if amount >= divisor:
			return f"{flt(amount / divisor, 1):g}{unit}"
	return f"{flt(amount, 1):g}"


def get_number_units(country: str | None) -> list[tuple[float, str]]:
	if country in INDIAN_NUMBER_SYSTEM:
		units = [(1e7, "Cr"), (1e5, "L"), (1e3, "K")]
	elif country == "Nepal":
		units = [(1e11, "Kh"), (1e9, "Ar"), (1e7, "Cr"), (1e5, "L"), (1e3, "K")]
	else:
		units = [(1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")]
	return [(divisor, _(unit, context="Number system")) for divisor, unit in units]


def get_team_names(departments):
	departments = [d for d in set(departments) if d]
	if not departments:
		return {}
	return dict(
		frappe.get_all(
			"Department",
			filters={"name": ("in", departments)},
			fields=["name", "department_name"],
			as_list=True,
		)
	)


def close_expired_job_openings():
	today = getdate()

	Opening = frappe.qb.DocType("Job Opening")
	openings = (
		frappe.qb.from_(Opening)
		.select(Opening.name)
		.where((Opening.status == "Open") & (Opening.closes_on.isnotnull()) & (Opening.closes_on < today))
	).run(pluck=True)

	for d in openings:
		doc = frappe.get_doc("Job Opening", d)
		doc.status = "Closed"
		doc.flags.closed_by_scheduler = True
		doc.flags.ignore_permissions = True
		doc.flags.ignore_mandatory = True
		doc.save()
