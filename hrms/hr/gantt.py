import frappe
from frappe.types.filter import Filters
from frappe.utils import add_days, getdate
from frappe.utils.html_utils import unescape_html

from hrms.utils import get_date_range
from hrms.utils.holiday_list import clip_holiday_list_ranges, get_holiday_list_ranges_for_employees


def get_gantt_calendar(doctype, from_date, to_date, users, filters=None, names=None, **kwargs):
	"""For Frappe's Gantt view: the company's holidays, approved leave of `users`, and for rows of an
	employee, the days off of that employee's own holiday list."""
	return {
		**get_company_holidays(from_date, to_date, company_of(doctype, filters)),
		"busy": get_leaves(from_date, to_date, users),
		"off": get_employee_days_off(doctype, from_date, to_date, names),
	}


def get_employee_days_off(doctype, from_date, to_date, names):
	"""{name: [{from, to}]}: the days off of each row's employee between the dates, from the holiday
	lists assigned to the employee, else to their company, over those dates."""
	field = frappe.get_meta(doctype).get_field("employee")
	if not field or field.fieldtype != "Link" or field.options != "Employee":
		return None
	if not names:
		return {}
	rows = frappe.get_list(
		doctype,
		filters={"name": ["in", names], "employee": ["is", "set"]},
		fields=["name", "employee"],
		limit_page_length=0,
	)
	company_of_employee = dict(
		frappe.get_all(
			"Employee",
			filters={"name": ["in", list({row.employee for row in rows})]},
			fields=["name", "company"],
			as_list=True,
		)
	)
	ranges_of = get_holiday_list_ranges_for_employees(company_of_employee, from_date, to_date)
	readable = get_readable_holiday_lists(
		{r["holiday_list"] for ranges in ranges_of.values() for r in ranges}, from_date, to_date
	)
	spans = get_list_spans(readable)
	days_of = {}
	for day in get_holidays(readable, from_date, to_date, ["parent", "holiday_date"]):
		days_of.setdefault(day.parent, []).append(day.holiday_date)
	# a leave is not a day off in itself
	leaves = (
		{} if doctype == "Leave Application" else get_leave_ranges(from_date, to_date, company_of_employee)
	)
	# as the Gantt, where no holiday list covers a day
	weekends = [day for day in get_date_range(getdate(from_date), to_date) if day.weekday() >= 5]

	off_of = {}
	for employee in company_of_employee:
		ranges = clip_to_spans(ranges_of.get(employee, []), spans)
		days = [
			day
			for r in ranges
			for day in days_of.get(r["holiday_list"], [])
			if r["from_date"] <= day <= r["to_date"]
		]
		days += [day for day in weekends if not any(r["from_date"] <= day <= r["to_date"] for r in ranges)]
		on_leave = leaves.get(employee, [])
		days = [day for day in days if not any(r["from"] <= str(day) <= r["to"] for r in on_leave)]
		off_of[employee] = [*join_days(days), *on_leave]
	return {row.name: off_of[row.employee] for row in rows if row.employee in off_of}


def get_readable_holiday_lists(holiday_lists, from_date, to_date):
	"""Those this user may select, and the ones of their own employee and company."""
	readable = {name for name in holiday_lists if frappe.has_permission("Holiday List", "select", name)}
	if readable == holiday_lists:
		return readable
	own = frappe.db.get_value("Employee", {"user_id": frappe.session.user}, ["name", "company"])
	if not own:
		return readable
	employee, company = own
	own_ranges = get_holiday_list_ranges_for_employees({employee: company}, from_date, to_date)
	readable.update(
		r["holiday_list"] for r in own_ranges.get(employee, []) if r["holiday_list"] in holiday_lists
	)
	return readable


def get_list_spans(holiday_lists):
	if not holiday_lists:
		return {}
	return {
		span.name: span
		for span in frappe.get_all(
			"Holiday List",
			filters={"name": ["in", list(holiday_lists)]},
			fields=["name", "from_date", "to_date"],
		)
	}


def clip_to_spans(ranges, spans):
	"""A list says nothing about the days outside its own dates."""
	return [
		clipped
		for r in ranges
		if r["holiday_list"] in spans
		for clipped in clip_holiday_list_ranges(
			[r], spans[r["holiday_list"]].from_date, spans[r["holiday_list"]].to_date
		)
	]


def get_holidays(holiday_lists, from_date, to_date, fields):
	if not holiday_lists:
		return []
	return frappe.get_all(
		"Holiday",
		filters={
			"parent": ["in", list(holiday_lists)],
			"parenttype": "Holiday List",
			"holiday_date": ["between", [from_date, to_date]],
			"is_half_day": 0,
		},
		fields=fields,
		order_by="holiday_date",
	)


def join_days(days):
	"""Days next to each other as one {from, to} range: a weekend is one range, not two."""
	ranges = []
	for day in sorted(days):
		if ranges and add_days(ranges[-1]["to"], 1) == day:
			ranges[-1]["to"] = day
		else:
			ranges.append({"from": day, "to": day})
	return [{"from": str(r["from"]), "to": str(r["to"])} for r in ranges]


def company_of(doctype, filters):
	"""The company the list is filtered to, else the user's default one, else the only one."""
	for _doctype, fieldname, operator, value in Filters(filters or [], doctype=doctype):
		if fieldname != "company" or not value:
			continue
		if operator == "=":
			return value
		if operator == "in" and len(value) == 1:
			return value[0]
	if company := frappe.defaults.get_user_default("Company"):
		return company
	companies = frappe.get_all("Company", pluck="name", limit=2)
	return companies[0] if len(companies) == 1 else None


def get_company_holidays(from_date, to_date, company):
	if not company:
		return {}
	# a company's own assignments, as an employee's with no assignments of their own
	ranges = get_holiday_list_ranges_for_employees({company: None}, from_date, to_date).get(company, [])
	readable = get_readable_holiday_lists({r["holiday_list"] for r in ranges}, from_date, to_date)
	ranges = clip_to_spans(ranges, get_list_spans(readable))
	if not ranges:
		return {}
	holidays = {}
	for holiday in get_holidays(
		{r["holiday_list"] for r in ranges},
		from_date,
		to_date,
		["parent", "holiday_date", "description", "weekly_off"],
	):
		if any(
			r["holiday_list"] == holiday.parent and r["from_date"] <= holiday.holiday_date <= r["to_date"]
			for r in ranges
		):
			holidays[str(holiday.holiday_date)] = {
				"label": unescape_html(frappe.utils.strip_html(holiday.description or "")),
				"weekly_off": holiday.weekly_off,
			}
	return {
		"holidays": holidays,
		"covered": [{"from": str(r["from_date"]), "to": str(r["to_date"])} for r in ranges],
	}


def get_leaves(from_date, to_date, users):
	if not users:
		return {}
	user_of = dict(
		frappe.get_all(
			"Employee", filters={"user_id": ["in", users]}, fields=["name", "user_id"], as_list=True
		)
	)
	return {
		user_of[employee]: ranges
		for employee, ranges in get_leave_ranges(from_date, to_date, user_of).items()
	}


def get_leave_ranges(from_date, to_date, employees):
	"""{employee: [{from, to, label}]}: the approved leave this user may see."""
	if not employees or not frappe.has_permission("Leave Application", "read"):
		return {}
	ranges = {}
	for leave in frappe.get_list(
		"Leave Application",
		filters={
			"employee": ["in", list(employees)],
			"status": "Approved",
			"docstatus": 1,
			"from_date": ["<=", to_date],
			"to_date": [">=", from_date],
		},
		fields=["employee", "from_date", "to_date", "leave_type"],
		limit_page_length=0,
	):
		ranges.setdefault(leave.employee, []).append(
			{"from": str(leave.from_date), "to": str(leave.to_date), "label": leave.leave_type}
		)
	return ranges
