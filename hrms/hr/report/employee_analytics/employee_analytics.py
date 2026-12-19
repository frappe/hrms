# Copyright (c) 2013, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt
from copy import deepcopy

import frappe
from frappe import _
from frappe.query_builder.functions import Count


def execute(filters=None):
	if not filters:
		filters = {}

	if not filters.get("company"):
		frappe.throw(_("{0} is mandatory").format(_("Company")))

	columns = get_columns()
	employees = get_employees(filters)
	parameters = get_parameters(filters)

	chart = get_chart_data(parameters, filters)
	return columns, employees, None, chart


def get_columns():
	return [
		_("Employee") + ":Link/Employee:120",
		_("Name") + ":Data:200",
		_("Date of Birth") + ":Date:100",
		_("Branch") + ":Link/Branch:120",
		_("Department") + ":Link/Department:120",
		_("Designation") + ":Link/Designation:120",
		_("Gender") + "::100",
		_("Company") + ":Link/Company:120",
	]


def get_employees(filters):
	filters_for_employees = frappe._dict(deepcopy(filters) or {})
	filters_for_employees["status"] = "Active"
	filters_for_employees[filters.get("parameter").lower().replace(" ", "_")] = ["is", "set"]
	filters_for_employees.pop("parameter")
	return frappe.get_list(
		"Employee",
		filters=filters_for_employees,
		fields=[
			"name",
			"employee_name",
			"date_of_birth",
			"branch",
			"department",
			"designation",
			"gender",
			"company",
		],
		as_list=True,
	)


def get_parameters(filters):
	if filters.get("parameter") == "Grade":
		parameter = "Employee Grade"
	else:
		parameter = filters.get("parameter")
	return frappe.get_all(parameter, pluck="name")


def get_chart_data(parameters, filters):
	if not parameters:
		parameters = []
	datasets = []
	parameter_field_name = filters.get("parameter").lower().replace(" ", "_")
	label = []
	employee = frappe.qb.DocType("Employee")
	permitted_employees = frappe.qb.get_query(
		"Employee",
		fields=["name"],
		filters={"status": "Active", "company": filters.get("company")},
		ignore_permissions=False,
	)
	for parameter in parameters:
		if parameter:
			total_employee = (
				frappe.qb.from_(employee)
				.select(Count(employee.name).as_("count"))
				.where(employee.company == filters.get("company"))
				.where(employee.status == "Active")
				.where(employee[parameter_field_name] == parameter)
				.where(employee.name.isin(permitted_employees))
			).run()
			if total_employee[0][0]:
				label.append(parameter)
			datasets.append(total_employee[0][0])

	values = [value for value in datasets if value != 0]

	total_employee = (
		frappe.qb.from_(employee).select(Count(employee.name)).where(employee.name.isin(permitted_employees))
	).run()[0][0]
	others = total_employee - sum(values)

	label.append("Not Set")
	values.append(others)
	chart = {"data": {"labels": label, "datasets": [{"name": "Employees", "values": values}]}}
	chart["type"] = "donut"
	return chart
