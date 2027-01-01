import { AppointmentLetterDialog } from "./appointment_letter_dialog.js";
import { CreateEmployeeDialog } from "./create_employee_dialog.js";
import { SalaryStructureAssignmentDialog } from "./salary_structure_assignment_dialog.js";
import { UserRolesDialog } from "./user_roles_dialog.js";

const PREBOARDING_BADGES = {
	"Awaiting Employee Details": () => ({ label: __("Awaiting employee details"), theme: "blue" }),
	"Details Submitted": () => ({ label: __("Details submitted"), theme: "amber" }),
};

const ACTION_HANDLERS = {
	"Create User": {
		get_value: (list) => list.frm.doc.user,
		get_actions: (list, row, state) =>
			state === "done"
				? [open_action("User", list.frm.doc.user)]
				: [{ label: __("Create"), onclick: () => open_user_dialog(list) }],
	},
	"Appointment Letter": {
		get_value: (list, row) => {
			const sent_on = list.frm.doc.appointment_letter_sent_on;
			if (sent_on)
				return __("Sent on {0}", [frappe.datetime.str_to_user(sent_on, false, true)]);
			return get_letter(list);
		},
		get_actions: (list, row, state) => {
			const letter = get_letter(list);
			if (state === "done") return letter ? [open_action("Appointment Letter", letter)] : [];
			const label = letter ? __("Send") : __("Create");
			return [{ label, onclick: () => open_letter_dialog(list) }];
		},
	},
	NDA: {
		get_value: (list) => {
			const sent_on = list.frm.doc.nda_sent_on;
			if (sent_on)
				return __("Sent on {0}", [frappe.datetime.str_to_user(sent_on, false, true)]);
			return list.frm.doc.__onload?.nda_print_format;
		},
		get_actions: (list, row, state) => {
			if (!is_open(state) || !list.can_work_on(row)) return [];
			return [{ label: __("Send"), onclick: () => open_nda_dialog(list) }];
		},
	},
	"Create Employee": {
		get_value: (list, row) => row.reference_name,
		get_badge: (list, row, state) => {
			if (state === "done") return null;
			return PREBOARDING_BADGES[list.frm.doc.boarding_status]?.() || null;
		},
		get_actions: (list, row, state) =>
			state === "done"
				? [open_action("Employee", row.reference_name)]
				: [{ label: __("Create"), onclick: () => create_employee(list) }],
	},
	"Set Roles": {
		get_value: (list) => {
			const access = get_user_access(list);
			const assigned = [...(access.role_profiles || []), ...(access.extra_roles || [])];
			if (assigned.length) return assigned.join(", ");
			return list.frm.doc.roles_set_on ? __("Default roles") : null;
		},
		get_actions: (list, row, state) => {
			if (state === "done")
				return [open_action("User", list.frm.doc.user, "roles_permissions_tab")];
			if (!is_open(state)) return [];
			return [{ label: __("Set"), onclick: () => open_roles_dialog(list) }];
		},
	},
	Assign: {
		get_value: (list, row) => {
			if (row.reference_name) return row.reference_name;
			const draft = get_draft(list, row);
			if (draft) return __("Draft {0} to submit", [draft]);
			return list.get_offer_default(row.reference_doctype)?.value;
		},
		get_actions: (list, row, state) => {
			if (row.reference_name)
				return [open_action(row.reference_doctype, row.reference_name)];
			if (!is_open(state)) return [];
			const draft = get_draft(list, row);
			if (draft)
				return [{ ...open_action(row.reference_doctype, draft), label: __("Open Draft") }];
			return [{ label: __("Assign"), onclick: () => assign(list, row) }];
		},
	},
	Manual: {
		get_value: () => null,
		get_actions: (list, row, state) => {
			if (is_open(state))
				return [
					{
						label: __("Mark Done"),
						toggles_done: true,
						onclick: () => list.call("complete_activity", { row: row.name }),
					},
				];
			if (state === "done" && list.can_work_on(row))
				return [
					{
						label: __("Undo"),
						variant: "subtle",
						toggles_done: true,
						onclick: () => list.call("reopen_activity", { row: row.name }),
					},
				];
			return [];
		},
	},
};

function get_letter(list) {
	return list.frm.doc.__onload?.appointment_letter;
}

function get_draft(list, row) {
	return list.frm.doc.__onload?.draft_assignments?.[row.reference_doctype];
}

function is_open(state) {
	return state === "open";
}

export function get_action_handler(action) {
	return ACTION_HANDLERS[action] || ACTION_HANDLERS.Manual;
}

function open_action(doctype, name, tab) {
	return {
		label: __("Open"),
		variant: "subtle",
		onclick: () => {
			if (tab) frappe.route_hooks.after_load = (frm) => frm.layout.select_tab(tab);
			frappe.set_route("Form", doctype, name);
		},
	};
}

function open_user_dialog(list) {
	const frm = list.frm;
	const dialog = new frappe.ui.Dialog({
		title: __("Create a login for {0}", [frappe.utils.escape_html(frm.doc.employee_name)]),
		static: true,
		fields: [
			{
				fieldname: "personal_email",
				label: __("Personal Email"),
				fieldtype: "Data",
				options: "Email",
				default: frm.doc.personal_email,
				mandatory_depends_on: "eval:doc.create_user_for == 'Personal Email'",
			},
			{
				fieldname: "company_email",
				label: __("Company Email"),
				fieldtype: "Data",
				options: "Email",
				default: frm.doc.company_email,
				mandatory_depends_on: "eval:doc.create_user_for == 'Company Email'",
			},
			{
				fieldname: "create_user_for",
				label: __("Log in with"),
				fieldtype: "Select",
				options: ["Company Email", "Personal Email"],
				default: "Company Email",
			},
		],
		primary_action_label: __("Create login"),
		primary_action: async (values) => {
			const cancel_btn = dialog.get_secondary_btn().prop("disabled", true);
			let outcome;
			try {
				outcome = await list.call("create_user", values, { freeze: false });
			} finally {
				cancel_btn.prop("disabled", false);
			}
			dialog.hide();
			if (outcome === "adopted") {
				show_user_adopted(list.frm.doc.user);
				return;
			}
			show_invite_sent(list.frm.doc.user, outcome);
		},
		secondary_action_label: __("Cancel"),
		secondary_action: () => dialog.hide(),
	});
	if (frm.doc.__onload?.can_send_email === false) {
		frappe.ui
			.alert({
				title: __("Email isn't set up"),
				description: __(
					"{0} won't get their invite. Add an outgoing email account first, then create the login.",
					[frm.doc.employee_name],
				),
				theme: "yellow",
				primary_action: {
					label: __("Set up email"),
					onclick: () => {
						dialog.hide();
						frappe.new_doc("Email Account");
					},
				},
				css_class: "mb-4",
			})
			.prependTo(dialog.body);
	}
	dialog.show();
}

function show_user_adopted(user) {
	frappe.msgprint({
		title: __("User linked"),
		indicator: "green",
		message: __("{0} is already this employee's login, so no email was sent.", [
			`<b>${frappe.utils.escape_html(user)}</b>`,
		]),
	});
}

function show_invite_sent(email, outcome) {
	const recipient = [`<b>${frappe.utils.escape_html(email)}</b>`];
	frappe.msgprint({
		title: __("Welcome email sent"),
		indicator: "green",
		message:
			outcome === "welcome"
				? __("We sent a welcome email to {0} to set their password.", recipient)
				: __(
						"We sent a welcome email to {0} with a link to the preboarding page where they submit their details and upload required documents.",
						recipient,
				  ),
	});
}

function open_roles_dialog(list) {
	new UserRolesDialog({ list, access: get_user_access(list) }).show();
}

function get_user_access(list) {
	return list.frm.doc.__onload?.user_access || {};
}

async function open_letter_dialog(list) {
	await list.save_if_dirty();
	const name = get_letter(list);
	const letter = name
		? await frappe.db.get_doc("Appointment Letter", name)
		: await frappe.xcall(
				"hrms.hr.doctype.employee_onboarding.employee_onboarding.make_appointment_letter",
				{ source_name: list.frm.doc.name },
		  );
	new AppointmentLetterDialog({
		letter,
		on_save: () => list.frm.reload_doc(),
		on_sent: () => list.frm.reload_doc(),
	}).show();
}

function open_nda_dialog(list) {
	const doc = list.frm.doc;
	const dialog = new frappe.ui.Dialog({
		title: __("Send NDA"),
		size: "large",
		fields: [
			{
				fieldname: "print_format",
				label: __("Print Format"),
				fieldtype: "Link",
				options: "Print Format",
				reqd: 1,
				default: doc.__onload?.nda_print_format,
				get_query: () => ({ filters: { doc_type: doc.doctype, disabled: 0 } }),
				onchange: () => render_preview(),
			},
			{
				fieldname: "recipient",
				label: __("To"),
				fieldtype: "Data",
				options: "Email",
				reqd: 1,
				default: doc.company_email || doc.personal_email,
			},
			{
				fieldname: "subject",
				label: __("Subject"),
				fieldtype: "Data",
				reqd: 1,
				default: __("Non-Disclosure Agreement - {0}", [doc.employee_name]),
			},
			{
				fieldname: "message",
				label: __("Message"),
				fieldtype: "Text Editor",
				reqd: 1,
				default: get_nda_message(doc),
			},
			{ fieldtype: "Section Break", label: __("Preview") },
			{ fieldname: "preview", fieldtype: "HTML" },
		],
		primary_action_label: __("Send"),
		primary_action: async (values) => {
			await list.call("send_nda", values);
			dialog.hide();
			frappe.show_alert({
				message: __("NDA sent to {0}", [frappe.utils.escape_html(values.recipient)]),
				indicator: "green",
			});
		},
	});

	function render_preview() {
		hrms.print_utils.render_print_html(
			dialog.fields_dict.preview.$wrapper,
			doc,
			dialog.get_value("print_format"),
		);
	}

	dialog.show();
	render_preview();
}

function get_nda_message(doc) {
	const escape = frappe.utils.escape_html;
	return [
		__("Dear {0},", [escape(doc.employee_name)]),
		__("Please find attached the non-disclosure agreement with {0}.", [escape(doc.company)]),
		__("Please sign and return a copy of it."),
		__("Regards,"),
	]
		.map((line) => `<p>${line}</p>`)
		.join("<p><br></p>");
}

async function create_employee(list) {
	await list.save_if_dirty();
	const doc = await frappe.xcall(
		"hrms.hr.doctype.employee_onboarding.employee_onboarding.make_employee",
		{ source_name: list.frm.doc.name },
	);
	new CreateEmployeeDialog({
		employee: doc,
		on_created: () => list.frm.reload_doc(),
	}).show();
}

function assign(list, row) {
	if (row.reference_doctype === "Salary Structure Assignment")
		return assign_salary_structure(list);
	const doc = list.frm.doc;
	const action = hrms.assignments
		.get_assignment_actions()
		.find((candidate) => candidate.doctype === row.reference_doctype);
	if (!action) {
		frappe.ui.toast({
			message: __("No assignment is available for {0}", [__(row.activity_name)]),
		});
		return;
	}

	const offer_default = list.get_offer_default(row.reference_doctype);
	const defaults = offer_default ? { [offer_default.fieldname]: offer_default.value } : {};
	const ctx = {
		employee: doc.employee,
		employee_name: doc.employee_name,
		company: doc.company,
		date_of_joining: doc.date_of_joining,
	};
	hrms.assignments.open_assignment(ctx, {
		...action,
		prefill: (ctx) => ({ ...action.prefill(ctx), ...defaults }),
		redirect: false,
		on_hide: () => frappe.after_ajax(() => list.call("sync_activities")),
	});
}

async function assign_salary_structure(list) {
	await list.save_if_dirty();
	await frappe.model.with_doctype("Salary Structure Assignment");
	const doc = list.frm.doc;
	const offer_default = list.get_offer_default("Salary Structure Assignment");
	const assignment = Object.assign(
		frappe.model.get_new_doc("Salary Structure Assignment", null, null, true),
		{
			employee: doc.employee,
			employee_name: doc.employee_name,
			company: doc.company,
			from_date: doc.date_of_joining,
		},
		offer_default ? { [offer_default.fieldname]: offer_default.value } : {},
	);
	new SalaryStructureAssignmentDialog({
		assignment,
		on_saved: () => list.call("sync_activities"),
	}).show();
}
