import math
from collections import Counter
from html import unescape

import frappe
from frappe import _, _lt
from frappe.query_builder import Order
from frappe.query_builder.functions import Count
from frappe.utils import cint, pretty_date, strip_html

from hrms.hr.doctype.job_opening.job_opening import get_salary_label, get_team_names
from hrms.utils import set_powered_by

FILTERS = {
	"location": (_lt("Location"), _lt("All locations")),
	"employment_type": (_lt("Type"), _lt("All types")),
	"department": (_lt("Team"), _lt("All teams")),
	"company": (_lt("Company"), _lt("All companies")),
}


def get_context(context):
	context.no_cache = 1
	set_powered_by(context)
	if frappe.session.user == "Guest":
		context.parents = [{"name": _("Home"), "route": "/"}]
	else:
		context.parents = [{"name": _("My Account"), "route": "/me"}]
	context.body_class = "jobs-page"
	page_len = 20
	filters, txt, sort, offset = get_filters_txt_sort_offset(page_len)
	published = get_published_openings()
	team_names = get_team_names([d.department for d in published])
	context.no_of_pages = get_no_of_pages(filters, txt, page_len)
	# A page past the end, such as an old bookmark after roles closed, opens the last page
	context.current_page = get_current_page(offset, page_len, context.no_of_pages)
	offset = (context.current_page - 1) * page_len
	context.job_openings = get_job_openings(filters, txt, sort, page_len, offset, team_names=team_names)
	context.filter_controls = get_filter_controls(filters, published, team_names)
	# kept for sites whose own /jobs template still reads it
	context.all_filters = get_all_filters(filters, published)
	context.hiring_company = get_hiring_company(published)
	context.has_openings = bool(published)
	context.has_filters = bool(filters or txt)
	context.query = txt
	context.sort = sort


def get_job_openings(filters=None, txt=None, sort=None, limit=20, offset=0, *, team_names=None):
	jo = frappe.qb.DocType("Job Opening")
	ja = frappe.qb.DocType("Job Applicant")

	query = (
		get_listed_openings_query(filters, txt)
		.left_join(ja)
		.on(ja.job_title == jo.name)
		.select(
			jo.name,
			jo.status,
			jo.job_title,
			jo.description,
			jo.publish_applications_received,
			jo.publish_salary_range,
			jo.lower_range,
			jo.upper_range,
			jo.currency,
			jo.job_application_route,
			jo.salary_per,
			jo.route,
			jo.location,
			jo.department,
			jo.employment_type,
			jo.company,
			jo.posted_on,
			jo.closes_on,
			Count(ja.job_title).as_("no_of_applications"),
		)
		.groupby(jo.name)
		.limit(limit)
		.offset(offset)
	)
	query = query.orderby("posted_on", order=Order.asc if sort == "asc" else Order.desc)
	results = query.run(as_dict=True)
	if team_names is None:
		team_names = get_team_names([d.department for d in results])

	for d in results:
		d.posted_on = pretty_date(d.posted_on)
		d.team = team_names.get(d.department, d.department)
		d.salary = get_salary_label(d)
	return results


def get_current_page(offset, page_len, no_of_pages):
	return min(offset // page_len + 1, max(no_of_pages, 1))


def get_no_of_pages(filters=None, txt=None, page_length=20):
	result = (
		get_listed_openings_query(filters, txt).select(Count("*").as_("no_of_openings")).run(as_dict=True)
	)
	return math.ceil(result[0].no_of_openings / page_length)


def get_listed_openings_query(filters=None, txt=None):
	"""Published open roles, narrowed by the toolbar filters and the search text."""
	jo = frappe.qb.DocType("Job Opening")
	query = frappe.qb.from_(jo).where((jo.status == "Open") & (jo.publish == 1))

	for d in filters or {}:
		query = query.where(getattr(jo, d).isin(filters[d]))

	if txt:
		# "IN ()" is not valid SQL, so a search with no match filters on a name no row has
		query = query.where(jo.name.isin(get_search_matches(txt) or [""]))

	return query


def get_search_matches(txt: str) -> list[str]:
	"""Published open roles whose title or description, as a visitor reads it, contains `txt`.

	Matched here and not with LIKE: the description is HTML, so LIKE would match its tags
	("strong") and miss its entities ("R&D" is stored as "R&amp;D").
	"""
	needle = normalize_text(txt)
	openings = frappe.get_all(
		"Job Opening",
		filters={"publish": 1, "status": "Open"},
		fields=["name", "job_title", "description"],
	)
	return [
		d.name
		for d in openings
		if needle in normalize_text(d.job_title) or needle in normalize_text(html_to_text(d.description))
	]


def html_to_text(html: str | None) -> str:
	return unescape(strip_html(html or ""))


def normalize_text(text: str | None) -> str:
	return " ".join((text or "").split()).casefold()


def get_published_openings():
	return frappe.get_all(
		"Job Opening",
		filters={"publish": 1, "status": "Open"},
		fields=list(FILTERS),
	)


def get_all_filters(filters=None, openings=None):
	filters = filters or {}
	if openings is None:
		openings = get_published_openings()
	companies = filters.get("company", [])

	all_filters = {}
	for opening in openings:
		for key, value in opening.items():
			if value and (key == "company" or not companies or opening.company in companies):
				all_filters.setdefault(key, set()).add(value)

	return {key: sorted(value) for key, value in all_filters.items()}


def get_filter_controls(filters, openings, team_names):
	"""Selects for the toolbar; a select with nothing to choose stays hidden unless it is in use.

	Whether a select shows depends on every published opening, so picking a company, which
	narrows the other selects' options, never takes a select away from the toolbar."""
	all_filters = get_all_filters(filters, openings)
	unscoped = get_all_filters({}, openings)
	controls = []
	for key, (label, all_label) in FILTERS.items():
		values = all_filters.get(key, [])
		selected = filters.get(key, [])
		if len(unscoped.get(key, [])) < 2 and not selected:
			continue
		labels = get_option_labels(key, values, team_names)
		controls.append(
			{
				"name": key,
				"label": label,
				"all_label": all_label,
				"options": [
					{"value": value, "label": labels[value], "selected": value in selected}
					for value in values
				],
			}
		)
	return controls


def get_option_labels(key, values, team_names):
	"""Teams show their short name, or the full Department name when two short names match."""
	if key != "department":
		return {value: value for value in values}
	labels = {value: team_names.get(value, value) for value in values}
	label_counts = Counter(labels.values())
	return {value: label if label_counts[label] == 1 else value for value, label in labels.items()}


def get_hiring_company(openings):
	"""The company the page intro names, when every opening is at the same one."""
	companies = {d.company for d in openings if d.company}
	return companies.pop() if len(companies) == 1 else ""


def get_filters_txt_sort_offset(page_len=20):
	args = frappe.request.args.to_dict(flat=False)
	filters = {}
	txt = ""
	sort = None
	offset = 0

	for d in args:
		if d in FILTERS:
			values = [value for value in args[d] if value]
			if values:
				filters[d] = values
		elif d == "query":
			txt = args["query"][0]
		elif d == "sort":
			if args["sort"][0]:
				sort = args["sort"][0]
		elif d == "page":
			offset = (max(cint(args["page"][0]), 1) - 1) * page_len

	return filters, txt, sort, offset
