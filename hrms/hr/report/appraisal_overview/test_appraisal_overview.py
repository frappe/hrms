from unittest.mock import patch

import frappe

from erpnext.setup.doctype.designation.test_designation import create_designation
from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.appraisal_cycle.test_appraisal_cycle import create_appraisal_cycle
from hrms.hr.doctype.appraisal_template.test_appraisal_template import create_appraisal_template
from hrms.hr.doctype.employee_performance_feedback.test_employee_performance_feedback import (
	create_performance_feedback,
)
from hrms.hr.report.appraisal_overview.appraisal_overview import execute, get_data
<<<<<<< HEAD
from hrms.tests.test_utils import create_company
=======
from hrms.tests.test_utils import create_designation, create_shared_company
>>>>>>> 19b16f3 (test: create test companies once per class instead of per test)
from hrms.tests.utils import HRMSTestSuite, make_company_restricted_user


class TestAppraisalOverview(HRMSTestSuite):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = create_shared_company("_Test Appraisal")

	def setUp(self):
		engineer = create_designation(designation_name="Engineer")
		engineer.appraisal_template = create_appraisal_template().name
		engineer.save()

		consultant = create_designation(designation_name="Consultant")
		consultant.appraisal_template = create_appraisal_template("Consultant").name
		consultant.save()

		self.employee1 = make_employee(
			"employee1@example.com", company=self.company, designation="Engineer", create_user_permission=1
		)
		self.employee2 = make_employee(
			"employee3@example.com", company=self.company, designation="Consultant"
		)
		self.reviewer = make_employee("reviewer@example.com", company=self.company, designation="Engineer")

	def test_appraisal_overview(self):
		cycle = create_appraisal_cycle(kra_evaluation_method="Manual Rating")
		cycle.create_appraisals()

		appraisal = frappe.get_doc("Appraisal", {"employee": self.employee1})
		appraisal = frappe.get_doc("Appraisal", appraisal.name)

		self.create_appraisal_data(appraisal)
		report = execute()
		data = report[1]

		expected_data = {
			"employee": self.employee1,
			"employee_name": appraisal.employee_name,
			"designation": appraisal.designation,
			"department": appraisal.department,
			"appraisal_cycle": cycle.name,
			"appraisal": appraisal.name,
			"avg_feedback_score": 3.85,
			"goal_score": 3.6,
			"self_score": 3.85,
			"final_score": 3.77,
			"feedback_count": 1,
		}

		self.assertEqual(len(data), 3)
		self.assertEqual(data[0], expected_data)

	def test_appraisal_filters(self):
		cycle = create_appraisal_cycle(kra_evaluation_method="Manual Rating")
		cycle.create_appraisals()

		report = execute({"designation": "Consultant"})
		data = report[1]

		self.assertEqual(len(data), 1)
		self.assertEqual(data[0].employee, self.employee2)

	def test_feedback_counts(self):
		cycle = create_appraisal_cycle(kra_evaluation_method="Manual Rating")
		cycle.create_appraisals()
		appraisals = dict(
			frappe.get_all(
				"Appraisal",
				filters={"appraisal_cycle": cycle.name},
				fields=["employee", "name"],
				as_list=True,
			)
		)

		for _ in range(2):
			create_performance_feedback(self.employee1, self.reviewer, appraisals[self.employee1]).submit()
		create_performance_feedback(self.employee1, self.reviewer, appraisals[self.employee1])
		cancelled = create_performance_feedback(self.employee1, self.reviewer, appraisals[self.employee1])
		cancelled.submit()
		cancelled.cancel()
		create_performance_feedback(self.employee2, self.reviewer, appraisals[self.employee2]).submit()

		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
			data = get_data({"appraisal_cycle": cycle.name})
		self.assertEqual(len(report_queries(sql)), 2, sql.call_args_list)

		self.assertEqual(
			{row.employee: row.feedback_count for row in data},
			{self.employee1: 2, self.employee2: 1, self.reviewer: 0},
		)

		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
			data = get_data({"appraisal_cycle": cycle.name, "employee": self.employee2})
		self.assertEqual(len(report_queries(sql)), 2, sql.call_args_list)
		self.assertEqual(len(data), 1)
		self.assertEqual(data[0].feedback_count, 1)

	def test_empty_appraisal_overview(self):
		frappe.get_meta("Appraisal")
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
			data = get_data({"appraisal_cycle": "_Test Missing Appraisal Cycle"})
		self.assertEqual(len(report_queries(sql)), 1, sql.call_args_list)
		self.assertEqual(data, [])

	def test_report_shows_only_permitted_appraisals(self):
		cycle = create_appraisal_cycle(kra_evaluation_method="Manual Rating")
		cycle.create_appraisals()
		frappe.get_doc("User", "employee1@example.com").add_roles("Employee")

		with self.set_user("employee1@example.com"):
			_columns, data, _message, chart = execute()
		self.assertEqual([row.employee for row in data], [self.employee1])
		self.assertEqual(len(chart["data"]["labels"]), 1)

		hr_user = make_company_restricted_user(
			"appraisal_overview_hr@example.com", "_Test Company", "HR User"
		)
		with self.set_user(hr_user):
			_columns, data, _message, chart = execute()
		self.assertEqual(data, [])
		self.assertEqual(chart["data"]["labels"], [])

	def create_appraisal_data(self, appraisal):
		# GOAL SCORE
		appraisal.goals[0].score = 5  # 30% weightage
		appraisal.goals[1].score = 3  # 70% weightage

		# SELF APPRAISAL SCORE
		ratings = appraisal.self_ratings
		ratings[0].rating = 0.8  # 70% weightage
		ratings[1].rating = 0.7  # 30% weightage

		appraisal.save()

		# FEEDBACK SCORE
		feedback = create_performance_feedback(
			self.employee1,
			self.reviewer,
			appraisal.name,
		)
		ratings = feedback.feedback_ratings
		ratings[0].rating = 0.8  # 70% weightage
		ratings[1].rating = 0.7  # 30% weightage
		feedback.submit()


def report_queries(sql):
	return [call for call in sql.call_args_list if "`tabRole`" not in str(call.args[0])]
