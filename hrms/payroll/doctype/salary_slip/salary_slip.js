// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt

frappe.ui.form.on("Salary Slip", {
	setup: function (frm) {
		$.each(["earnings", "deductions"], function (i, table_fieldname) {
			frm.get_field(table_fieldname).grid.editable_fields = [
				{ fieldname: "salary_component", columns: 6 },
				{ fieldname: "amount", columns: 4 },
			];
		});

		frm.fields_dict["timesheets"].grid.get_field("time_sheet").get_query = function () {
			return {
				filters: {
					employee: frm.doc.employee,
				},
			};
		};

		frm.set_query("salary_component", "earnings", function () {
			return {
				filters: {
					type: "earning",
				},
			};
		});

		frm.set_query("salary_component", "deductions", function () {
			return {
				filters: {
					type: "deduction",
				},
			};
		});

		frm.set_query("employee", function () {
			return {
				query: "erpnext.controllers.queries.employee_query",
			};
		});

		frm.trigger("set_payment_days_description");
	},

	validate: function (frm) {
		frm.trigger("set_payment_days_description");
	},

	start_date: function (frm) {
		if (frm.doc.start_date) {
			frm.trigger("set_end_date");
		}
	},

	end_date: function (frm) {
		frm.events.get_emp_and_working_day_details(frm);
	},

	set_end_date: function (frm) {
		frappe.call({
			method: "hrms.payroll.doctype.payroll_entry.payroll_entry.get_end_date",
			args: {
				frequency: frm.doc.payroll_frequency,
				start_date: frm.doc.start_date,
			},
			callback: function (r) {
				if (r.message) {
					frm.set_value("end_date", r.message.end_date);
				}
			},
		});
	},

	company: function (frm) {
		var company = locals[":Company"][frm.doc.company];
		if (!frm.doc.letter_head && company.default_letter_head) {
			frm.set_value("letter_head", company.default_letter_head);
		}
	},

	currency: function (frm) {
		frm.trigger("update_currency_changes");
	},

	update_currency_changes: function (frm) {
		frm.trigger("set_exchange_rate");
		frm.trigger("set_dynamic_labels");
	},

	set_dynamic_labels: function (frm) {
		if (frm.doc.employee && frm.doc.currency) {
			frappe.run_serially([
				() => frm.events.change_form_labels(frm),
				() => frm.events.change_grid_labels(frm),
				() => frm.refresh_fields(),
			]);
		}
	},

	set_exchange_rate: function (frm) {
		const company_currency = erpnext.get_currency(frm.doc.company);

		if (frm.doc.docstatus === 0) {
			if (frm.doc.currency) {
				var from_currency = frm.doc.currency;
				if (from_currency != company_currency) {
					frm.events.hide_loan_section(frm);
					frappe.call({
						method: "erpnext.setup.utils.get_exchange_rate",
						args: {
							from_currency: from_currency,
							to_currency: company_currency,
						},
						callback: function (r) {
							if (r.message) {
								frm.set_value("exchange_rate", flt(r.message));
								frm.set_df_property("exchange_rate", "hidden", 0);
								frm.set_df_property(
									"exchange_rate",
									"description",
									"1 " + frm.doc.currency + " = [?] " + company_currency,
								);
							}
						},
					});
				} else {
					frm.set_value("exchange_rate", 1.0);
					frm.set_df_property("exchange_rate", "hidden", 1);
					frm.set_df_property("exchange_rate", "description", "");
				}
			}
		}
	},

	exchange_rate: function (frm) {
		set_totals(frm);
	},

	hide_loan_section: function (frm) {
		frm.set_df_property("loan_repayment_sb_1", "hidden", 1);
		frm.set_df_property("loan_details_sb_1", "hidden", 1);
	},

	change_form_labels: function (frm) {
		const company_currency = erpnext.get_currency(frm.doc.company);

		frm.set_currency_labels(
			[
				"base_hour_rate",
				"base_gross_pay",
				"base_total_deduction",
				"base_net_pay",
				"base_rounded_total",
				"base_total_in_words",
				"base_year_to_date",
				"base_month_to_date",
				"base_gross_year_to_date",
			],
			company_currency,
		);

		frm.set_currency_labels(
			[
				"hour_rate",
				"gross_pay",
				"total_deduction",
				"net_pay",
				"rounded_total",
				"total_in_words",
				"year_to_date",
				"month_to_date",
				"gross_year_to_date",
			],
			frm.doc.currency,
		);

		// toggle fields
		frm.toggle_display(
			[
				"exchange_rate",
				"base_hour_rate",
				"base_gross_pay",
				"base_total_deduction",
				"base_net_pay",
				"base_rounded_total",
				"base_total_in_words",
				"base_year_to_date",
				"base_month_to_date",
				"base_gross_year_to_date",
			],
			frm.doc.currency != company_currency,
		);
	},

	change_grid_labels: function (frm) {
		let fields = [
			"amount",
			"year_to_date",
			"default_amount",
			"additional_amount",
			"tax_on_flexible_benefit",
			"tax_on_additional_salary",
		];

		frm.set_currency_labels(fields, frm.doc.currency, "earnings");
		frm.set_currency_labels(fields, frm.doc.currency, "deductions");
	},

	refresh: function (frm) {
		frm.trigger("toggle_fields");

		var salary_detail_fields = [
			"formula",
			"abbr",
			"statistical_component",
			"variable_based_on_taxable_salary",
		];
		frm.fields_dict["earnings"].grid.set_column_disp(salary_detail_fields, false);
		frm.fields_dict["deductions"].grid.set_column_disp(salary_detail_fields, false);
		frm.trigger("set_dynamic_labels");

		frm.trigger("set_salary_revision_headline");
		frm.trigger("render_salary_revision");
	},

	render_salary_revision: function (frm) {
		// Written to the wrapper, not the field options: the HTML control runs its options
		// through the template renderer, which would run template tags in component names.
		// Also clears what the previous slip showed, as the form is reused across slips.
		const $wrapper = frm.get_field("salary_revision_html").$wrapper.empty();
		const salary_revision = frm.doc.__onload?.salary_revision;
		if (!salary_revision) return;

		$wrapper.html(
			`<div class="salary-revision">
				${get_salary_revision_html(salary_revision, frm.doc.currency)}
				${
					salary_revision.show_assignment_details
						? get_salary_structure_assignments_html(salary_revision, frm.doc.currency)
						: ""
				}
			</div>`,
		);
	},

	set_salary_revision_headline: function (frm) {
		frm.salary_revision_headline = null;
		const salary_revision = frm.doc.__onload?.salary_revision;
		if (!salary_revision) return;

		const effective_dates = salary_revision.effective_dates.map((date) =>
			frappe.datetime.str_to_user(date),
		);
		frm.salary_revision_headline = frm.dashboard.set_headline(
			`<div>${__("Salary revision effective {0}. See the {1} tab.", [
				frappe.utils.comma_and(effective_dates),
				`<a class="salary-revision-tab-link">${__("Earnings & Deductions")}</a>`,
			])}</div>`,
		);
		frm.salary_revision_headline.find(".salary-revision-tab-link").on("click", () => {
			frm.layout.tabs
				.find((tab) => tab.df.fieldname === "earnings_and_deductions_tab")
				?.set_active();
		});
		frm.trigger("on_tab_change");
	},

	on_tab_change: function (frm) {
		// the salary revision is shown in this tab, so the headline is not needed there
		frm.salary_revision_headline?.toggle(
			frm.get_active_tab()?.df.fieldname !== "earnings_and_deductions_tab",
		);
	},

	salary_slip_based_on_timesheet: function (frm) {
		frm.trigger("toggle_fields");
		frm.events.get_emp_and_working_day_details(frm);
	},

	payroll_frequency: function (frm) {
		frm.trigger("toggle_fields");
		frm.set_value("end_date", "");
	},

	employee: function (frm) {
		frm.events.get_emp_and_working_day_details(frm);
	},

	leave_without_pay: function (frm) {
		if (frm.doc.employee && frm.doc.start_date && frm.doc.end_date) {
			return frappe.call({
				method: "process_salary_based_on_working_days",
				doc: frm.doc,
				callback: function () {
					frm.refresh();
				},
			});
		}
	},

	toggle_fields: function (frm) {
		frm.toggle_display(
			["timesheets_section", "timesheets"],
			cint(frm.doc.salary_slip_based_on_timesheet) === 1,
		);
	},

	get_emp_and_working_day_details: function (frm) {
		if (frm.doc.employee) {
			return frappe.call({
				method: "get_emp_and_working_day_details",
				doc: frm.doc,
				callback: function (r) {
					frm.refresh();
					// triggering events explicitly because structure is set on the server-side
					// and currency is fetched from the structure
					frm.trigger("update_currency_changes");
				},
			});
		}
	},

	set_payment_days_description: function (frm) {
		if (frm.doc.docstatus !== 0) return;

		frappe.call("hrms.payroll.utils.get_payroll_settings_for_payment_days").then((r) => {
			const {
				payroll_based_on,
				consider_unmarked_attendance_as,
				include_holidays_in_total_working_days,
				consider_marked_attendance_on_holidays,
			} = r.message;

			const message = `
				<div class="small text-muted pb-3">
					${__("Note").bold()}: ${__("Payment Days calculations are based on these Payroll Settings")}:
					<br><br>${__("Payroll Based On")}: ${__(payroll_based_on).bold()}
					<br>${__("Consider Unmarked Attendance As")}: ${__(consider_unmarked_attendance_as).bold()}
					<br>${__("Consider Marked Attendance on Holidays")}:
					${
						cint(include_holidays_in_total_working_days) &&
						cint(consider_marked_attendance_on_holidays)
							? __("Enabled").bold()
							: __("Disabled").bold()
					}
					<br><br>
					${__("Click {0} to change the configuration and then resave salary slip", [
						frappe.utils.get_form_link(
							"Payroll Settings",
							"Payroll Settings",
							true,
							"<u>" + __("here") + "</u>",
						),
					])}
				</div>
			`;

			set_field_options("payment_days_calculation_help", message);
		});
	},
});

frappe.ui.form.on("Salary Slip Timesheet", {
	time_sheet: function (frm) {
		set_totals(frm);
	},
	timesheets_remove: function (frm) {
		set_totals(frm);
	},
});

var set_totals = function (frm) {
	if (frm.doc.docstatus === 0 && frm.doc.doctype === "Salary Slip") {
		if (frm.doc.earnings || frm.doc.deductions) {
			frappe.call({
				method: "set_totals",
				doc: frm.doc,
				callback: function () {
					frm.refresh_fields();
				},
			});
		}
	}
};

frappe.ui.form.on("Salary Detail", {
	amount: function (frm) {
		set_totals(frm);
	},

	earnings_remove: function (frm) {
		set_totals(frm);
	},

	deductions_remove: function (frm) {
		set_totals(frm);
	},

	salary_component: function (frm, cdt, cdn) {
		var child = locals[cdt][cdn];
		if (child.salary_component) {
			frappe.call({
				method: "frappe.client.get",
				args: {
					doctype: "Salary Component",
					name: child.salary_component,
				},
				callback: function (data) {
					if (data.message) {
						var result = data.message;
						frappe.model.set_value(cdt, cdn, {
							condition: result.condition,
							amount_based_on_formula: result.amount_based_on_formula,
							statistical_component: result.statistical_component,
							depends_on_payment_days: result.depends_on_payment_days,
							do_not_include_in_total: result.do_not_include_in_total,
							do_not_include_in_accounts: result.do_not_include_in_accounts,
							variable_based_on_taxable_salary:
								result.variable_based_on_taxable_salary,
							is_tax_applicable: result.is_tax_applicable,
							is_flexible_benefit: result.is_flexible_benefit,
							...(result.amount_based_on_formula == 1
								? { formula: result.formula }
								: { amount: result.amount }),
						});
						refresh_field("earnings");
						refresh_field("deductions");
						refresh_field("employer_contributions");
					}
				},
			});
		}
	},

	amount_based_on_formula: function (frm, cdt, cdn) {
		var child = locals[cdt][cdn];
		if (child.amount_based_on_formula === 1) {
			frappe.model.set_value(cdt, cdn, "amount", null);
		} else {
			frappe.model.set_value(cdt, cdn, "formula", null);
		}
	},
});

// Salary revision: shown when the salary structure assignment changes within the pay period.
// Every value is escaped because component and structure names are user input.
var escape_salary_revision_value = function (value) {
	return frappe.utils.escape_html(cstr(value));
};

var format_salary_revision_days = function (value) {
	return frappe.format(value || 0, { fieldtype: "Float" }, { inline: true });
};

var format_salary_revision_dates = function (from_date, to_date) {
	const from = moment(from_date);
	const to = moment(to_date);
	return from.isSame(to, "month")
		? __("{0} to {1}", [from.format("D"), to.format("D MMM")])
		: __("{0} to {1}", [from.format("D MMM"), to.format("D MMM")]);
};

var get_salary_revision_html = function (salary_revision, currency) {
	const escape = escape_salary_revision_value;
	const { periods, components } = salary_revision;
	const title = __("Salary revision effective {0}", [
		frappe.utils.comma_and(
			salary_revision.effective_dates.map((date) => frappe.datetime.str_to_user(date)),
		),
	]);

	// two parts read as previous and revised salary, more parts are named by their dates
	const get_period_heading = (period, index) => {
		const dates = format_salary_revision_dates(period.from_date, period.to_date);
		const days_paid = __("{0} days paid", [format_salary_revision_days(period.payment_days)]);
		if (periods.length === 2) {
			return {
				label: index === 0 ? __("Previous salary") : __("Revised salary"),
				detail: `${dates} · ${days_paid}`,
			};
		}
		return { label: dates, detail: days_paid };
	};

	// the amount columns share two thirds of the table, so they are not squeezed by the component names
	const amount_width = `${Math.floor(66 / (periods.length + 1))}%`;
	const period_headers = periods
		.map((period, index) => {
			const heading = get_period_heading(period, index);
			return `<th class="amount" style="width: ${amount_width}">
				<div>${escape(heading.label)}</div>
				<div class="period-detail">${escape(heading.detail)}</div>
			</th>`;
		})
		.join("");

	const groups = [
		["earnings", __("Earnings")],
		["deductions", __("Deductions")],
		["employer_contributions", __("Employer Contributions")],
	]
		.map(([component_type, label]) => ({
			label,
			rows: components.filter((row) => row.component_type === component_type),
		}))
		.filter((group) => group.rows.length);

	const component_rows = groups
		.map((group) => {
			const group_label =
				groups.length > 1
					? `<tr class="group-label">
						<td colspan="${periods.length + 2}">${escape(group.label)}</td>
					</tr>`
					: "";
			const rows = group.rows
				.map(
					(row) => `<tr>
						<td>
							<a href="${escape(frappe.utils.get_form_link("Salary Component", row.salary_component))}">${escape(
								row.salary_component,
							)}</a>
						</td>
						${row.amounts
							.map(
								(amount) =>
									`<td class="amount">${escape(
										format_currency(amount, currency),
									)}</td>`,
							)
							.join("")}
						<td class="amount">${escape(format_currency(row.amount, currency))}</td>
					</tr>`,
				)
				.join("");
			return group_label + rows;
		})
		.join("");

	return `
		<div class="salary-revision-label">${escape(title)}</div>
		<div class="salary-revision-table">
			<table>
				<thead>
					<tr>
						<th>${__("Component")}</th>
						${period_headers}
						<th class="amount" style="width: ${amount_width}">${__("Total")}</th>
					</tr>
				</thead>
				<tbody>${component_rows}</tbody>
			</table>
		</div>
		<div class="salary-revision-note">
			${__(
				"This table leaves out bonus, other one-time payments and income tax, because they are for the whole pay period.",
			)}
		</div>
	`;
};

var get_salary_structure_assignments_html = function (salary_revision, currency) {
	const escape = escape_salary_revision_value;
	const days = format_salary_revision_days;
	const { periods } = salary_revision;

	// days that reduce the payment days, shown only when a part of the period has them
	const deducted_day_columns = [
		["leave_without_pay", __("Leave Without Pay")],
		["absent_days", __("Absent Days")],
	].filter(([fieldname]) => periods.some((period) => period[fieldname]));
	const total = (fieldname) => periods.reduce((sum, period) => sum + flt(period[fieldname]), 0);

	const rows = periods
		.map(
			(period) => `<tr>
				<td>
					<a href="${escape(
						frappe.utils.get_form_link(
							"Salary Structure Assignment",
							period.salary_structure_assignment,
						),
					)}">${escape(period.salary_structure_assignment)}</a>
				</td>
				<td class="wrap">${escape(period.salary_structure)}</td>
				<td>${escape(frappe.datetime.str_to_user(period.from_date))}</td>
				<td>${escape(frappe.datetime.str_to_user(period.to_date))}</td>
				<td class="amount">${escape(format_currency(period.base, currency))}</td>
				<td class="amount">${escape(days(period.total_working_days))}</td>
				${deducted_day_columns
					.map(
						([fieldname]) =>
							`<td class="amount">${escape(days(period[fieldname]))}</td>`,
					)
					.join("")}
				<td class="amount">${escape(days(period.payment_days))}</td>
			</tr>`,
		)
		.join("");

	return `
		<div class="salary-revision-label">${__("Salary Structure Assignments")}</div>
		<div class="salary-revision-table">
			<table>
				<thead>
					<tr>
						<th>${__("Assignment")}</th>
						<th class="wrap">${__("Salary Structure")}</th>
						<th>${__("From Date")}</th>
						<th>${__("To Date")}</th>
						<th class="amount">${__("Base")}</th>
						<th class="amount">${__("Working Days")}</th>
						${deducted_day_columns.map(([, label]) => `<th class="amount">${label}</th>`).join("")}
						<th class="amount">${__("Payment Days")}</th>
					</tr>
				</thead>
				<tbody>
					${rows}
					<tr>
						<td colspan="5">${__("Total")}</td>
						<td class="amount">${escape(days(total("total_working_days")))}</td>
						${deducted_day_columns
							.map(
								([fieldname]) =>
									`<td class="amount">${escape(days(total(fieldname)))}</td>`,
							)
							.join("")}
						<td class="amount">${escape(days(total("payment_days")))}</td>
					</tr>
				</tbody>
			</table>
		</div>
	`;
};
