# Copyright (c) 2024, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import add_days, get_weekday, getdate, random_string


class ShiftSchedule(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.automation.doctype.assignment_rule_day.assignment_rule_day import AssignmentRuleDay
		from frappe.types import DF

		amended_from: DF.Link | None
		frequency: DF.Literal["Every Week", "Every 2 Weeks", "Every 3 Weeks", "Every 4 Weeks"]
		repeat_on_days: DF.Table[AssignmentRuleDay]
		shift_type: DF.Link
	# end: auto-generated types

	def before_validate(self):
		to_be_deleted = []
		seen_days = set()

		for d in self.repeat_on_days:
			if d.day in seen_days:
				to_be_deleted.append(d)
			else:
				seen_days.add(d.day)

		for d in to_be_deleted:
			self.remove(d)

	def get_shift_assignment_dates(
		self, start_date: str, end_date: str | None = None, cycle_start: str | None = None
	):
		"""Yield the date ranges created for this schedule, including its rotation gaps.

		`cycle_start` is the first date of the rotation, so that shifts created later
		stay in the same rotation; it defaults to `start_date`.
		"""
		weeks_in_cycle = {
			"Every Week": 1,
			"Every 2 Weeks": 2,
			"Every 3 Weeks": 3,
			"Every 4 Weeks": 4,
		}[self.frequency]

		date = getdate(start_date)
		end_date = getdate(end_date) if end_date else add_days(date, 90)
		cycle_start = getdate(cycle_start) if cycle_start else date
		individual_assignment_start = None
		repeat_on_days = [day.day for day in self.repeat_on_days]

		while date <= end_date:
			is_on_week = ((date - cycle_start).days // 7) % weeks_in_cycle == 0
			if is_on_week and get_weekday(date) in repeat_on_days:
				if not individual_assignment_start:
					individual_assignment_start = date
			elif individual_assignment_start:
				yield individual_assignment_start, add_days(date, -1)
				individual_assignment_start = None

			date = add_days(date, 1)

		if individual_assignment_start:
			yield individual_assignment_start, end_date


def get_or_insert_shift_schedule(shift_type: str, frequency: str, repeat_on_days: list[str]) -> str:
	shift_schedules = frappe.get_all(
		"Shift Schedule",
		pluck="name",
		filters={"shift_type": shift_type, "frequency": frequency, "docstatus": 1},
	)

	for shift_schedule in shift_schedules:
		shift_schedule = frappe.get_doc("Shift Schedule", shift_schedule)
		shift_schedule_days = [d.day for d in shift_schedule.repeat_on_days]
		if sorted(repeat_on_days) == sorted(shift_schedule_days):
			return shift_schedule.name

	frappe.has_permission("Shift Schedule", "create", throw=True)
	doc = frappe.get_doc(
		{
			"doctype": "Shift Schedule",
			"name": random_string(10),
			"shift_type": shift_type,
			"frequency": frequency,
			"repeat_on_days": [{"day": day} for day in repeat_on_days],
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	doc.submit()
	return doc.name
