# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Avg
from frappe.utils import flt, get_link_to_form, now

from hrms.hr.doctype.appraisal_cycle.appraisal_cycle import validate_active_appraisal_cycle
from hrms.hr.utils import validate_active_employee
from hrms.mixins.appraisal import AppraisalMixin
from hrms.payroll.utils import sanitize_expression


class Appraisal(Document, AppraisalMixin):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from hrms.hr.doctype.appraisal_goal.appraisal_goal import AppraisalGoal
		from hrms.hr.doctype.appraisal_kra.appraisal_kra import AppraisalKRA
		from hrms.hr.doctype.employee_feedback_rating.employee_feedback_rating import EmployeeFeedbackRating

		amended_from: DF.Link | None
		appraisal_cycle: DF.Link
		appraisal_kra: DF.Table[AppraisalKRA]
		appraisal_template: DF.Link | None
		avg_feedback_score: DF.Float
		company: DF.Link
		department: DF.Link | None
		designation: DF.Link | None
		employee: DF.Link
		employee_image: DF.AttachImage | None
		employee_name: DF.Data | None
		end_date: DF.Date | None
		final_score: DF.Float
		goal_score_percentage: DF.Float
		goals: DF.Table[AppraisalGoal]
		naming_series: DF.Literal["HR-APR-.YYYY.-"]
		rate_goals_manually: DF.Check
		reflections: DF.TextEditor | None
		remarks: DF.Text | None
		self_ratings: DF.Table[EmployeeFeedbackRating]
		self_score: DF.Float
		start_date: DF.Date | None
		total_score: DF.Float
	# end: auto-generated types

	def validate(self):
		self.set_kra_evaluation_method()

		validate_active_employee(self.employee)
		validate_active_appraisal_cycle(self.appraisal_cycle)
		self.set_dates_from_cycle()
		self.validate_duplicate()
		self.validate_scoring_inputs_unchanged_by_appraisee()
		self.validate_total_weightage("appraisal_kra", "KRAs")
		self.validate_total_weightage("self_ratings", "Self Ratings")

		self.set_goal_score()
		self.calculate_self_appraisal_score()
		self.calculate_avg_feedback_score()
		self.calculate_final_score()

	def validate_scoring_inputs_unchanged_by_appraisee(self):
		if (
			self.is_hr_user()
			or frappe.db.get_value("Employee", self.employee, "user_id") != frappe.session.user
		):
			return

		baseline = self.get_doc_before_save() or self.get_scoring_baseline_from_template()
		if baseline.appraisal_template != self.appraisal_template or get_scoring_inputs(
			baseline
		) != get_scoring_inputs(self):
			frappe.throw(
				_(
					"You cannot change the Appraisal Template, KRA weightage or goal scores of your own appraisal"
				),
				frappe.PermissionError,
				title=_("Not Allowed"),
			)

	def get_scoring_baseline_from_template(self):
		baseline = frappe.new_doc("Appraisal")
		baseline.update(
			{
				"employee": self.employee,
				"appraisal_cycle": self.appraisal_cycle,
				"rate_goals_manually": self.rate_goals_manually,
			}
		)
		baseline.set_appraisal_template()
		if not baseline.appraisal_template:
			baseline.appraisal_template = self.appraisal_template
			baseline.set_kras_and_rating_criteria()

		return baseline

	def set_dates_from_cycle(self):
		self.start_date, self.end_date = frappe.db.get_value(
			"Appraisal Cycle", self.appraisal_cycle, ["start_date", "end_date"]
		) or (None, None)

	def validate_duplicate(self):
		Appraisal = frappe.qb.DocType("Appraisal")
		duplicate = (
			frappe.qb.from_(Appraisal)
			.select(Appraisal.name)
			.where(
				(Appraisal.employee == self.employee)
				& (Appraisal.docstatus != 2)
				& (Appraisal.name != self.name)
				& (
					(Appraisal.appraisal_cycle == self.appraisal_cycle)
					| (
						(Appraisal.start_date.between(self.start_date, self.end_date))
						| (Appraisal.end_date.between(self.start_date, self.end_date))
						| (
							(self.start_date >= Appraisal.start_date)
							& (self.start_date <= Appraisal.end_date)
						)
						| ((self.end_date >= Appraisal.start_date) & (self.end_date <= Appraisal.end_date))
					)
				)
			)
		).run()
		duplicate = duplicate[0][0] if duplicate else 0

		if duplicate:
			frappe.throw(
				_(
					"Appraisal {0} already exists for Employee {1} for this Appraisal Cycle or overlapping period"
				).format(get_link_to_form("Appraisal", duplicate), frappe.bold(self.employee_name)),
				exc=frappe.DuplicateEntryError,
				title=_("Duplicate Entry"),
			)

	def set_kra_evaluation_method(self):
		if (
			self.is_new()
			and self.appraisal_cycle
			and (
				frappe.db.get_value("Appraisal Cycle", self.appraisal_cycle, "kra_evaluation_method")
				== "Manual Rating"
			)
		):
			self.rate_goals_manually = 1

	@frappe.whitelist()
	def set_appraisal_template(self):
		"""Sets appraisal template from Appraisee table in Cycle"""
		if not self.appraisal_cycle:
			return

		appraisal_template = frappe.db.get_value(
			"Appraisee",
			{
				"employee": self.employee,
				"parent": self.appraisal_cycle,
			},
			"appraisal_template",
		)

		if appraisal_template:
			self.appraisal_template = appraisal_template
			self.set_kras_and_rating_criteria()

	@frappe.whitelist()
	def set_kras_and_rating_criteria(self):
		if not self.appraisal_template:
			return

		self.set("appraisal_kra", [])
		self.set("self_ratings", [])
		self.set("goals", [])

		template = frappe.get_doc("Appraisal Template", self.appraisal_template)

		for entry in template.goals:
			table_name = "goals" if self.rate_goals_manually else "appraisal_kra"

			self.append(
				table_name,
				{
					"kra": entry.key_result_area,
					"per_weightage": entry.per_weightage,
				},
			)

		for entry in template.rating_criteria:
			self.append(
				"self_ratings",
				{
					"criteria": entry.criteria,
					"per_weightage": entry.per_weightage,
				},
			)

		return self

	def calculate_total_score(self):
		total_weightage, total, goal_score_percentage = 0, 0, 0
		meta = frappe.get_meta("Appraisal Goal")
		number_of_stars = meta.get_options("score") or 5
		if self.rate_goals_manually:
			table = _("Goals")
			for entry in self.goals:
				if flt(entry.score) > flt(number_of_stars):
					frappe.throw(
						_("Row {0}: Goal Score cannot be greater than {1}").format(entry.idx, number_of_stars)
					)

				entry.score_earned = flt(entry.score) * flt(entry.per_weightage) / 100
				total += flt(entry.score_earned)
				total_weightage += flt(entry.per_weightage)

		else:
			table = _("KRAs")
			for entry in self.appraisal_kra:
				goal_score_percentage += flt(entry.goal_score)
				total_weightage += flt(entry.per_weightage)

			self.goal_score_percentage = flt(goal_score_percentage, self.precision("goal_score_percentage"))
			# convert goal score percentage to total score out of 5
			total = flt(goal_score_percentage) / 20

		if total_weightage and flt(total_weightage, 2) != 100.0:
			frappe.throw(
				_("Total weightage for all {0} must add up to 100. Currently, it is {1}%").format(
					table, total_weightage
				),
				title=_("Incorrect Weightage Allocation"),
			)

		self.total_score = flt(total, self.precision("total_score"))

	def calculate_self_appraisal_score(self):
		total = 0
		meta = frappe.get_meta("Employee Feedback Rating")
		number_of_stars = meta.get_options("rating") or 5
		for entry in self.self_ratings:
			entry.rating = self.get_bounded_rating(entry.rating)
			score = entry.rating * flt(number_of_stars) * flt(entry.per_weightage) / 100
			total += flt(score)

		self.self_score = flt(total, self.precision("self_score"))

	def calculate_avg_feedback_score(self, update=False):
		avg_feedback_score = frappe.qb.avg(
			"Employee Performance Feedback",
			"total_score",
			{"employee": self.employee, "appraisal": self.name, "docstatus": 1},
		)

		self.avg_feedback_score = flt(avg_feedback_score, self.precision("avg_feedback_score"))

		if update:
			self.calculate_final_score()
			self.db_update()

	def calculate_final_score(self):
		final_score = 0
		appraisal_cycle_doc = frappe.get_cached_doc("Appraisal Cycle", self.appraisal_cycle)

		formula = appraisal_cycle_doc.final_score_formula
		based_on_formula = appraisal_cycle_doc.calculate_final_score_based_on_formula

		if based_on_formula and formula:
			employee_doc = frappe.get_cached_doc("Employee", self.employee)
			data = {
				"goal_score": flt(self.total_score),
				"average_feedback_score": flt(self.avg_feedback_score),
				"self_appraisal_score": flt(self.self_score),
			}
			data.update(appraisal_cycle_doc.as_dict())
			data.update(employee_doc.as_dict())
			data.update(self.as_dict())

			sanitized_formula = sanitize_expression(formula)
			final_score = frappe.safe_eval(sanitized_formula, data)
		else:
			final_score = (flt(self.total_score) + flt(self.avg_feedback_score) + flt(self.self_score)) / 3

		self.final_score = flt(final_score, self.precision("final_score"))

	@frappe.whitelist(methods=["POST"])
	def add_feedback(self, feedback: str, feedback_ratings: list) -> Document:
		feedback = frappe.get_doc(
			{
				"doctype": "Employee Performance Feedback",
				"appraisal": self.name,
				"employee": self.employee,
				"added_on": now(),
				"feedback": feedback,
				"reviewer": frappe.db.get_value("Employee", {"user_id": frappe.session.user}),
			}
		)

		for entry in feedback_ratings:
			feedback.append(
				"feedback_ratings",
				{
					"criteria": entry.get("criteria"),
					"rating": entry.get("rating"),
					"per_weightage": entry.get("per_weightage"),
				},
			)

		feedback.submit()

		return feedback

	def set_goal_score(self, update=False):
		for kra in self.appraisal_kra:
			# update progress for all goals as KRA linked could be removed or changed
			Goal = frappe.qb.DocType("Goal")
			avg_goal_completion = (
				frappe.qb.from_(Goal)
				.select(Avg(Goal.progress).as_("avg_goal_completion"))
				.where(
					(Goal.kra == kra.kra)
					& (Goal.employee == self.employee)
					# archived goals should not contribute to progress
					& (Goal.status != "Archived")
					& ((Goal.parent_goal == "") | (Goal.parent_goal.isnull()))
					& (Goal.appraisal_cycle == self.appraisal_cycle)
				)
			).run()[0][0]

			kra.goal_completion = flt(avg_goal_completion, kra.precision("goal_completion"))
			kra.goal_score = flt(kra.goal_completion * kra.per_weightage / 100, kra.precision("goal_score"))

			if update:
				kra.db_update()

		self.calculate_total_score()

		if update:
			self.calculate_final_score()
			self.db_update()

		return self


def get_scoring_inputs(appraisal: Appraisal) -> tuple:
	return (
		[(row.kra, flt(row.per_weightage, 2)) for row in appraisal.appraisal_kra],
		[(row.kra, flt(row.per_weightage, 2), flt(row.score, 2)) for row in appraisal.goals],
	)


@frappe.whitelist()
def get_feedback_history(employee: str, appraisal: str) -> dict:
	frappe.has_permission("Appraisal", "read", appraisal, throw=True)
	data = frappe._dict()
	data.feedback_history = frappe.get_list(
		"Employee Performance Feedback",
		filters={"employee": employee, "appraisal": appraisal, "docstatus": 1},
		fields=[
			"feedback",
			"reviewer",
			"user",
			"owner",
			"reviewer_name",
			"reviewer_designation",
			"added_on",
			"employee",
			"total_score",
			"name",
		],
		order_by="added_on desc",
	)

	# get percentage of reviews per rating
	scores = frappe.get_all(
		"Employee Performance Feedback",
		filters={"appraisal": appraisal, "employee": employee, "docstatus": 1},
		pluck="total_score",
	)
	counts_per_rating = [0] * 5
	for score in scores:
		counts_per_rating[min(max(int(flt(score)), 1), 5) - 1] += 1

	data.reviews_per_rating = [
		flt((count / len(scores)) * 100, 0) if scores else 0 for count in counts_per_rating
	]
	data.avg_feedback_score = frappe.db.get_value("Appraisal", appraisal, "avg_feedback_score")

	return data


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_kras_for_employee(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict
) -> tuple[tuple[str]]:
	appraisal = frappe.db.get_value(
		"Appraisal",
		{
			"appraisal_cycle": filters.get("appraisal_cycle"),
			"employee": filters.get("employee"),
		},
		"name",
	)
	if not appraisal:
		return []

	frappe.has_permission("Appraisal", "read", doc=appraisal, throw=True)

	return frappe.get_all(
		"Appraisal KRA",
		filters={"parent": appraisal, "kra": ("like", f"{txt}%")},
		fields=["kra"],
		as_list=1,
	)
