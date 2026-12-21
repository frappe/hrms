# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt


from datetime import date

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.terms import ValueWrapper
from frappe.utils import (
	add_days,
	cint,
	create_batch,
	cstr,
	format_date,
	get_datetime,
	get_link_to_form,
	getdate,
	nowdate,
)
from frappe.utils.background_jobs import get_job

import hrms
from hrms.hr.doctype.shift_assignment.shift_assignment import has_overlapping_timings
from hrms.hr.utils import (
	get_holidays_for_employee,
	validate_active_employee,
	validate_date_range_length,
)
from hrms.utils.holiday_list import get_holiday_dates_between_range


class DuplicateAttendanceError(frappe.ValidationError):
	pass


class OverlappingShiftAttendanceError(frappe.ValidationError):
	pass


class Attendance(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		actual_overtime_duration: DF.Float
		amended_from: DF.Link | None
		attendance_date: DF.Date
		attendance_request: DF.Link | None
		company: DF.Link
		department: DF.Link | None
		early_exit: DF.Check
		employee: DF.Link
		employee_name: DF.Data | None
		half_day_status: DF.Literal["", "Present", "Absent"]
		in_time: DF.Datetime | None
		late_entry: DF.Check
		leave_application: DF.Link | None
		leave_type: DF.Link | None
		modify_half_day_status: DF.Check
		naming_series: DF.Literal["HR-ATT-.YYYY.-"]
		out_time: DF.Datetime | None
		overtime_type: DF.Link | None
		shift: DF.Link | None
		standard_working_hours: DF.Float
		status: DF.Literal["", "Present", "Absent", "On Leave", "Half Day", "Work From Home"]
		working_hours: DF.Float
	# end: auto-generated types

	def before_insert(self):
		if self.half_day_status == "":
			self.half_day_status = None

	def validate(self):
		from erpnext.controllers.status_updater import validate_status

		validate_status(self.status, ["Present", "Absent", "On Leave", "Half Day", "Work From Home"])
		validate_active_employee(self.employee)
		self.validate_attendance_date()
		self.validate_duplicate_record()
		self.validate_overlapping_shift_attendance()
		self.validate_employee_status()
		self.check_leave_record()

	def on_cancel(self):
		self.unlink_attendance_from_checkins()

	def validate_attendance_date(self):
		date_of_joining = frappe.db.get_value("Employee", self.employee, "date_of_joining")

		if date_of_joining and getdate(self.attendance_date) < getdate(date_of_joining):
			frappe.throw(
				_("Attendance date {0} can not be less than employee {1}'s joining date: {2}").format(
					frappe.bold(format_date(self.attendance_date)),
					frappe.bold(self.employee),
					frappe.bold(format_date(date_of_joining)),
				)
			)

	def validate_duplicate_record(self):
		duplicate = self.get_duplicate_attendance_record()

		if duplicate:
			frappe.throw(
				_("Attendance for employee {0} is already marked for the date {1}: {2}").format(
					frappe.bold(self.employee),
					frappe.bold(format_date(self.attendance_date)),
					get_link_to_form("Attendance", duplicate),
				),
				title=_("Duplicate Attendance"),
				exc=DuplicateAttendanceError,
			)

	def get_duplicate_attendance_record(self) -> str | None:
		Attendance = frappe.qb.DocType("Attendance")
		query = (
			frappe.qb.from_(Attendance)
			.select(Attendance.name)
			.where(
				(Attendance.employee == self.employee)
				& (Attendance.docstatus < 2)
				& (Attendance.attendance_date == self.attendance_date)
				& (Attendance.name != self.name)
			)
			.for_update()
		)

		if self.shift:
			query = query.where(
				((Attendance.shift.isnull()) | (Attendance.shift == ""))
				| (
					((Attendance.shift.isnotnull()) | (Attendance.shift != ""))
					& (Attendance.shift == self.shift)
				)
			)

		duplicate = query.run(pluck=True)

		return duplicate[0] if duplicate else None

	def validate_overlapping_shift_attendance(self):
		attendance = self.get_overlapping_shift_attendance()

		if attendance:
			frappe.throw(
				_("Attendance for employee {0} is already marked for an overlapping shift {1}: {2}").format(
					frappe.bold(self.employee),
					frappe.bold(attendance.shift),
					get_link_to_form("Attendance", attendance.name),
				),
				title=_("Overlapping Shift Attendance"),
				exc=OverlappingShiftAttendanceError,
			)

	def get_overlapping_shift_attendance(self) -> dict:
		if not self.shift:
			return {}

		Attendance = frappe.qb.DocType("Attendance")
		same_date_attendance = (
			frappe.qb.from_(Attendance)
			.select(Attendance.name, Attendance.shift)
			.where(
				(Attendance.employee == self.employee)
				& (Attendance.docstatus < 2)
				& (Attendance.attendance_date == self.attendance_date)
				& (Attendance.shift != self.shift)
				& (Attendance.name != self.name)
			)
		).run(as_dict=True)

		for d in same_date_attendance:
			if has_overlapping_timings(self.shift, d.shift):
				return d

		return {}

	def validate_employee_status(self):
		if frappe.db.get_value("Employee", self.employee, "status") == "Inactive":
			frappe.throw(_("Cannot mark attendance for an Inactive employee {0}").format(self.employee))

	def check_leave_record(self):
		LeaveApplication = frappe.qb.DocType("Leave Application")
		leave_record = (
			frappe.qb.from_(LeaveApplication)
			.select(
				LeaveApplication.leave_type,
				LeaveApplication.half_day,
				LeaveApplication.half_day_date,
				LeaveApplication.name,
			)
			.where(
				(LeaveApplication.employee == self.employee)
				& (self.attendance_date >= LeaveApplication.from_date)
				& (self.attendance_date <= LeaveApplication.to_date)
				& (LeaveApplication.status == "Approved")
				& (LeaveApplication.docstatus == 1)
			)
		).run(as_dict=True)

		if leave_record:
			for d in leave_record:
				self.leave_type = d.leave_type
				self.leave_application = d.name
				if d.half_day_date == getdate(self.attendance_date):
					self.status = "Half Day"
					frappe.msgprint(
						_("Employee {0} on Half day on {1}").format(
							self.employee, format_date(self.attendance_date)
						)
					)
				else:
					self.status = "On Leave"
					frappe.msgprint(
						_("Employee {0} is on Leave on {1}").format(
							self.employee, format_date(self.attendance_date)
						)
					)

		if self.status in ("On Leave", "Half Day"):
			if not leave_record:
				self.modify_half_day_status = 0
				self.half_day_status = "Absent"
				frappe.msgprint(
					_("No leave record found for employee {0} on {1}").format(
						self.employee, format_date(self.attendance_date)
					),
					alert=1,
				)
		elif self.leave_type:
			self.leave_type = None
			self.leave_application = None

	def validate_employee(self):
		Employee = frappe.qb.DocType("Employee")
		emp = (
			frappe.qb.from_(Employee)
			.select(Employee.name)
			.where((Employee.name == self.employee) & (Employee.status == "Active"))
		).run()
		if not emp:
			frappe.throw(_("Employee {0} is not active or does not exist").format(self.employee))

	def unlink_attendance_from_checkins(self):
		EmployeeCheckin = frappe.qb.DocType("Employee Checkin")
		linked_logs = (
			frappe.qb.from_(EmployeeCheckin)
			.select(EmployeeCheckin.name)
			.where(EmployeeCheckin.attendance == self.name)
			.for_update()
			.run(as_dict=True)
		)

		if linked_logs:
			(
				frappe.qb.update(EmployeeCheckin)
				.set("attendance", "")
				.where(EmployeeCheckin.attendance == self.name)
			).run()

			frappe.msgprint(
				msg=_("Unlinked Attendance record from Employee Checkins: {}").format(
					", ".join(get_link_to_form("Employee Checkin", log.name) for log in linked_logs)
				),
				title=_("Unlinked logs"),
				indicator="blue",
				is_minimizable=True,
				wide=True,
			)

	def on_update(self):
		self.publish_update()

	def after_delete(self):
		self.publish_update()

	def publish_update(self):
		employee_user = frappe.db.get_value("Employee", self.employee, "user_id", cache=True)
		hrms.refetch_resource("hrms:attendance_calendar_events", employee_user)


@frappe.whitelist()
def get_events(
	start: date | str,
	end: date | str,
	filters: str | list | None = None,
	order_by: str | None = None,
) -> list[dict]:
	employee = frappe.db.get_value("Employee", {"user_id": frappe.session.user})
	if not employee:
		return []

	if isinstance(filters, str):
		import json

		filters = json.loads(filters)
	if not filters:
		filters = []
	filters.append(["attendance_date", "between", [get_datetime(start).date(), get_datetime(end).date()]])
	attendance_records = add_attendance(filters, order_by)
	add_holidays(attendance_records, start, end, employee)
	return attendance_records


def add_attendance(filters, order_by=None):
	attendance = frappe.get_list(
		"Attendance",
		fields=[
			"name",
			ValueWrapper("Attendance").as_("doctype"),
			"attendance_date",
			"employee_name",
			"status",
			"docstatus",
		],
		filters=filters,
		order_by=order_by,
	)
	for record in attendance:
		record["title"] = f"{record['employee_name']} : {record['status']}"
	return attendance


def add_holidays(events, start, end, employee=None):
	holidays = get_holidays_for_employee(employee, start, end)
	if not holidays:
		return

	for holiday in holidays:
		events.append(
			{
				"doctype": "Holiday",
				"attendance_date": holiday.holiday_date,
				"title": _("Holiday") + ": " + cstr(holiday.description),
				"name": holiday.name,
				"allDay": 1,
			}
		)


def mark_attendance(
	employee,
	attendance_date,
	status,
	shift=None,
	leave_type=None,
	late_entry=False,
	early_exit=False,
	half_day_status=None,
):
	savepoint = "attendance_creation"

	try:
		frappe.db.savepoint(savepoint)
		attendance = frappe.new_doc("Attendance")
		attendance.update(
			{
				"doctype": "Attendance",
				"employee": employee,
				"attendance_date": attendance_date,
				"status": status,
				"shift": shift,
				"leave_type": leave_type,
				"late_entry": late_entry,
				"early_exit": early_exit,
				"half_day_status": half_day_status,
			}
		)
		attendance.insert()
		attendance.submit()
	except (DuplicateAttendanceError, OverlappingShiftAttendanceError):
		frappe.db.rollback(save_point=savepoint)
		return

	return attendance.name


def validate_employee_access(employees: list[str], company: str | None = None) -> None:
	"""Single permission-aware query for all employees, run before any loop."""
	if not employees:
		return

	if any(not isinstance(e, str) or not e for e in employees):
		frappe.throw(_("Employee must be a non-empty string."), frappe.ValidationError)

	employees = list(dict.fromkeys(employees))

	accessible = frappe.get_list(
		"Employee", filters={"name": ["in", employees]}, fields=["name", "company"], limit=0
	)
	company_map = {d.name: d.company for d in accessible}

	if denied := [e for e in employees if e not in company_map]:
		frappe.throw(
			_("You do not have access to Employee {0}").format(", ".join(frappe.bold(e) for e in denied)),
			frappe.PermissionError,
		)

	if company and (mismatched := [e for e, c in company_map.items() if c != company]):
		frappe.throw(
			_("Employee {0} does not belong to Company {1}").format(
				", ".join(frappe.bold(e) for e in mismatched), frappe.bold(company)
			)
		)


@frappe.whitelist(methods=["POST"])
def mark_bulk_attendance(data: str | dict):
	import json

	if isinstance(data, str):
		data = json.loads(data)
	data = frappe._dict(data)
	if not isinstance(data.employee, str) or not data.employee:
		frappe.throw(_("Employee must be a non-empty string."), frappe.ValidationError)
	if not isinstance(data.unmarked_days, list):
		frappe.throw(_("Unmarked days must be a list of dates."), frappe.ValidationError)

	frappe.has_permission("Attendance", "create", throw=True)
	validate_employee_access([data.employee])
	if not data.unmarked_days:
		frappe.throw(_("Please select a date."))
		return
	if len(data.unmarked_days) > 10 or frappe.flags.test_bg_job:
		job_id = f"process_bulk_attendance_for_employee_{data.employee}"
		job = frappe.enqueue(
			process_bulk_attendance_in_batches, data=data, job_id=job_id, timeout=600, deduplicate=True
		)
		if job:
			message = _(
				"Bulk attendance marking is queued with a background job. It may take a while. You can monitor the job status {0}"
			).format(get_link_to_form("RQ Job", job.id, label="here"))
		else:
			message = _(
				"Bulk attendance marking is already in progress for employee {0}. You can monitor the job status {1}"
			).format(frappe.bold(data.employee), get_link_to_form("RQ Job", get_job(job_id).id, label="here"))
		frappe.msgprint(message, allow_dangerous_html=True)
	else:
		failed = process_bulk_attendance_in_batches(data, notify=False)
		if failed:
			frappe.msgprint(get_bulk_attendance_failure_message(failed), indicator="red")
		if len(failed) < len(data.unmarked_days):
			frappe.msgprint(_("Attendance marked successfully."), alert=True)


def get_bulk_attendance_failure_message(failed_dates):
	return _("Attendance could not be marked for the following dates: {0}").format(
		", ".join(frappe.bold(format_date(d)) for d in failed_dates)
	)


def process_bulk_attendance_in_batches(data, chunk_size=20, notify=True):
	savepoint = "mark_bulk_attendance"
	failed = []
	for days in create_batch(data.unmarked_days, chunk_size):
		for attendance_date in days:
			try:
				frappe.db.savepoint(savepoint)
				doc_dict = {
					"doctype": "Attendance",
					"employee": data.employee,
					"attendance_date": getdate(attendance_date),
					"status": data.status,
					"half_day_status": "Absent" if data.status == "Half Day" else None,
					"shift": data.shift,
				}
				attendance = frappe.get_doc(doc_dict).insert()
				attendance.submit()
			except (DuplicateAttendanceError, OverlappingShiftAttendanceError, Exception):
				if not frappe.flags.in_test:
					frappe.db.rollback(save_point=savepoint)
				failed.append(attendance_date)
				continue
		if not frappe.flags.in_test:
			frappe.db.commit()  # nosemgrep

	if failed and notify:
		frappe.publish_realtime(
			"msgprint",
			{"message": get_bulk_attendance_failure_message(failed), "indicator": "red"},
			user=frappe.session.user,
		)

	return failed


@frappe.whitelist()
def get_unmarked_days(
	employee: str, from_date: str | date, to_date: str | date, exclude_holidays: str | int = 0
) -> list:
	frappe.has_permission("Employee", "read", employee, throw=True)
	joining_date, relieving_date = frappe.get_cached_value(
		"Employee", employee, ["date_of_joining", "relieving_date"]
	)

	from_date = max(getdate(from_date), joining_date or getdate(from_date))
	to_date = min(getdate(to_date), relieving_date or getdate(to_date))
	validate_date_range_length(from_date, to_date)

	records = frappe.get_all(
		"Attendance",
		fields=["attendance_date", "employee"],
		filters=[
			["attendance_date", ">=", from_date],
			["attendance_date", "<=", to_date],
			["employee", "=", employee],
			["docstatus", "!=", 2],
		],
	)

	marked_days = [getdate(record.attendance_date) for record in records]

	if cint(exclude_holidays):
		holiday_dates = get_holiday_dates_between_range(
			employee, from_date, to_date, raise_exception_for_holiday_list=False
		)
		holidays = [getdate(record) for record in holiday_dates]
		marked_days.extend(holidays)

	unmarked_days = []

	while from_date <= to_date:
		if from_date not in marked_days:
			unmarked_days.append(from_date)

		from_date = add_days(from_date, 1)

	return unmarked_days


@frappe.whitelist()
def get_employee_shift(employee: str, for_date: str | date | None = None) -> str | None:
	if not employee:
		return None

	if employee and not frappe.has_permission("Employee", "read", employee):
		return None

	if not for_date:
		for_date = nowdate()

	for_date = getdate(for_date)

	if not frappe.has_permission("Shift Assignment", "read"):
		return None

	shifts = frappe.get_all(
		"Shift Assignment",
		filters={
			"employee": employee,
			"docstatus": 1,
			"status": "Active",
			"start_date": ("<=", for_date),
		},
		or_filters=[["end_date", ">=", for_date], ["end_date", "is", "not set"]],
		fields=["shift_type", "start_date"],
		order_by="start_date desc",
		limit=1,
	)

	if shifts:
		return shifts[0].shift_type

	default_shift = frappe.db.get_value("Employee", employee, "default_shift")
	if default_shift:
		return default_shift

	return None
