# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

import calendar
import datetime

import frappe
from frappe import _, qb
from frappe.model.document import Document
from frappe.query_builder import Criterion
from frappe.query_builder.custom import ConstantColumn
from frappe.query_builder.functions import Count, IfNull, Sum
from frappe.utils import (
	add_days,
	add_months,
	comma_and,
	cstr,
	date_diff,
	flt,
	format_datetime,
	formatdate,
	get_datetime,
	get_first_day,
	get_last_day,
	get_link_to_form,
	get_number_format_info,
	get_quarter_ending,
	get_quarter_start,
	get_user_display_id,
	get_year_ending,
	get_year_start,
	getdate,
	nowdate,
)

import erpnext
from erpnext import get_company_currency
from erpnext.setup.doctype.employee.employee import InactiveEmployeeStatusError

from hrms.hr.doctype.leave_policy_assignment.leave_policy_assignment import (
	calculate_pro_rated_leaves,
)
from hrms.overrides.employee_master import SELF_SERVICE_ROLES

DateTimeLikeObject = str | datetime.date | datetime.datetime


class DuplicateDeclarationError(frappe.ValidationError):
	pass


class OverAllocationError(frappe.ValidationError):
	pass


def set_employee_name(doc):
	if doc.employee and not doc.employee_name:
		doc.employee_name = frappe.db.get_value("Employee", doc.employee, "employee_name")


WORK_HISTORY_FIELDS = ("branch", "department", "designation")


def update_employee_work_history(employee, details, date=None, cancel=False):
	if not details:
		return employee

	if not employee.internal_work_history and not cancel:
		employee.append(
			"internal_work_history",
			{
				"branch": employee.branch,
				"designation": employee.designation,
				"department": employee.department,
				"from_date": employee.date_of_joining,
			},
		)

	property_changes = get_employee_property_changes(employee.name, date)
	changed_later = {d.fieldname for d in property_changes if getdate(d.date) > getdate(date)}
	effective_before = {}
	for d in property_changes:
		if getdate(d.date) < getdate(date):
			effective_before[d.fieldname] = d.new

	internal_work_history = {}
	for item in details:
		field = frappe.get_meta("Employee").get_field(item.fieldname)
		if not field:
			continue

		if item.fieldname not in changed_later:
			if cancel:
				new_value = effective_before.get(item.fieldname, item.current)
			else:
				new_value = item.new
			setattr(employee, item.fieldname, get_formatted_value(new_value, field.fieldtype))

		if item.fieldname in WORK_HISTORY_FIELDS:
			internal_work_history[item.fieldname] = item.new

	if internal_work_history and not cancel:
		add_employee_work_history(employee, internal_work_history, date)

	if cancel:
		delete_employee_work_history(details, employee, date)

	update_to_date_in_work_history(employee, cancel)

	return employee


def get_employee_property_changes(employee, date):
	if not (employee and date):
		return []

	changes = []
	for doctype, date_field, table_field in (
		("Employee Promotion", "promotion_date", "promotion_details"),
		("Employee Transfer", "transfer_date", "transfer_details"),
	):
		parent = frappe.qb.DocType(doctype)
		child = frappe.qb.DocType("Employee Property History")
		query = (
			frappe.qb.from_(parent)
			.join(child)
			.on((child.parent == parent.name) & (child.parenttype == doctype))
			.select(child.fieldname, child.new, parent[date_field].as_("date"))
			.where(
				(parent.employee == employee)
				& (parent.docstatus == 1)
				& (child.parentfield == table_field)
				& (parent[date_field] != date)
			)
		)
		if doctype == "Employee Transfer":
			query = query.where(parent.create_new_employee_id == 0)
		changes.extend(query.run(as_dict=True))

	return sorted(changes, key=lambda d: getdate(d.date))


def add_employee_work_history(employee, changes, date):
	rows = employee.internal_work_history
	position = next(
		(
			idx
			for idx, row in enumerate(rows)
			if idx and row.from_date and getdate(row.from_date) > getdate(date)
		),
		None,
	)

	if position is None:
		values = {fieldname: employee.get(fieldname) for fieldname in WORK_HISTORY_FIELDS}
	else:
		values = {fieldname: rows[position - 1].get(fieldname) for fieldname in WORK_HISTORY_FIELDS}

	values.update(changes)
	values["from_date"] = date
	new_row = employee.append("internal_work_history", values)

	if position is None:
		return

	rows.insert(position, rows.pop())
	for idx, row in enumerate(rows, 1):
		row.idx = idx

	rows[position - 1].to_date = add_days(date, -1)
	new_row.to_date = add_days(rows[position + 1].from_date, -1)


def get_formatted_value(value, fieldtype):
	"""
	Since the fields in Internal Work History table are `Data` fields
	format them as per relevant field types
	"""
	if not value:
		return

	if fieldtype == "Date":
		value = getdate(value)
	elif fieldtype == "Datetime":
		value = get_datetime(value)
	elif fieldtype in ["Currency", "Float"]:
		# in case of currency/float, the value might be in user's prefered number format
		# instead of machine readable format. Convert it into a machine readable format
		number_format = frappe.db.get_default("number_format") or "#,###.##"
		decimal_str, comma_str, _number_format_precision = get_number_format_info(number_format)

		if comma_str == "." and decimal_str == ",":
			value = value.replace(",", "#$")
			value = value.replace(".", ",")
			value = value.replace("#$", ".")

		value = flt(value)

	return value


def delete_employee_work_history(details, employee, date):
	changes = {d.fieldname: d.new for d in details if d.fieldname in WORK_HISTORY_FIELDS}
	if not changes:
		return

	rows = employee.internal_work_history
	for idx in range(len(rows) - 1, -1, -1):
		row = rows[idx]
		if date and (not row.from_date or getdate(row.from_date) != getdate(date)):
			continue
		if any(cstr(row.get(fieldname)) != cstr(value) for fieldname, value in changes.items()):
			continue

		if idx:
			next_row = rows[idx + 1] if idx + 1 < len(rows) else None
			rows[idx - 1].to_date = (
				add_days(next_row.from_date, -1) if next_row and next_row.from_date else None
			)
		employee.remove(row)
		break


def update_to_date_in_work_history(employee, cancel):
	if not employee.internal_work_history:
		return

	for idx, row in enumerate(employee.internal_work_history):
		if not row.from_date or idx == 0:
			continue

		prev_row = employee.internal_work_history[idx - 1]
		if not prev_row.to_date:
			prev_row.to_date = add_days(row.from_date, -1)

	if cancel:
		employee.internal_work_history[-1].to_date = None


@frappe.whitelist()
def get_employee_field_property(employee: str, fieldname: str):
	if not (employee and fieldname):
		return

	field = frappe.get_meta("Employee").get_field(fieldname)
	if not field:
		return

	doc = frappe.get_doc("Employee", employee, check_permission=True)
	doc.apply_fieldlevel_read_permissions()
	value = doc.get(fieldname)
	masked = fieldname in (doc.flags.masked_fieldnames or ())

	if field.fieldtype == "Date" and not masked:
		value = formatdate(value)
	elif field.fieldtype == "Datetime" and not masked:
		value = format_datetime(value)

	return {
		"value": value,
		"datatype": field.fieldtype,
		"label": field.label,
		"options": field.options,
	}


def validate_dates(doc, from_date, to_date, restrict_future_dates=True):
	date_of_joining, relieving_date = frappe.db.get_value(
		"Employee", doc.employee, ["date_of_joining", "relieving_date"]
	)
	if getdate(from_date) > getdate(to_date):
		frappe.throw(_("To date can not be less than from date"))
	elif getdate(from_date) > getdate(nowdate()) and restrict_future_dates:
		frappe.throw(_("Future dates not allowed"))
	elif date_of_joining and getdate(from_date) < getdate(date_of_joining):
		frappe.throw(_("From date can not be less than employee's joining date"))
	elif relieving_date and getdate(to_date) > getdate(relieving_date):
		frappe.throw(_("To date can not greater than employee's relieving date"))


def validate_date_range_length(from_date, to_date, max_days=366):
	if date_diff(to_date, from_date) + 1 > max_days:
		frappe.throw(
			_("The period from {0} to {1} cannot be longer than {2} days.").format(
				formatdate(from_date), formatdate(to_date), max_days
			),
			title=_("Date Range Too Long"),
		)


def validate_overlap(doc, from_date, to_date, company=None):
	if not doc.name:
		# hack! if name is null, it could cause problems with !=
		doc.name = "New " + doc.doctype

	table = frappe.qb.DocType(doc.doctype)
	query = frappe.qb.from_(table).select(table.name).where(table.name != doc.name)

	condition = get_doc_condition(doc.doctype, table, doc.get("employee"), from_date, to_date, company)
	if condition is not None:
		query = query.where(condition)

	overlap_doc = query.run(as_dict=True)

	if overlap_doc:
		if doc.get("employee"):
			exists_for = doc.employee
		if company:
			exists_for = company
		throw_overlap_error(doc, exists_for, overlap_doc[0].name, from_date, to_date)


def get_doc_condition(doctype, table, employee, from_date, to_date, company):
	if doctype == "Compensatory Leave Request":
		return (
			(table.employee == employee)
			& (table.docstatus < 2)
			& (
				table.work_from_date.between(from_date, to_date)
				| table.work_end_date.between(from_date, to_date)
				| ((table.work_from_date < from_date) & (table.work_end_date > to_date))
			)
		)
	elif doctype == "Leave Period":
		return (table.company == company) & (
			table.from_date.between(from_date, to_date)
			| table.to_date.between(from_date, to_date)
			| ((table.from_date < from_date) & (table.to_date > to_date))
		)


def throw_overlap_error(doc, exists_for, overlap_doc, from_date, to_date):
	msg = (
		_("A {0} exists between {1} and {2} (").format(
			doc.doctype, formatdate(from_date), formatdate(to_date)
		)
		+ f""" <b><a href="/app/Form/{doc.doctype}/{overlap_doc}">{overlap_doc}</a></b>"""
		+ _(") for {0}").format(exists_for)
	)
	frappe.throw(msg)


def validate_duplicate_exemption_for_payroll_period(doctype, docname, payroll_period, employee):
	existing_record = frappe.db.exists(
		doctype,
		{
			"payroll_period": payroll_period,
			"employee": employee,
			"docstatus": ["<", 2],
			"name": ["!=", docname],
		},
	)
	if existing_record:
		frappe.throw(
			_("{0} already exists for employee {1} and period {2}").format(doctype, employee, payroll_period),
			DuplicateDeclarationError,
		)


def validate_tax_declaration(declarations, is_new=False):
	subcategories = []
	for d in declarations:
		if d.exemption_sub_category in subcategories:
			frappe.throw(_("More than one selection for {0} not allowed").format(d.exemption_sub_category))
		sub_category = frappe.db.get_value(
			"Employee Tax Exemption Sub Category",
			d.exemption_sub_category,
			["exemption_category", "max_amount", "is_active"],
			as_dict=True,
		)
		if not sub_category:
			frappe.throw(
				_("Row {0}: Tax Exemption Sub Category {1} not found").format(d.idx, d.exemption_sub_category)
			)
		d.exemption_category = sub_category.exemption_category
		d.max_amount = sub_category.max_amount
		if is_new:
			validate_exemption_is_active(d, sub_category)
		subcategories.append(d.exemption_sub_category)


def validate_exemption_is_active(row, sub_category):
	if not sub_category.is_active:
		frappe.throw(
			_("Row {0}: Tax Exemption Sub Category {1} is not active").format(
				row.idx, frappe.bold(row.exemption_sub_category)
			)
		)
	if (
		frappe.db.get_value("Employee Tax Exemption Category", sub_category.exemption_category, "is_active")
		== 0
	):
		frappe.throw(
			_("Row {0}: Tax Exemption Category {1} is not active").format(
				row.idx, frappe.bold(sub_category.exemption_category)
			)
		)


def validate_payroll_period_company(doc):
	company = frappe.db.get_value("Employee", doc.employee, "company")
	if frappe.db.get_value("Payroll Period", doc.payroll_period, "company") != company:
		frappe.throw(
			_("Payroll Period {0} does not belong to company {1} of employee {2}").format(
				frappe.bold(doc.payroll_period), frappe.bold(company), frappe.bold(doc.employee)
			)
		)


def get_total_exemption_amount(declarations):
	exemptions = frappe._dict()
	for d in declarations:
		if sub_category := frappe.db.get_value(
			"Employee Tax Exemption Sub Category",
			d.exemption_sub_category,
			["exemption_category", "max_amount"],
			as_dict=True,
		):
			d.exemption_category = sub_category.exemption_category
			d.max_amount = sub_category.max_amount

		exemptions.setdefault(d.exemption_category, frappe._dict())
		category_max_amount = exemptions.get(d.exemption_category).max_amount
		if not category_max_amount:
			category_max_amount = frappe.db.get_value(
				"Employee Tax Exemption Category", d.exemption_category, "max_amount"
			)
			exemptions.get(d.exemption_category).max_amount = category_max_amount
		sub_category_exemption_amount = (
			d.max_amount if (d.max_amount and flt(d.amount) > flt(d.max_amount)) else d.amount
		)

		exemptions.get(d.exemption_category).setdefault("total_exemption_amount", 0.0)
		exemptions.get(d.exemption_category).total_exemption_amount += flt(sub_category_exemption_amount)

		if (
			category_max_amount
			and exemptions.get(d.exemption_category).total_exemption_amount > category_max_amount
		):
			exemptions.get(d.exemption_category).total_exemption_amount = category_max_amount

	total_exemption_amount = sum([flt(d.total_exemption_amount) for d in exemptions.values()])
	return total_exemption_amount


@frappe.whitelist()
def get_leave_period(from_date: str | datetime.date, to_date: str | datetime.date, company: str):
	if not (
		frappe.has_permission("Leave Period", "read") or frappe.has_permission("Leave Application", "read")
	):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	frappe.has_permission("Company", "select", doc=company, throw=True)

	LeavePeriod = frappe.qb.DocType("Leave Period")
	leave_period = (
		frappe.qb.from_(LeavePeriod)
		.select(LeavePeriod.name, LeavePeriod.from_date, LeavePeriod.to_date)
		.where(
			(LeavePeriod.company == company)
			& (LeavePeriod.is_active == 1)
			& (
				LeavePeriod.from_date[from_date:to_date]
				| LeavePeriod.to_date[from_date:to_date]
				| ((LeavePeriod.from_date < from_date) & (LeavePeriod.to_date > to_date))
			)
		)
	).run(as_dict=1)

	if leave_period:
		return leave_period


def generate_leave_encashment():
	"""Generates a draft leave encashment on allocation expiry"""
	from hrms.hr.doctype.leave_encashment.leave_encashment import create_leave_encashment

	if frappe.db.get_single_value("HR Settings", "auto_leave_encashment"):
		leave_type = frappe.get_all("Leave Type", filters={"allow_encashment": 1}, fields=["name"])
		leave_type = [l["name"] for l in leave_type]

		leave_allocation = frappe.get_all(
			"Leave Allocation",
			filters=[
				["to_date", "=", add_days(getdate(), -1)],
				["leave_type", "in", leave_type],
				["docstatus", "=", 1],
			],
			fields=[
				"name",
				"employee",
				"leave_period",
				"leave_type",
				"to_date",
				"total_leaves_allocated",
				"new_leaves_allocated",
			],
		)

		create_leave_encashment(leave_allocation=leave_allocation)


def allocate_earned_leaves():
	"""Allocate earned leaves to Employees"""
	e_leave_types = get_earned_leaves()
	today = frappe.flags.current_date or getdate()
	failed_allocations = []
	for e_leave_type in e_leave_types:
		leave_allocations = get_leave_allocations(today, e_leave_type.name)
		for allocation in leave_allocations:
			if allocation.earned_leave_schedule_exists:
				allocation_date, earned_leaves = get_upcoming_earned_leave_from_schedule(
					allocation.name, today
				) or (None, None)
				annual_allocation = get_annual_allocation_from_policy(allocation, e_leave_type)
			else:
				date_of_joining = frappe.db.get_value("Employee", allocation.employee, "date_of_joining")
				allocation_date = get_expected_allocation_date_for_period(
					e_leave_type.earned_leave_frequency,
					e_leave_type.allocate_on_day,
					today,
					date_of_joining,
					effective_from=None,
				)
				annual_allocation = get_annual_allocation_from_policy(allocation, e_leave_type)
				earned_leaves = calculate_upcoming_earned_leave(allocation, e_leave_type, date_of_joining)

			if not allocation_date or allocation_date != today:
				continue
			try:
				update_previous_leave_allocation(
					allocation, annual_allocation, e_leave_type, earned_leaves, today
				)
			except Exception as e:
				log_allocation_error(allocation.name, e)
				failed_allocations.append(allocation.name)
	if failed_allocations:
		send_email_for_failed_allocations(failed_allocations)


def get_upcoming_earned_leave_from_schedule(allocation_name, today):
	return frappe.db.get_value(
		"Earned Leave Schedule",
		{"parent": allocation_name, "attempted": 0, "allocation_date": today},
		["allocation_date", "number_of_leaves"],
	)


def get_annual_allocation_from_policy(allocation, e_leave_type):
	return frappe.db.get_value(
		"Leave Policy Detail",
		filters={"parent": allocation.leave_policy, "leave_type": e_leave_type.name},
		fieldname=["annual_allocation"],
	)


def calculate_upcoming_earned_leave(allocation, e_leave_type, date_of_joining):
	annual_allocation = get_annual_allocation_from_policy(allocation, e_leave_type)
	earned_leave = get_monthly_earned_leave(
		date_of_joining,
		annual_allocation,
		e_leave_type.earned_leave_frequency,
		e_leave_type.rounding,
	)
	return earned_leave


def update_previous_leave_allocation(
	allocation, annual_allocation, e_leave_type, earned_leaves, today, allocated_via="Scheduler"
):
	allocation = frappe.get_doc("Leave Allocation", allocation.name)
	precision = allocation.precision("total_leaves_allocated")
	annual_allocation = flt(annual_allocation, precision)

	if earned_leaves > 0 and e_leave_type.earned_leave_frequency != "Yearly":
		leaves_left_in_annual_quota = max(annual_allocation - allocation.get_existing_leave_count(), 0)
		earned_leaves = min(earned_leaves, leaves_left_in_annual_quota)

	if earned_leaves > 0 and e_leave_type.max_leaves_allowed:
		leaves_quota = e_leave_type.max_leaves_allowed - allocation.total_leaves_allocated
		if leaves_quota <= 0:
			frappe.throw(
				_(
					"Allocation was skipped due to maximum leave allocation limit set in leave type. Please increase the limit and retry failed allocation."
				),
				OverAllocationError,
			)
		else:
			if leaves_quota < earned_leaves:
				earned_leaves = leaves_quota

	if earned_leaves:
		allocation.db_set(
			"total_leaves_allocated",
			earned_leaves + allocation.total_leaves_allocated,
			update_modified=False,
		)
		create_additional_leave_ledger_entry(allocation, earned_leaves, today)

	earned_leave_schedule = qb.DocType("Earned Leave Schedule")
	(
		qb.update(earned_leave_schedule)
		.where(
			(earned_leave_schedule.parent == allocation.name)
			& (earned_leave_schedule.allocation_date == today)
		)
		.set(earned_leave_schedule.is_allocated, 1)
		.set(earned_leave_schedule.attempted, 1)
		.set(earned_leave_schedule.allocated_via, allocated_via)
		.set(earned_leave_schedule.number_of_leaves, earned_leaves)
		.set(earned_leave_schedule.failed, 0)
		.set(earned_leave_schedule.failure_reason, "")
	).run()


def log_allocation_error(allocation_name, error):
	error_log = frappe.log_error(error, reference_doctype="Leave Allocation")
	text = _("{0}. Check error log for more details.").format(error_log.method)
	earned_leave_schedule = qb.DocType("Earned Leave Schedule")
	today = getdate(frappe.flags.current_date) or getdate()

	qb.update(earned_leave_schedule).where(
		(earned_leave_schedule.parent == allocation_name) & (earned_leave_schedule.allocation_date == today)
	).set(earned_leave_schedule.attempted, 1).set(earned_leave_schedule.failed, 1).set(
		earned_leave_schedule.failure_reason, text
	).run()


def send_email_for_failed_allocations(failed_allocations):
	allocations = comma_and([get_link_to_form("Leave Allocation", x) for x in failed_allocations])
	User = frappe.qb.DocType("User")
	HasRole = frappe.qb.DocType("Has Role")
	query = (
		frappe.qb.from_(HasRole)
		.left_join(User)
		.on(HasRole.parent == User.name)
		.select(User.email)
		.distinct()
		.where((HasRole.parenttype == "User") & (User.enabled == 1) & (HasRole.role == "HR Manager"))
	)
	hr_managers = query.run(pluck=True)

	frappe.sendmail(
		recipients=hr_managers,
		subject=_("Failure of Automatic Allocation of Earned Leaves"),
		message=_(
			"Automatic Leave Allocation has failed for the following Earned Leaves: {0}. Please check {1} for more details."
		).format(allocations, get_link_to_form("Error Log", label=_("Error Log List"))),
	)


@frappe.whitelist()
def get_monthly_earned_leave(
	date_of_joining: str | datetime.date,
	annual_leaves: float,
	frequency: str,
	rounding: str | float,
	period_start_date: str | datetime.date | None = None,
	period_end_date: str | datetime.date | None = None,
	pro_rated: bool = True,
):
	earned_leaves = 0.0
	divide_by_frequency = {"Yearly": 1, "Half-Yearly": 2, "Quarterly": 4, "Monthly": 12}
	if annual_leaves:
		earned_leaves = flt(annual_leaves) / divide_by_frequency[frequency]

		if pro_rated:
			if not (period_start_date or period_end_date):
				today_date = frappe.flags.current_date or getdate()
				period_start_date, period_end_date = get_sub_period_start_and_end(today_date, frequency)

			earned_leaves = calculate_pro_rated_leaves(
				earned_leaves, date_of_joining, period_start_date, period_end_date, is_earned_leave=True
			)

		earned_leaves = round_earned_leaves(earned_leaves, rounding)

	return earned_leaves


def get_sub_period_start_and_end(date, frequency, effective_from=None):
	if frequency == "Half-Yearly" and effective_from:
		return get_half_year_periods(date, effective_from)

	return {
		"Monthly": (get_first_day(date), get_last_day(date)),
		"Quarterly": (get_quarter_start(date), get_quarter_ending(date)),
		"Half-Yearly": (get_semester_start(date), get_semester_end(date)),  # fallback only
		"Yearly": (get_year_start(date), get_year_ending(date)),
	}.get(frequency)


def round_earned_leaves(earned_leaves, rounding):
	if not rounding:
		return earned_leaves

	if rounding == "0.25":
		earned_leaves = round(earned_leaves * 4) / 4
	elif rounding == "0.5":
		earned_leaves = round(earned_leaves * 2) / 2
	else:
		earned_leaves = round(earned_leaves)

	return earned_leaves


def get_leave_allocations(date, leave_type):
	employee = frappe.qb.DocType("Employee")
	leave_allocation = frappe.qb.DocType("Leave Allocation")
	earned_leave_schedule = frappe.qb.DocType("Earned Leave Schedule")

	query = (
		frappe.qb.from_(leave_allocation)
		.join(employee)
		.on(leave_allocation.employee == employee.name)
		.left_join(earned_leave_schedule)
		.on(leave_allocation.name == earned_leave_schedule.parent)
		.select(
			leave_allocation.name,
			leave_allocation.employee,
			leave_allocation.from_date,
			leave_allocation.to_date,
			leave_allocation.leave_policy_assignment,
			leave_allocation.leave_policy,
			Count(earned_leave_schedule.parent).as_("earned_leave_schedule_exists"),
		)
		.where(
			(date >= leave_allocation.from_date)
			& (date <= leave_allocation.to_date)
			& (leave_allocation.docstatus == 1)
			& (leave_allocation.leave_type == leave_type)
			& (leave_allocation.leave_policy_assignment.isnotnull())
			& (leave_allocation.leave_policy.isnotnull())
			& (employee.status != "Left")
		)
		.groupby(leave_allocation.name)
	)
	return query.run(as_dict=1) or []


def get_earned_leaves():
	return frappe.get_all(
		"Leave Type",
		fields=[
			"name",
			"max_leaves_allowed",
			"earned_leave_frequency",
			"rounding",
			"allocate_on_day",
		],
		filters={"is_earned_leave": 1},
	)


def create_additional_leave_ledger_entry(allocation, leaves, date):
	"""Create leave ledger entry for leave types"""
	allocation.new_leaves_allocated = leaves
	allocation.from_date = date
	allocation.unused_leaves = 0
	allocation.create_leave_ledger_entry()


def get_expected_allocation_date_for_period(
	frequency, allocate_on_day, date, date_of_joining=None, effective_from=None
):
	try:
		doj = date_of_joining.replace(month=date.month, year=date.year)
	except (ValueError, AttributeError):
		doj = datetime.date(date.year, date.month, calendar.monthrange(date.year, date.month)[1])

	if frequency == "Half-Yearly" and effective_from:
		period_start, period_end = get_half_year_periods(date, effective_from)
		half_yearly_dates = {
			"First Day": period_start,
			"Last Day": period_end,
		}
	else:
		half_yearly_dates = {
			"First Day": get_semester_start(date),
			"Last Day": get_semester_end(date),
		}

	return {
		"Monthly": {
			"First Day": get_first_day(date),
			"Last Day": get_last_day(date),
			"Date of Joining": doj,
		},
		"Quarterly": {
			"First Day": get_quarter_start(date),
			"Last Day": get_quarter_ending(date),
		},
		"Half-Yearly": half_yearly_dates,
		"Yearly": {"First Day": get_year_start(date), "Last Day": get_year_ending(date)},
	}[frequency][allocate_on_day]


def get_salary_assignments(employee, payroll_period):
	start_date, end_date = frappe.db.get_value("Payroll Period", payroll_period, ["start_date", "end_date"])
	assignments = frappe.get_all(
		"Salary Structure Assignment",
		filters={"employee": employee, "docstatus": 1, "from_date": ["between", (start_date, end_date)]},
		fields=["*"],
		order_by="from_date",
	)

	if not assignments or getdate(assignments[0].from_date) > getdate(start_date):
		# if no assignments found for the given period
		# or the assignment has started in the middle of the period
		# get the last one assigned before the period start date
		past_assignment = frappe.get_all(
			"Salary Structure Assignment",
			filters={"employee": employee, "docstatus": 1, "from_date": ["<", start_date]},
			fields=["*"],
			order_by="from_date desc",
			limit=1,
		)

		if past_assignment:
			assignments = past_assignment + assignments

	return assignments


def get_sal_slip_total_benefit_given(employee, payroll_period, component=False):
	total_given_benefit_amount = 0
	start_date = payroll_period.start_date
	end_date = payroll_period.end_date

	ss = frappe.qb.DocType("Salary Slip")
	sd = frappe.qb.DocType("Salary Detail")
	query = (
		frappe.qb.from_(ss)
		.from_(sd)
		.select(Sum(sd.amount).as_("total_amount"))
		.where(
			(ss.employee == employee)
			& (ss.docstatus == 1)
			& (ss.name == sd.parent)
			& (sd.is_flexible_benefit == 1)
			& (sd.parentfield == "earnings")
			& (sd.parenttype == "Salary Slip")
			& (
				ss.start_date.between(start_date, end_date)
				| ss.end_date.between(start_date, end_date)
				| ((ss.start_date < start_date) & (ss.end_date > end_date))
			)
		)
	)

	if component:
		query = query.where(sd.salary_component == component)

	sum_of_given_benefit = query.run(as_dict=True)

	if sum_of_given_benefit and flt(sum_of_given_benefit[0].total_amount) > 0:
		total_given_benefit_amount = sum_of_given_benefit[0].total_amount
	return total_given_benefit_amount


def get_holiday_dates_for_employee(employee, start_date, end_date):
	"""return a list of holiday dates for the given employee between start_date and end_date"""
	# return only date
	holidays = get_holidays_for_employee(employee, start_date, end_date)

	return [cstr(h.holiday_date) for h in holidays]


def get_holidays_for_employee(employee, start_date, end_date, raise_exception=True, only_non_weekly=False):
	"""Get Holidays for a given employee

	`employee` (str)
	`start_date` (str or datetime)
	`end_date` (str or datetime)
	`raise_exception` (bool)
	`only_non_weekly` (bool)

	return: list of dicts with `holiday_date` and `description`
	"""
	from hrms.utils.holiday_list import get_holiday_list_ranges_for_employee, get_holidays_in_ranges

	holiday_list_ranges = get_holiday_list_ranges_for_employee(
		employee, start_date, end_date, raise_exception=raise_exception
	)
	return get_holidays_in_ranges(holiday_list_ranges, skip_weekly_offs=only_non_weekly)


@erpnext.allow_regional
def calculate_annual_eligible_hra_exemption(doc):
	# Don't delete this method, used for localization
	# Indian HRA Exemption Calculation
	return {}


@erpnext.allow_regional
def calculate_hra_exemption_for_period(doc):
	# Don't delete this method, used for localization
	# Indian HRA Exemption Calculation
	return {}


@erpnext.allow_regional
def calculate_tax_with_marginal_relief(tax_slab, tax_amount, annual_taxable_earning):
	# Don't delete this method, used for localization
	# Indian TDS Calculation
	return None


def get_previous_claimed_amount(employee, payroll_period, non_pro_rata=False, component=False):
	total_claimed_amount = 0
	ebc = frappe.qb.DocType("Employee Benefit Claim")
	query = (
		frappe.qb.from_(ebc)
		.select(Sum(ebc.claimed_amount).as_("total_amount"))
		.where(
			(ebc.employee == employee)
			& (ebc.docstatus == 1)
			& (ebc.claim_date.between(payroll_period.start_date, payroll_period.end_date))
		)
	)
	if non_pro_rata:
		query = query.where(ebc.pay_against_benefit_claim == 1)
	if component:
		query = query.where(ebc.earning_component == component)

	sum_of_claimed_amount = query.run(as_dict=True)
	if sum_of_claimed_amount and flt(sum_of_claimed_amount[0].total_amount) > 0:
		total_claimed_amount = sum_of_claimed_amount[0].total_amount
	return total_claimed_amount


def share_doc_with_approver(doc, user):
	if not user:
		return

	# if approver does not have permissions, share
	if not frappe.has_permission(doc=doc, ptype="submit", user=user):
		frappe.share.add_docshare(
			doc.doctype, doc.name, user, submit=1, flags={"ignore_share_permission": True}
		)

		frappe.msgprint(
			_("Shared document with the user {0} with 'Submit' permission").format(get_user_display_id(user)),
			alert=True,
		)

	# remove shared doc if approver changes
	doc_before_save = doc.get_doc_before_save()
	if doc_before_save:
		approvers = {
			"Leave Application": "leave_approver",
			"Expense Claim": "expense_approver",
			"Shift Request": "approver",
		}

		approver = approvers.get(doc.doctype)
		if doc_before_save.get(approver) != doc.get(approver):
			frappe.share.remove(doc.doctype, doc.name, doc_before_save.get(approver))


def validate_own_employee(doc, employee_field):
	if can_act_for_other_employees(doc.doctype):
		return

	employee = doc.get(employee_field)
	if not employee or frappe.db.get_value("Employee", employee, "user_id") != frappe.session.user:
		frappe.throw(
			_("{0} must be your own Employee record").format(_(doc.meta.get_label(employee_field))),
			frappe.PermissionError,
		)


def can_act_for_other_employees(doctype):
	roles_with_write = {
		perm.role for perm in frappe.get_meta(doctype).permissions if perm.write and not perm.permlevel
	}
	return bool((roles_with_write - SELF_SERVICE_ROLES) & set(frappe.get_roles()))


def validate_active_employee(employee, method=None):
	if isinstance(employee, dict | Document):
		employee = employee.get("employee")

	if employee and frappe.db.get_value("Employee", employee, "status") == "Inactive":
		frappe.throw(
			_("Transactions cannot be created for an Inactive Employee {0}.").format(
				get_link_to_form("Employee", employee)
			),
			InactiveEmployeeStatusError,
		)


def validate_employee_active_on(employee, date):
	status, relieving_date = frappe.db.get_value("Employee", employee, ["status", "relieving_date"]) or (
		None,
		None,
	)
	if status != "Active" or (relieving_date and date and getdate(relieving_date) < getdate(date)):
		frappe.throw(
			_("Employee {0} is not active on {1}.").format(
				get_link_to_form("Employee", employee), formatdate(date)
			),
			InactiveEmployeeStatusError,
		)


def validate_loan_repay_from_salary(doc, method=None):
	if doc.applicant_type == "Employee" and doc.repay_from_salary:
		from hrms.payroll.doctype.salary_structure_assignment.salary_structure_assignment import (
			get_employee_currency,
		)

		if not doc.applicant:
			frappe.throw(_("Please select an Applicant"))

		if not doc.company:
			frappe.throw(_("Please select a Company"))

		employee_currency = get_employee_currency(doc.applicant)
		company_currency = erpnext.get_company_currency(doc.company)
		if employee_currency != company_currency:
			frappe.throw(
				_(
					"Loan cannot be repayed from salary for Employee {0} because salary is processed in currency {1}"
				).format(doc.applicant, employee_currency)
			)

	if not doc.is_term_loan and doc.repay_from_salary:
		frappe.throw(_("Repay From Salary can be selected only for term loans"))


def get_matching_queries(
	bank_account,
	company,
	transaction,
	document_types,
	exact_match,
	account_from_to=None,
	from_date=None,
	to_date=None,
	filter_by_reference_date=None,
	from_reference_date=None,
	to_reference_date=None,
	common_filters=None,
):
	"""Returns matching queries for Bank Reconciliation"""
	queries = []
	if transaction.withdrawal > 0:
		if "expense_claim" in document_types:
			ec_amount_matching = get_ec_matching_query(
				bank_account, company, exact_match, from_date, to_date, common_filters
			)
			queries.extend([ec_amount_matching])

	return queries


def get_ec_matching_query(
	bank_account, company, exact_match, from_date=None, to_date=None, common_filters=None
):
	# get matching Expense Claim query
	filters = []
	ec = qb.DocType("Expense Claim")

	mode_of_payments = frappe.db.get_all(
		"Mode of Payment Account",
		filters={"default_account": bank_account, "company": company},
		pluck="parent",
	)
	company_currency = get_company_currency(company)

	filters.append(ec.docstatus == 1)
	filters.append(ec.is_paid == 1)
	filters.append(ec.company == company)
	filters.append(ec.clearance_date.isnull())

	account_filter = ec.bank_or_cash_account == bank_account
	if mode_of_payments:
		account_filter |= (IfNull(ec.bank_or_cash_account, "") == "") & ec.mode_of_payment.isin(
			mode_of_payments
		)
	filters.append(account_filter)

	if common_filters:
		ref_rank = frappe.qb.terms.Case().when(ec.employee == common_filters.party, 1).else_(0) + 1

		if exact_match:
			filters.append(ec.total_amount_reimbursed == common_filters.amount)
		else:
			filters.append(ec.total_amount_reimbursed.gt(0))
	else:
		ref_rank = ConstantColumn(1)

	if from_date and to_date:
		filters.append(ec.posting_date[from_date:to_date])

	ec_query = (
		qb.from_(ec)
		.select(
			ref_rank.as_("rank"),
			ConstantColumn("Expense Claim").as_("doctype"),
			ec.name,
			ec.total_amount_reimbursed.as_("paid_amount"),
			ConstantColumn("").as_("reference_no"),
			ConstantColumn("").as_("reference_date"),
			ec.employee.as_("party"),
			ConstantColumn("Employee").as_("party_type"),
			ec.posting_date,
			ConstantColumn(company_currency).as_("currency"),
		)
		.where(Criterion.all(filters))
	)

	if from_date and to_date:
		ec_query = ec_query.orderby(ec.posting_date)

	return ec_query


def validate_bulk_tool_fields(
	self, fields: list, employees: list, from_date: str | None = None, to_date: str | None = None
) -> None:
	for d in fields:
		if not self.get(d):
			frappe.throw(_("{0} is required").format(_(self.meta.get_label(d))), title=_("Missing Field"))
	if self.get(from_date) and self.get(to_date):
		self.validate_from_to_dates(from_date, to_date)
	if not employees:
		frappe.throw(
			_("Please select at least one employee to perform this action."),
			title=_("No Employees Selected"),
		)


def notify_bulk_action_status(doctype: str, failure: list, success: list) -> None:
	frappe.clear_messages()

	msg = ""
	title = ""
	if failure:
		msg += _("Failed to create/submit {0} for employees:").format(doctype)
		msg += " " + comma_and(failure, False) + "<hr>"
		msg += (
			_("Check {0} for more details")
			.format("<a href='/app/List/Error Log?reference_doctype={0}'>{1}</a>")
			.format(doctype, _("Error Log"))
		)

		if success:
			title = _("Partial Success")
			msg += "<hr>"
		else:
			title = _("Creation Failed")
	else:
		title = _("Success")

	if success:
		msg += _("Successfully created {0} for employees:").format(doctype)
		msg += " " + comma_and(success, False)

	if failure:
		indicator = "orange" if success else "red"
	else:
		indicator = "green"

	frappe.msgprint(
		msg,
		indicator=indicator,
		title=title,
		is_minimizable=True,
	)


@frappe.whitelist()
def set_geolocation_from_coordinates(doc: Document):
	if not frappe.db.get_single_value("HR Settings", "allow_geolocation_tracking"):
		return

	if not (doc.latitude and doc.longitude):
		return

	doc.geolocation = frappe.json.dumps(
		{
			"type": "FeatureCollection",
			"features": [
				{
					"type": "Feature",
					"properties": {},
					# geojson needs coordinates in reverse order: long, lat instead of lat, long
					"geometry": {"type": "Point", "coordinates": [doc.longitude, doc.latitude]},
				}
			],
		}
	)


def get_distance_between_coordinates(lat1, long1, lat2, long2):
	from math import asin, cos, pi, sqrt

	r = 6371
	p = pi / 180

	a = 0.5 - cos((lat2 - lat1) * p) / 2 + cos(lat1 * p) * cos(lat2 * p) * (1 - cos((long2 - long1) * p)) / 2
	return 2 * r * asin(sqrt(a)) * 1000


def check_app_permission():
	"""Check if user has permission to access the app (for showing the app on app screen)"""
	if frappe.session.user == "Administrator":
		return True

	# Website Users cannot access desk routes, so don't show the app to them
	# This prevents redirect to /desk/people followed by 403 Forbidden
	user_type = frappe.get_cached_value("User", frappe.session.user, "user_type")
	if user_type == "Website User":
		return False

	if frappe.has_permission("Employee", ptype="read"):
		return True

	return False


def get_exact_month_diff(string_ed_date: DateTimeLikeObject, string_st_date: DateTimeLikeObject) -> int:
	"""Return the difference between given two dates in months."""
	ed_date = getdate(string_ed_date)
	st_date = getdate(string_st_date)
	diff = (ed_date.year - st_date.year) * 12 + ed_date.month - st_date.month

	# count the last month only if end date's day > start date's day
	# to handle cases like 16th Jul 2024 - 15th Jul 2025
	# where framework's month_diff will calculate diff as 13 months
	if ed_date.day >= st_date.day:
		diff += 1
	return diff


def get_semester_start(date):
	if date.month <= 6:
		return get_year_start(date)
	else:
		return add_months(get_year_start(date), 6)


def get_semester_end(date):
	if date.month > 6:
		return get_year_ending(date)
	else:
		return add_months(get_year_ending(date), -6)


def get_complete_month_count(date, effective_from):
	"""Returns count of complete months from effective_from to date, accounting for day-of-month."""
	month_count = (date.year - effective_from.year) * 12 + (date.month - effective_from.month)
	# ignore a smaller day caused by a shorter month (e.g. 31st -> 28th)
	if date.day < effective_from.day and date != get_last_day(date):
		month_count -= 1
	return month_count


def get_half_year_periods(date, effective_from):
	"""Return (start, end) of the half-year period containing date, relative to effective_from."""
	effective_from = getdate(effective_from)
	date = getdate(date)

	half_years_passed = get_complete_month_count(date, effective_from) // 6

	half_year_start = add_months(effective_from, half_years_passed * 6)
	half_year_end = add_days(add_months(half_year_start, 6), -1)

	return half_year_start, half_year_end


def notify_hr(doc: Document, subject: str, message: str | None = None):
	"""Tell the HR users who may read `doc` about it, in their notifications.

	A Notification for a role reaches every user with the role, including HR users whose user
	permissions keep them away from this employee, so the recipients are picked here.
	"""
	from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
	from frappe.utils.user import get_users_with_role

	users = set(get_users_with_role("HR User")) | set(get_users_with_role("HR Manager"))
	users = [user for user in users if frappe.has_permission(doc=doc, ptype="read", user=user)]
	if not users:
		return

	enqueue_create_notification(
		frappe.get_all("User", filters={"name": ["in", users]}, pluck="email"),
		{
			"type": "Alert",
			"document_type": doc.doctype,
			"document_name": doc.name,
			"subject": subject,
			"email_content": message,
			"from_user": doc.owner,
		},
	)
