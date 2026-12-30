// Copyright (c) 2020, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Leave Policy Assignment", {
	onload: function (frm) {
		frm.ignore_doctypes_on_cancel_all = ["Leave Ledger Entry"];

		frm.set_query("leave_policy", function () {
			return {
				filters: {
					docstatus: 1,
				},
			};
		});
		frm.set_query("leave_period", function () {
			return {
				filters: {
					is_active: 1,
					company: frm.doc.company,
				},
			};
		});
	},

	refresh: function (frm) {
		if (frm.doc.docstatus === 1 && frm.perm[0]?.submit) {
			frappe
				.call({
					method: "hrms.hr.doctype.leave_policy_assignment.leave_policy_assignment.get_replacing_assignment",
					args: { assignment: frm.doc.name },
				})
				.then((r) => {
					// the policy of a replaced assignment is changed on the assignment that replaced it
					if (r.message) return;
					frm.add_custom_button(__("Change Leave Policy"), () =>
						frm.events.show_change_policy_dialog(frm),
					);
				});
		}
	},

	show_change_policy_dialog: function (frm) {
		const dialog = new frappe.ui.Dialog({
			title: __("Change Leave Policy"),
			fields: [
				{
					fieldtype: "HTML",
					options: `<p class="text-muted small">${__(
						"This assignment and its leave allocations will end the day before the Change Date. A new assignment with the new policy starts on the Change Date with pro-rated leaves.",
					)}</p>`,
				},
				{
					fieldname: "new_leave_policy",
					fieldtype: "Link",
					label: __("New Leave Policy"),
					options: "Leave Policy",
					reqd: 1,
					get_query: () => ({
						filters: { docstatus: 1, name: ["!=", frm.doc.leave_policy] },
					}),
				},
				{
					fieldname: "change_date",
					fieldtype: "Date",
					label: __("Change Date"),
					reqd: 1,
					default: frappe.datetime.get_today(),
				},
				{
					fieldname: "move_leave_balance",
					fieldtype: "Check",
					label: __("Move leave balance to the new allocation"),
					description: __(
						"Unused leaves are added to the new allocation of the same leave type and leaves used beyond the shortened allocation are deducted from it. If unchecked, unused leaves expire.",
					),
					default: 1,
				},
			],
			primary_action_label: __("Change"),
			primary_action(values) {
				frm.call({
					method: "change_leave_policy",
					doc: frm.doc,
					args: values,
					freeze: true,
					freeze_message: __("Changing Leave Policy..."),
				}).then((r) => {
					dialog.hide();
					if (r.message) {
						frappe.show_alert({
							message: __("New Leave Policy Assignment {0} created", [r.message]),
							indicator: "green",
						});
						frappe.set_route("Form", "Leave Policy Assignment", r.message);
					}
				});
			},
		});
		dialog.show();
	},

	assignment_based_on: function (frm) {
		if (frm.doc.assignment_based_on) {
			frm.events.set_effective_date(frm);
		} else {
			frm.set_value("effective_from", "");
			frm.set_value("effective_to", "");
		}
	},

	leave_period: function (frm) {
		if (frm.doc.leave_period) {
			frm.events.set_effective_date(frm);
		}
	},

	set_effective_date: function (frm) {
		if (frm.doc.assignment_based_on == "Leave Period" && frm.doc.leave_period) {
			frappe.model.with_doc("Leave Period", frm.doc.leave_period, function () {
				let from_date = frappe.model.get_value(
					"Leave Period",
					frm.doc.leave_period,
					"from_date",
				);
				let to_date = frappe.model.get_value(
					"Leave Period",
					frm.doc.leave_period,
					"to_date",
				);
				frm.set_value("effective_from", from_date);
				frm.set_value("effective_to", to_date);
			});
		} else if (frm.doc.assignment_based_on == "Joining Date" && frm.doc.employee) {
			frappe.model.with_doc("Employee", frm.doc.employee, function () {
				let from_date = frappe.model.get_value(
					"Employee",
					frm.doc.employee,
					"date_of_joining",
				);
				frm.set_value("effective_from", from_date);
				frm.set_value(
					"effective_to",
					frappe.datetime.add_days(
						frappe.datetime.add_months(frm.doc.effective_from, 12),
						-1,
					),
				);
			});
		}
		frm.refresh();
	},
});
