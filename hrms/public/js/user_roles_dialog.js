import { RecordTabsDialog, make_panel_body } from "./record_tabs_dialog.js";

export class UserRolesDialog extends RecordTabsDialog {
	constructor({ list, access }) {
		super("User", { name: list.frm.doc.user });
		this.list = list;
		this.access = access;
	}

	async show() {
		await frappe.model.with_doctype("User Role Profile");
		this.roles = await get_assignable_roles();
		await super.show();
		this.dialog.$wrapper.addClass("eo-roles-dialog");
		this.get_field("role_search")?.$input.on("input", () => this.filter_roles());
	}

	filter_roles() {
		const text = (this.get_field("role_search")?.get_value() || "").trim().toLowerCase();
		for (const option of this.checklist_options?.roles || []) {
			option.$checkbox?.toggle(!text || option.label.toLowerCase().includes(text));
		}
	}

	make_tabs() {
		return [
			{ label: __("Roles"), content: this.make_fields_panel(this.get_role_fields()) },
			{ label: __("Modules"), content: this.make_fields_panel(this.get_module_fields()) },
		];
	}

	make_fields_panel(fields) {
		const body = make_panel_body();
		const group = new frappe.ui.FieldGroup({ body: body[0], fields });
		group.make();
		this.groups.push(group);
		return body;
	}

	get_role_fields() {
		return [
			{
				fieldname: "assign_by",
				label: __("Assign By"),
				fieldtype: "Select",
				options: [
					{ label: __("Roles"), value: "Roles" },
					{ label: __("Role Profiles"), value: "Role Profiles" },
				],
				default: "Roles",
				onchange: () => setTimeout(() => this.filter_roles()),
			},
			...(this.roles
				? [
						{
							fieldname: "role_search",
							label: __("Roles"),
							fieldtype: "Data",
							placeholder: __("Search roles"),
							depends_on: "eval:doc.assign_by == 'Roles'",
						},
				  ]
				: []),
			this.roles
				? this.make_checklist("roles", {
						depends_on: "eval:doc.assign_by == 'Roles'",
						select_all: false,
						values: this.roles,
						checked: (role) => (this.access.roles || []).includes(role),
				  })
				: {
						fieldname: "roles_note",
						fieldtype: "HTML",
						depends_on: "eval:doc.assign_by == 'Roles'",
						options: `<div class="form-group">${frappe.ui.alert.html({
							title: __("Only users who can edit users can change roles"),
							theme: "yellow",
						})}</div>`,
				  },
			{
				fieldname: "role_profiles",
				label: __("Role Profiles"),
				fieldtype: "Table MultiSelect",
				options: "User Role Profile",
				depends_on: "eval:doc.assign_by == 'Role Profiles'",
			},
			{
				fieldname: "profile_warning",
				fieldtype: "HTML",
				depends_on: "eval:doc.assign_by == 'Role Profiles'",
				options: `<div class="form-group">${frappe.ui.alert.html({
					title: __("Role profiles replace all of the user's roles"),
					theme: "yellow",
				})}</div>`,
			},
		];
	}

	get_module_fields() {
		return [
			{
				fieldname: "module_profile",
				label: __("Module Profile"),
				fieldtype: "Link",
				options: "Module Profile",
				default: this.access.module_profile,
			},
			...(this.access.modules
				? [
						this.make_checklist("modules", {
							label: __("Allow Modules"),
							depends_on: "eval:!doc.module_profile",
							values: this.access.modules,
							checked: (module) =>
								!(this.access.blocked_modules || []).includes(module),
						}),
				  ]
				: []),
		];
	}

	make_checklist(fieldname, { label, depends_on, values, checked, select_all = true }) {
		const options = values.map((value) => ({
			label: __(value),
			value,
			checked: checked(value),
		}));
		this.checklist_options = { ...this.checklist_options, [fieldname]: options };
		return {
			fieldname,
			label,
			fieldtype: "MultiCheck",
			columns: "12rem 3",
			select_all,
			depends_on,
			options,
			on_change: () => {
				const selected = this.get_field(fieldname).selected_options;
				for (const option of options) option.checked = selected.includes(option.value);
			},
		};
	}

	get_field(fieldname) {
		return this.groups.map((group) => group.get_field(fieldname)).find(Boolean);
	}

	get_profile() {
		const doc = this.list.frm.doc;
		return { name: doc.employee_name, email: doc.user };
	}

	get_actions() {
		return [
			{ label: __("Keep Current Roles"), onclick: () => this.save({}) },
			{ label: __("Save"), variant: "solid", onclick: () => this.apply() },
		];
	}

	apply() {
		const values = Object.assign({}, ...this.groups.map((group) => group.get_values(true)));
		const args = get_access_args(values, {
			roles: Boolean(this.roles),
			modules: Boolean(this.access.modules),
		});
		if (args) this.save(args);
	}

	async save(args) {
		await this.list.call("set_user_roles", args, { freeze_message: __("Setting roles") });
		this.dialog.hide();
	}
}

function get_assignable_roles() {
	if (!frappe.model.can_read("Role")) return null;
	return frappe.xcall("frappe.core.doctype.user.user.get_all_roles");
}

function get_access_args(values, can_edit) {
	const { assign_by, roles, role_profiles, module_profile, modules } = values;
	const args = { module_profile };
	if (can_edit.modules && !module_profile) args.modules = modules || [];
	if (assign_by === "Role Profiles") {
		args.role_profiles = (role_profiles || []).map((row) => row.role_profile);
		if (!args.role_profiles.length) {
			frappe.ui.toast({
				type: "error",
				message: __("Pick a role profile, or keep the current roles"),
			});
			return null;
		}
		args.assign_by = assign_by;
	} else if (can_edit.roles) {
		args.assign_by = assign_by;
		args.roles = roles || [];
	}
	return args;
}
