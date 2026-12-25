# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, comma_or, date_diff, format_date, get_link_to_form, getdate

import hrms
from hrms.hr.utils import validate_active_employee, validate_date_range_length, validate_dates
from hrms.utils.holiday_list import get_holiday_dates_between_range


class OverlappingAttendanceRequestError(frappe.ValidationError):
	pass


class AttendanceRequest(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amended_from: DF.Link | None
		company: DF.Link
		department: DF.Link | None
		employee: DF.Link
		employee_name: DF.Data | None
		explanation: DF.SmallText | None
		from_date: DF.Date
		half_day: DF.Check
		half_day_date: DF.Date | None
		include_holidays: DF.Check
		reason: DF.Literal["Work From Home", "On Duty"]
		shift: DF.Link | None
		to_date: DF.Date
	# end: auto-generated types

	def validate(self):
		validate_active_employee(self.employee)
		validate_dates(self, self.from_date, self.to_date, False)
		validate_date_range_length(self.from_date, self.to_date)
		self.validate_shifts()
		self.validate_half_day()
		self.validate_request_overlap()
		self.validate_no_attendance_to_create()

	def validate_half_day(self):
		if self.half_day:
			if not self.half_day_date:
				frappe.throw(
					_("{0} is required for a half day request").format(
						frappe.bold(_(self.meta.get_label("half_day_date")))
					),
					frappe.MandatoryError,
				)
			if not getdate(self.from_date) <= getdate(self.half_day_date) <= getdate(self.to_date):
				frappe.throw(_("Half day date should be in between from date and to date"))

	def validate_no_attendance_to_create(self):
		attendance_warnings = self.get_attendance_warnings()
		attendance_request_days = date_diff(self.to_date, self.from_date) + 1
		if len(attendance_warnings) == attendance_request_days and not any(
			warning["action"] == "Overwrite" for warning in attendance_warnings
		):
			message_table = [[_("Date"), _("Reason"), _("Action")]]
			for warning in attendance_warnings:
				message_table.append(
					[
						format_date(warning["date"]),
						_(warning["reason"]),
						_(warning["action"]),
					]
				)
			frappe.msgprint(
				title=_("No attendance records to create due to following reasons"),
				msg=message_table,
				as_table=True,
				raise_exception=True,
			)

	def validate_shifts(self):
		# Shift should be one of the employee's shifts in this period, or any shift if the employee has none
		shifts_by_date, allowed_shifts = self.get_shifts_by_date()
		shifts = self.get_active_shifts(shifts_by_date)

		if not self.shift:
			if len(shifts) == 1:
				self.shift = shifts[0]
			elif len(shifts) > 1:
				frappe.throw(
					_(
						"There are multiple shifts assigned to the employee for the same period. Please mention the shift"
					)
				)
		elif self.shift not in allowed_shifts:
			msg = self.get_unassigned_shift_message(allowed_shifts)
			if allowed_shifts:
				frappe.throw(msg, title=_("Invalid Shift"))
			elif self.docstatus == 0:
				# nothing to validate against, so the selected shift is allowed with a warning
				frappe.msgprint(msg, title=_("Shift Not Assigned"), indicator="orange")

	def get_unassigned_shift_message(self, shifts: set[str]) -> str:
		msg = _("Shift {0} is not assigned to Employee {1} for this period.").format(
			frappe.bold(self.shift), frappe.bold(self.employee)
		)
		if shifts:
			return (
				msg
				+ " "
				+ _("Please select {0}.").format(
					comma_or([frappe.bold(shift) for shift in sorted(shifts)], add_quotes=False)
				)
			)
		return msg + " " + _("On submission, attendance will be marked under this shift.")

	def get_active_shifts(self, shifts_by_date: dict) -> list[str]:
		"""Shifts that apply on every requested date that has a shift"""
		dates_with_shift = [shifts for shifts in shifts_by_date.values() if shifts]
		return sorted(set.intersection(*dates_with_shift)) if dates_with_shift else []

	def get_shifts_by_date(self) -> tuple[dict, set]:
		"""Returns the shift to fill in for each requested date, and all shifts the employee has in this period"""
		# status is not filtered: assignments set Inactive by the old expiry job still apply to backdated requests
		assignments = frappe.get_all(
			"Shift Assignment",
			filters={
				"docstatus": 1,
				"employee": self.employee,
				"start_date": ("<=", self.to_date),
			},
			or_filters=[["end_date", ">=", self.from_date], ["end_date", "is", "not set"]],
			fields=["shift_type", "start_date", "end_date", "status"],
		)
		# auto attendance falls back to the default shift on dates without a shift assignment
		default_shift = frappe.db.get_value("Employee", self.employee, "default_shift")
		today = getdate()

		shifts_by_date = {}
		allowed_shifts = {default_shift} if default_shift else set()
		for day in range(date_diff(self.to_date, self.from_date) + 1):
			date = getdate(add_days(self.from_date, day))
			# attendance is not marked on these dates, so their shift does not matter
			if (not self.include_holidays and self.is_holiday(date)) or self.has_leave_record(date):
				continue

			assigned = [
				assignment
				for assignment in assignments
				if getdate(assignment.start_date) <= date
				and (not assignment.end_date or date <= getdate(assignment.end_date))
			]
			# an assignment set to Inactive before its end date has been stopped, auto attendance ignores it too
			shifts = {
				assignment.shift_type
				for assignment in assigned
				if assignment.status == "Active"
				or (assignment.end_date and getdate(assignment.end_date) < today)
			}
			shifts_by_date[date] = shifts or ({default_shift} if default_shift else set())
			# the date it was stopped is not recorded, so a stopped shift may still have applied on this date
			allowed_shifts.update(assignment.shift_type for assignment in assigned)

		return shifts_by_date, allowed_shifts

	def validate_request_overlap(self):
		if not self.name:
			self.name = "New Attendance Request"

		Request = frappe.qb.DocType("Attendance Request")
		query = (
			frappe.qb.from_(Request)
			.select(Request.name)
			.where(
				(Request.employee == self.employee)
				& (Request.docstatus < 2)
				& (Request.name != self.name)
				& (self.to_date >= Request.from_date)
				& (self.from_date <= Request.to_date)
			)
		)

		if self.shift:
			query = query.where(Request.shift == self.shift)

		overlapping_request = query.run(as_dict=True)

		if overlapping_request:
			self.throw_overlap_error(overlapping_request[0].name)

	def throw_overlap_error(self, overlapping_request: str):
		msg = _("Employee {0} already has an Attendance Request {1} that overlaps with this period").format(
			frappe.bold(self.employee),
			get_link_to_form("Attendance Request", overlapping_request),
		)

		frappe.throw(msg, title=_("Overlapping Attendance Request"), exc=OverlappingAttendanceRequestError)

	def onload(self):
		if self.docstatus != 0 or not self.shift:
			return

		# assignments can change after the request is saved, so check the shift again on every load
		allowed_shifts = self.get_shifts_by_date()[1]
		if self.shift in allowed_shifts:
			return

		self.set_onload(
			"shift_warning",
			{
				"message": self.get_unassigned_shift_message(allowed_shifts),
				"indicator": "red" if allowed_shifts else "orange",
			},
		)

	def on_submit(self):
		self.create_attendance_records()

	def on_cancel(self):
		submitted_on = self.get_doc_before_save().modified
		attendance_list = frappe.get_all(
			"Attendance",
			{"employee": self.employee, "attendance_request": self.name, "docstatus": 1},
			["name", "creation"],
		)
		for attendance in attendance_list:
			if attendance.creation >= submitted_on:
				frappe.get_doc("Attendance", attendance.name).cancel()
			else:
				frappe.db.set_value(
					"Attendance", attendance.name, "attendance_request", None, update_modified=False
				)

	def create_attendance_records(self):
		request_days = date_diff(self.to_date, self.from_date) + 1
		for day in range(request_days):
			attendance_date = add_days(self.from_date, day)
			if self.should_mark_attendance(attendance_date):
				self.create_or_update_attendance(attendance_date)

	def create_or_update_attendance(self, date: str):
		doc = self.get_attendance_doc(date)
		status = self.get_attendance_status(date)

		if doc:
			if doc.docstatus.is_draft():
				# submit it like a new attendance, the approver may not have permission on Attendance
				doc.flags.ignore_permissions = True
				doc.submit()

			# update existing attendance, change the status
			old_status = doc.status
			# attendance without a shift takes the request's shift, so a request for another shift does not match it again
			shift = {"shift": self.shift} if self.shift and not doc.shift else {}

			if old_status != status:
				doc.db_set({"status": status, "attendance_request": self.name, **shift})
				if status == "Half Day":
					doc.db_set("half_day_status", "Absent")
					text = _(
						"Changed the status from {0} to {1} and Status for Other Half to {2} via Attendance Request"
					).format(frappe.bold(old_status), frappe.bold(status), frappe.bold("Absent"))
				else:
					text = _("Changed the status from {0} to {1} via Attendance Request").format(
						frappe.bold(old_status), frappe.bold(status)
					)
				doc.add_comment(comment_type="Info", text=text)

				frappe.msgprint(
					_("Updated status from {0} to {1} for date {2} in the attendance record {3}").format(
						frappe.bold(old_status),
						frappe.bold(status),
						frappe.bold(format_date(date)),
						get_link_to_form("Attendance", doc.name),
					),
					title=_("Attendance Updated"),
				)
			elif status == "Half Day" and doc.half_day_status == "Absent" and self.half_day:
				old_half_day_status = doc.half_day_status
				doc.db_set({"half_day_status": "Present", "attendance_request": self.name, **shift})
				text = _(
					"Changed the Status for Other Half from {0} to {1} via Attendance Request as the status is Half Day"
				).format(frappe.bold(old_half_day_status), frappe.bold("Present"))
				doc.add_comment(comment_type="Info", text=text)

				frappe.msgprint(
					_(
						"Updated Status for Other Half from {0} to {1} for date {2} in the attendance record {3}"
					).format(
						frappe.bold(old_half_day_status),
						frappe.bold("Present"),
						frappe.bold(format_date(date)),
						get_link_to_form("Attendance", doc.name),
					),
					title=_("Attendance Updated"),
				)
		else:
			# submit a new attendance record
			doc = frappe.new_doc("Attendance")
			doc.employee = self.employee
			doc.attendance_date = date
			doc.shift = self.shift
			doc.company = self.company
			doc.attendance_request = self.name
			doc.status = status
			doc.half_day_status = "Absent" if status == "Half Day" else None
			doc.insert(ignore_permissions=True)
			doc.submit()

	def should_mark_attendance(self, attendance_date: str) -> bool:
		# Check if attendance_date is a holiday
		if not self.include_holidays and self.is_holiday(attendance_date):
			frappe.msgprint(
				_("Attendance not submitted for {0} as it is a Holiday.").format(
					frappe.bold(format_date(attendance_date))
				)
			)
			return False

		# Check if employee is on leave
		if self.has_leave_record(attendance_date):
			frappe.msgprint(
				_("Attendance not submitted for {0} as {1} is on leave.").format(
					frappe.bold(format_date(attendance_date)), frappe.bold(self.employee)
				)
			)
			return False

		return True

	def has_leave_record(self, attendance_date: str) -> str | None:
		leaves = frappe.get_all(
			"Leave Application",
			filters={
				"employee": self.employee,
				"docstatus": 1,
				"from_date": ("<=", attendance_date),
				"to_date": (">=", attendance_date),
				"status": "Approved",
			},
			fields=["name", "half_day", "half_day_date"],
		)

		if self.half_day and self.half_day_date and getdate(self.half_day_date) == getdate(attendance_date):
			half_day_leaves = [
				leave
				for leave in leaves
				if leave.half_day
				and leave.half_day_date
				and getdate(leave.half_day_date) == getdate(attendance_date)
			]
			# a single half day leave on this date leaves the other half for the request to mark
			if len(half_day_leaves) == 1:
				leaves.remove(half_day_leaves[0])

		return leaves[0].name if leaves else None

	def is_holiday(self, attendance_date: str) -> bool:
		return bool(get_holiday_dates_between_range(self.employee, attendance_date, attendance_date))

	def get_attendance_doc(self, attendance_date: str) -> str | None:
		# attendance without a shift counts as a duplicate for any shift, so it must be updated instead
		shift_filters = [["shift", "is", "not set"]]
		if self.shift:
			shift_filters.append(["shift", "=", self.shift])

		attendance = frappe.get_all(
			"Attendance",
			filters={
				"employee": self.employee,
				"attendance_date": attendance_date,
				"docstatus": ("!=", 2),
			},
			or_filters=shift_filters,
			pluck="name",
			limit=1,
		)
		return frappe.get_doc("Attendance", attendance[0]) if attendance else None

	def get_attendance_status(self, attendance_date: str) -> str:
		if self.half_day and date_diff(getdate(self.half_day_date), getdate(attendance_date)) == 0:
			return "Half Day"
		elif self.reason == "Work From Home":
			return "Work From Home"
		else:
			return "Present"

	def status_unchanged(self, attendance_date):
		new_status = self.get_attendance_status(attendance_date)
		attendance_doc = self.get_attendance_doc(attendance_date)
		# a draft still has to be submitted
		if attendance_doc and attendance_doc.docstatus.is_submitted() and attendance_doc.status == new_status:
			if new_status == "Half Day" and self.half_day and attendance_doc.half_day_status == "Absent":
				return False
			return True
		return False

	def on_update(self):
		self.publish_update()

	def after_delete(self):
		self.publish_update()

	def publish_update(self):
		employee_user = frappe.db.get_value("Employee", self.employee, "user_id", cache=True)
		hrms.refetch_resource("hrms:my_attendance_requests", employee_user)
		hrms.refetch_resource("hrms:team_attendance_requests")

	@frappe.whitelist()
	def get_attendance_warnings(self) -> list:
		validate_date_range_length(self.from_date, self.to_date)
		attendance_warnings = []
		request_days = date_diff(self.to_date, self.from_date) + 1

		for day in range(request_days):
			attendance_date = add_days(self.from_date, day)
			if not self.include_holidays and self.is_holiday(attendance_date):
				attendance_warnings.append({"date": attendance_date, "reason": "Holiday", "action": "Skip"})
			elif self.has_leave_record(attendance_date):
				attendance_warnings.append({"date": attendance_date, "reason": "On Leave", "action": "Skip"})
			elif self.status_unchanged(attendance_date):
				attendance_warnings.append(
					{"date": attendance_date, "reason": "Attendance status unchanged", "action": "Skip"}
				)
			else:
				attendance = self.get_attendance_doc(attendance_date)
				if attendance:
					attendance_warnings.append(
						{
							"date": attendance_date,
							"reason": "Attendance already marked",
							"record": attendance.name,
							"action": "Overwrite",
						}
					)

		return attendance_warnings
