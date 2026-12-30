// Copyright (c) 2016, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("HR Settings", {
	refresh: function (frm) {
		frm.set_query("sender", () => {
			return {
				filters: {
					enable_outgoing: 1,
				},
			};
		});
		frm.set_query("hiring_sender", () => {
			return {
				filters: {
					enable_outgoing: 1,
				},
			};
		});
		frm.set_query("offer_email_template", () => ({
			filters: { reference_doctype: "Job Offer" },
		}));
		frm.set_query("rejection_email_template", () => ({
			filters: { reference_doctype: "Job Applicant" },
		}));
		frm.trigger("add_cloud_settings_button");
	},

	add_cloud_settings_button(frm) {
		if (!frappe.boot.cloud_settings?.enabled) return;

		frm.add_custom_button(__("Cloud Settings"), async () => {
			try {
				await frappe.require("cloud_settings.bundle.js");
				await hrms.cloud_settings.open();
			} catch (error) {
				frappe.msgprint({
					title: __("Cloud Settings"),
					message: frappe.utils.escape_html(
						error?.message || __("Could not open Cloud Settings."),
					),
					indicator: "red",
				});
			}
		});
	},
});

frappe.tour["HR Settings"] = [
	{
		fieldname: "emp_created_by",
		title: __("Employee Naming By"),
		description: __(
			"Employee can be named by Employee ID if you assign one, or via Naming Series. Select your preference here.",
		),
	},
	{
		fieldname: "standard_working_hours",
		title: __("Standard Working Hours"),
		description: __(
			"Enter the Standard Working Hours for a normal work day. These hours will be used in calculations of reports such as Employee Hours Utilization and Project Profitability analysis.",
		),
	},
	{
		fieldname: "leave_and_expense_claim_settings",
		title: __("Leave and Expense Claim Settings"),
		description: __(
			"Review various other settings related to Employee Leaves and Expense Claim",
		),
	},
];
