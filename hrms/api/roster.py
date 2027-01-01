import frappe
from frappe import _
from frappe.utils import add_days, date_diff

from erpnext.setup.doctype.employee.employee import get_holiday_list_for_employee

from hrms.hr.doctype.shift_assignment.shift_assignment import ShiftAssignment
from hrms.hr.doctype.shift_assignment_tool.shift_assignment_tool import create_shift_assignment
from hrms.hr.doctype.shift_schedule.shift_schedule import get_or_insert_shift_schedule
from hrms.telemetry import capture

ALLOWED_EMPLOYEE_FILTERS = {
	"status",
	"company",
	"department",
	"branch",
	"designation",
	"employee_name",
}

ALLOWED_SHIFT_FILTERS = {
	"shift_type",
	"status",
	"shift_location",
}


def _validate_employee_filters(employee_filters: dict[str, str]) -> None:
	for key in employee_filters:
		if key not in ALLOWED_EMPLOYEE_FILTERS:
			frappe.throw(
				_("Invalid employee filter: {0}").format(frappe.bold(key)),
				frappe.PermissionError,
			)


def _validate_shift_filters(shift_filters: dict[str, str]) -> None:
	for key in shift_filters:
		if key not in ALLOWED_SHIFT_FILTERS:
			frappe.throw(
				_("Invalid shift filter: {0}").format(frappe.bold(key)),
				frappe.PermissionError,
			)


FILTER_DOCTYPES = (
	"Company",
	"Department",
	"Branch",
	"Designation",
	"Shift Type",
	"Shift Location",
)


@frappe.whitelist()
def get_default_company() -> str:
	return frappe.defaults.get_user_default("Company")


@frappe.whitelist()
def get_permitted_filter_doctypes() -> list[str]:
	"""Return the filter doctypes the user can list, so the roster only loads those filters."""
	return [doctype for doctype in FILTER_DOCTYPES if frappe.has_permission(doctype, "select")]


@frappe.whitelist()
def get_events(
	month_start: str, month_end: str, employee_filters: dict[str, str], shift_filters: dict[str, str]
) -> dict[str, list[dict]]:
	_validate_employee_filters(employee_filters)
	_validate_shift_filters(shift_filters)
	holidays = get_holidays(month_start, month_end, employee_filters)
	leaves = get_leaves(month_start, month_end, employee_filters)
	shifts = get_shifts(month_start, month_end, employee_filters, shift_filters)

	events = {}
	for event in [holidays, leaves, shifts]:
		for key, value in event.items():
			if key in events:
				events[key].extend(value)
			else:
				events[key] = value
	return events


@frappe.whitelist()
def get_schedule_from_assignment(shift_schedule_assignment: str):
	frappe.has_permission("Shift Schedule Assignment", "read", shift_schedule_assignment, throw=True)
	shift_schedule = frappe.db.get_value(
		"Shift Schedule Assignment", shift_schedule_assignment, "shift_schedule"
	)
	frequency = frappe.db.get_value("Shift Schedule", shift_schedule, "frequency")
	repeat_on_days = frappe.get_all("Assignment Rule Day", filters={"parent": shift_schedule}, pluck="day")
	return {"frequency": frequency, "repeat_on_days": repeat_on_days}


@frappe.whitelist(methods=["POST"])
def create_shift_schedule_assignment(
	employee: str,
	company: str,
	shift_type: str,
	status: str,
	start_date: str,
	end_date: str | None,
	repeat_on_days: list[str],
	frequency: str,
	shift_location: str | None = None,
) -> None:
	frappe.has_permission("Employee", "read", employee, throw=True)
	frappe.has_permission("Shift Schedule Assignment", "create", throw=True)
	shift_schedule = get_or_insert_shift_schedule(shift_type, frequency, repeat_on_days)
	shift_schedule_assignment = frappe.get_doc(
		{
			"doctype": "Shift Schedule Assignment",
			"shift_schedule": shift_schedule,
			"employee": employee,
			"company": company,
			"shift_status": status,
			"shift_location": shift_location,
			"enabled": 0 if end_date else 1,
		}
	).insert()

	capture(
		"shift_schedule_assignment_created",
		{
			"frequency": frequency,
			"status": status,
			"has_end_date": bool(end_date),
			"repeat_on_days": len(repeat_on_days or []),
		},
	)

	if not end_date or date_diff(end_date, start_date) <= 90:
		return shift_schedule_assignment.create_shifts(start_date, end_date)

	frappe.enqueue(
		shift_schedule_assignment.create_shifts, timeout=4500, start_date=start_date, end_date=end_date
	)


@frappe.whitelist(methods=["POST"])
def delete_shift_schedule_assignment(shift_schedule_assignment: str) -> None:
	shift_schedule_assignment_doc = frappe.get_doc("Shift Schedule Assignment", shift_schedule_assignment)
	shift_schedule_assignment_doc.check_permission("delete")

	for shift_assignment_name in frappe.get_all(
		"Shift Assignment", {"shift_schedule_assignment": shift_schedule_assignment}, pluck="name"
	):
		shift_assignment_doc = frappe.get_doc("Shift Assignment", shift_assignment_name)
		frappe.has_permission("Employee", "read", shift_assignment_doc.employee, throw=True)
		shift_assignment_doc.check_permission("cancel" if shift_assignment_doc.docstatus == 1 else "delete")
		if shift_assignment_doc.docstatus == 1:
			shift_assignment_doc.cancel()
		frappe.delete_doc("Shift Assignment", shift_assignment_name, ignore_permissions=True)
	frappe.delete_doc("Shift Schedule Assignment", shift_schedule_assignment, ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def swap_shift(
	src_shift: str, src_date: str, tgt_employee: str, tgt_date: str, tgt_shift: str | None
) -> None:
	if src_shift == tgt_shift:
		frappe.throw(_("Source and target shifts cannot be the same"))

	src_shift_doc = frappe.get_doc("Shift Assignment", src_shift)
	frappe.has_permission("Employee", "read", src_shift_doc.employee, throw=True)
	src_shift_doc.check_permission("write")

	frappe.has_permission("Employee", "read", tgt_employee, throw=True)
	frappe.has_permission("Shift Assignment", "create", throw=True)

	if tgt_shift:
		tgt_shift_doc = frappe.get_doc("Shift Assignment", tgt_shift)
		frappe.has_permission("Employee", "read", tgt_shift_doc.employee, throw=True)
		tgt_shift_doc.check_permission("write")
		tgt_company = tgt_shift_doc.company
		break_shift(tgt_shift_doc, tgt_date)
	else:
		tgt_company = frappe.db.get_value("Employee", tgt_employee, "company")

	# All guards passed and the swap is proceeding — capture only successful attempts.
	capture("shift_swapped", {"mutual_swap": bool(tgt_shift)})

	break_shift(src_shift_doc, src_date)
	insert_shift(
		tgt_employee,
		tgt_company,
		src_shift_doc.shift_type,
		tgt_date,
		tgt_date,
		src_shift_doc.status,
		src_shift_doc.shift_location,
	)

	if tgt_shift:
		insert_shift(
			src_shift_doc.employee,
			src_shift_doc.company,
			tgt_shift_doc.shift_type,
			src_date,
			src_date,
			tgt_shift_doc.status,
			tgt_shift_doc.shift_location,
		)


@frappe.whitelist(methods=["POST"])
def break_shift(assignment: str | ShiftAssignment, date: str) -> None:
	if isinstance(assignment, str):
		assignment = frappe.get_doc("Shift Assignment", assignment)

	frappe.has_permission("Employee", "read", assignment.employee, throw=True)
	assignment.check_permission("write")

	if assignment.end_date and date_diff(assignment.end_date, date) < 0:
		frappe.throw(_("Cannot break shift after end date"))
	if date_diff(assignment.start_date, date) > 0:
		frappe.throw(_("Cannot break shift before start date"))

	employee = assignment.employee
	company = assignment.company
	shift_type = assignment.shift_type
	status = assignment.status
	end_date = assignment.end_date
	shift_location = assignment.shift_location
	shift_schedule_assignment = assignment.shift_schedule_assignment

	if date_diff(date, assignment.start_date) == 0:
		assignment.cancel()
		assignment.delete()
	else:
		assignment.end_date = add_days(date, -1)
		assignment.save()

	if not end_date or date_diff(end_date, date) > 0:
		create_shift_assignment(
			employee,
			company,
			shift_type,
			add_days(date, 1),
			end_date,
			status,
			shift_location,
			shift_schedule_assignment,
		)


@frappe.whitelist(methods=["POST"])
def insert_shift(
	employee: str,
	company: str,
	shift_type: str,
	start_date: str,
	end_date: str | None,
	status: str,
	shift_location: str | None = None,
) -> None:
	frappe.has_permission("Employee", "read", employee, throw=True)
	frappe.has_permission("Shift Assignment", "create", throw=True)
	shift_location = shift_location or None
	filters = {
		"doctype": "Shift Assignment",
		"employee": employee,
		"company": company,
		"shift_type": shift_type,
		"status": status,
		"shift_location": shift_location or ["is", "not set"],
		"shift_schedule_assignment": ["is", "not set"],
		"docstatus": 1,
	}
	prev_shift = frappe.db.exists(dict({"end_date": add_days(start_date, -1)}, **filters))
	next_shift = (
		frappe.db.exists(dict({"start_date": add_days(end_date, 1)}, **filters)) if end_date else None
	)

	if prev_shift or next_shift:
		# Adjacent assignments are extended with db.set_value, which skips validation.
		validate_new_shift_dates(employee, company, shift_type, start_date, end_date, status, shift_location)

	if prev_shift:
		prev_shift_doc = frappe.get_doc("Shift Assignment", prev_shift)
		prev_shift_doc.check_permission("write")
		if next_shift:
			frappe.has_permission("Shift Assignment", "write", next_shift, throw=True)
			end_date = frappe.db.get_value("Shift Assignment", next_shift, "end_date")
			frappe.has_permission("Shift Assignment", "delete", next_shift, throw=True)
			frappe.db.set_value("Shift Assignment", next_shift, "docstatus", 2)
			frappe.delete_doc("Shift Assignment", next_shift)
		prev_shift_doc.end_date = end_date or None
		prev_shift_doc.save()

	elif next_shift:
		next_shift_doc = frappe.get_doc("Shift Assignment", next_shift)
		next_shift_doc.check_permission("write")
		next_shift_doc.start_date = start_date
		next_shift_doc.validate()
		next_shift_doc.db_set("start_date", start_date)

	else:
		create_shift_assignment(employee, company, shift_type, start_date, end_date, status, shift_location)


def validate_new_shift_dates(
	employee: str,
	company: str,
	shift_type: str,
	start_date: str,
	end_date: str | None,
	status: str,
	shift_location: str | None = None,
) -> None:
	frappe.get_doc(
		{
			"doctype": "Shift Assignment",
			"employee": employee,
			"company": company,
			"shift_type": shift_type,
			"start_date": start_date,
			"end_date": end_date,
			"status": status,
			"shift_location": shift_location,
		}
	).validate()


def get_holidays(month_start: str, month_end: str, employee_filters: dict[str, str]) -> dict[str, list[dict]]:
	_validate_employee_filters(employee_filters)
	holidays = {}
	holiday_lists = {}

	for employee in frappe.get_list("Employee", filters=employee_filters, pluck="name"):
		if not (
			holiday_list := get_holiday_list_for_employee(employee, raise_exception=False, as_on=month_end)
		):
			continue
		if holiday_list not in holiday_lists:
			holiday_lists[holiday_list] = frappe.get_all(
				"Holiday",
				filters={"parent": holiday_list, "holiday_date": ["between", [month_start, month_end]]},
				fields=["name as holiday", "holiday_date", "description", "weekly_off"],
			)
		holidays[employee] = holiday_lists[holiday_list].copy()

	return holidays


def get_leaves(month_start: str, month_end: str, employee_filters: dict[str, str]) -> dict[str, list[dict]]:
	_validate_employee_filters(employee_filters)
	LeaveApplication = frappe.qb.DocType("Leave Application")
	Employee = frappe.qb.DocType("Employee")

	query = frappe.qb.get_query(
		"Leave Application",
		fields=[
			LeaveApplication.name.as_("leave"),
			LeaveApplication.employee,
			LeaveApplication.leave_type,
			LeaveApplication.from_date,
			LeaveApplication.to_date,
		],
		filters={
			"docstatus": 1,
			"status": "Approved",
			"from_date": ("<=", month_end),
			"to_date": (">=", month_start),
		},
		ignore_permissions=False,
	)

	query = query.left_join(Employee).on(LeaveApplication.employee == Employee.name)

	for filter in employee_filters:
		query = query.where(Employee[filter] == employee_filters[filter])

	return group_by_employee(query.run(as_dict=True))


def get_shifts(
	month_start: str, month_end: str, employee_filters: dict[str, str], shift_filters: dict[str, str]
) -> dict[str, list[dict]]:
	_validate_employee_filters(employee_filters)
	_validate_shift_filters(shift_filters)
	ShiftAssignment = frappe.qb.DocType("Shift Assignment")
	ShiftType = frappe.qb.DocType("Shift Type")
	Employee = frappe.qb.DocType("Employee")

	query = frappe.qb.get_query(
		"Shift Assignment",
		fields=[
			ShiftAssignment.name,
			ShiftAssignment.employee,
			ShiftAssignment.shift_type,
			ShiftAssignment.shift_location,
			ShiftAssignment.start_date,
			ShiftAssignment.end_date,
			ShiftAssignment.status,
			ShiftAssignment.shift_schedule_assignment,
		],
		filters={
			"docstatus": 1,
			"start_date": ("<=", month_end),
		},
		ignore_permissions=False,
	)

	# end_date is open-ended (None for shifts with no defined end) — must be
	# expressed as an OR, which the filters dict can't represent cleanly.
	query = query.where((ShiftAssignment.end_date >= month_start) | (ShiftAssignment.end_date.isnull()))

	query = (
		query.left_join(ShiftType)
		.on(ShiftAssignment.shift_type == ShiftType.name)
		.select(ShiftType.start_time, ShiftType.end_time, ShiftType.color)
		.left_join(Employee)
		.on(ShiftAssignment.employee == Employee.name)
	)

	for filter in employee_filters:
		query = query.where(Employee[filter] == employee_filters[filter])

	for filter in shift_filters:
		query = query.where(ShiftAssignment[filter] == shift_filters[filter])

	return group_by_employee(query.run(as_dict=True))


def group_by_employee(events: list[dict]) -> dict[str, list[dict]]:
	grouped_events = {}
	for event in events:
		grouped_events.setdefault(event["employee"], []).append(
			{k: v for k, v in event.items() if k != "employee"}
		)
	return grouped_events
