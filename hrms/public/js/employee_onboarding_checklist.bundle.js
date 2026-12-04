import { get_action_handler } from "./onboarding_actions.js";

frappe.provide("hrms.ui");

const STATUS = { "In Progress": "in_progress", Stuck: "stuck" };

const ROW_STATUS = Object.fromEntries(Object.entries(STATUS).map(([row, item]) => [item, row]));

hrms.ui.EmployeeOnboardingChecklist = class EmployeeOnboardingChecklist {
	constructor({ frm }) {
		this.frm = frm;
		this.pending = Promise.resolve();
		this.user_options = {};
	}

	render() {
		const wrapper = this.frm.fields_dict.onboarding_checklist.wrapper;
		const props = this.get_props();
		if (this.island && this.wrapper === wrapper && this.is_same_doc()) {
			this.island.update(props);
			return;
		}
		this.island?.unmount();
		this.wrapper = wrapper;
		$(wrapper).addClass("eo-checklist-field");
		this.docname = this.frm.doc.name;
		$(wrapper).empty();
		this.island = frappe.ui.mount_island("hrms.checklist", wrapper, props);
	}

	is_same_doc() {
		const name = this.frm.doc.name;
		return this.docname === name || frappe.model.new_names[this.docname] === name;
	}

	sync_if_needed() {
		const onload = this.frm.doc.__onload;
		if (!onload?.needs_sync || !this.is_started()) return;
		onload.needs_sync = false;
		this.call("sync_activities");
	}

	get_description() {
		const { employee_name, date_of_joining } = this.frm.doc;
		if (!employee_name) return "";
		if (!date_of_joining)
			return __("Everything {0} needs before their first day.", [employee_name]);
		const joining = moment(date_of_joining);
		const date = joining.format(joining.isSame(moment(), "year") ? "D MMM" : "D MMM YYYY");
		return frappe.datetime.get_diff(date_of_joining, frappe.datetime.get_today()) < 0
			? __("Everything {0} needs to settle in. Joined on {1}.", [employee_name, date])
			: __("Everything {0} needs before joining on {1}.", [employee_name, date]);
	}

	get_props() {
		const planning = this.is_planning();
		const started = this.is_started();
		return {
			title: __("Onboarding"),
			description: this.get_description(),
			addLabel: __("Add activity"),
			items: this.get_items(),
			searchUsers: (txt) => this.search_users(txt),
			onRemove: (row) => this.update_row("remove_activity", { row }),
			onSkip: (row) => this.call("skip_activity", { row }),
			onUnskip: (row) => this.call("unskip_activity", { row }),
			onAdd: planning
				? (label) => this.update_row("add_activity", { activity_name: label })
				: null,
			onReorder: planning ? (rows) => this.update_row("reorder_activities", { rows }) : null,
			onAssign: planning || started ? (row, user) => this.assign(row, user) : null,
			onDueDateChange: planning
				? (row, due_date) => this.update_row("set_activity_due_date", { row, due_date })
				: null,
			onStatusChange:
				this.frm.doc.docstatus === 1
					? (row, status) =>
							this.update_row("set_activity_progress", {
								row,
								status: ROW_STATUS[status] || null,
							})
					: null,
		};
	}

	get_item(row) {
		const handler = get_action_handler(row.action);
		const state = row.completed ? "done" : row.skipped ? "skipped" : "open";
		const saved = !this.frm.is_new() && !row.__islocal;
		const actions = this.get_actions(handler, row, state).map(({ onclick, ...action }) => ({
			...action,
			onClick: () => this.run_once(onclick),
		}));
		const toggle_done = actions.find((action) => action.toggles_done);

		return {
			id: row.name,
			label: __(row.activity_name),
			done: Boolean(row.completed),
			skipped: Boolean(row.skipped),
			status: STATUS[row.status],
			badge: handler.get_badge?.(this, row, state),
			description: row.description && frappe.utils.html2text(row.description),
			value: handler.get_value(this, row),
			assignee: row.user
				? { ...this.get_assignee(row.user), mine: row.user === frappe.session.user }
				: null,
			due_date: row.due_date,
			due_date_label: this.get_due_label(row),
			due_date_title: row.due_date ? frappe.datetime.str_to_user(row.due_date) : "",
			overdue: Boolean(
				row.due_date &&
					frappe.datetime.get_diff(row.due_date, frappe.datetime.get_today()) < 0,
			),
			locked: this.get_lock_reason(row),
			skippable: saved && this.frm.doc.docstatus < 2 && this.frm.has_perm("write"),
			removable: saved && Boolean(row.added_on_onboarding) && this.is_planning(),
			assignable: this.is_planning() || (this.is_started() && state === "open"),
			status_editable: this.can_work_on(row),
			actions: actions.filter((action) => !action.toggles_done),
			onToggleDone: toggle_done?.onClick || null,
		};
	}

	get_assignee(user) {
		if (this.user_options[user]) return this.user_options[user];
		const info = this.frm.doc.__onload?.user_info?.[user] || frappe.user_info(user);
		return this.get_user_option(user, info.fullname !== user ? info.fullname : "", info.image);
	}

	get_user_option(user, fullname, image) {
		return {
			value: user,
			label: fullname || user,
			description: fullname ? user : "",
			image: image || frappe.user_info(user).image,
		};
	}

	async search_users(txt) {
		const users = await frappe.db.get_link_options(
			"User",
			txt,
			{ user_type: "System User", enabled: 1 },
			20,
		);
		return users.map(({ value, description }) => {
			this.user_options[value] = this.get_user_option(value, description);
			return this.user_options[value];
		});
	}

	is_planning() {
		return this.frm.doc.docstatus === 0 && this.frm.has_perm("write");
	}

	is_started() {
		return this.frm.doc.docstatus === 1 && this.frm.has_perm("write");
	}

	assign(row, user) {
		if (this.is_planning()) return this.update_row("assign_activity", { row, user });
		return this.call("assign_activity", { row, user });
	}

	can_work_on(row) {
		return this.is_started() || this.is_own_row(row);
	}

	is_own_row(row) {
		return this.frm.doc.docstatus === 1 && row.user === frappe.session.user;
	}

	get_actions(handler, row, state) {
		const actions = handler.get_actions(this, row, state);
		if (this.is_started() || (this.is_own_row(row) && row.action === "Manual"))
			return actions.map((action) => ({ ...action, variant: "solid" }));
		if (state === "done" || row.reference_name) return actions;
		if (!this.is_planning()) return [];
		return actions.map((action) => ({
			...action,
			variant: "subtle",
			onclick: () =>
				frappe.throw({
					title: __("Document submission required"),
					message: __("Submit the onboarding to start its activities"),
				}),
		}));
	}

	get_due_label(row) {
		if (!row.due_date || row.completed || row.skipped) return "";
		const days = frappe.datetime.get_diff(row.due_date, frappe.datetime.get_today());
		const due = moment(row.due_date);
		if (days < -1) return __("{0} days late", [-days]);
		if (days === -1) return __("1 day late");
		if (days === 0) return __("Due today");
		if (days === 1) return __("Due tomorrow");
		if (days < 7) return __("Due {0}", [due.format("ddd")]);
		if (!this.is_planning()) return "";
		return __("Due {0}", [due.format(due.isSame(moment(), "year") ? "D MMM" : "D MMM YYYY")]);
	}

	get_items() {
		const rows = this.frm.doc.activities || [];
		// A step that waits on another step's action sits under that step in the list.
		const by_action = {};
		for (const row of rows) {
			if (row.action && row.action !== "Manual") by_action[row.action] ??= row.name;
		}
		return rows.map((row) => {
			const parent = row.depends_on_action && by_action[row.depends_on_action];
			return { ...this.get_item(row), parent: parent !== row.name ? parent || null : null };
		});
	}

	get_lock_reason(row) {
		const needed = this.frm.doc.__onload?.lock_reasons?.[row.name];
		if (!needed?.length) return null;
		return __("Needs: {0}", [needed.map((name) => __(name)).join(", ")]);
	}

	get_offer_default(doctype) {
		return this.frm.doc.__onload?.offer_defaults?.[doctype];
	}

	async run_once(onclick) {
		if (this.action_running) return;
		this.action_running = true;
		try {
			await onclick();
		} finally {
			this.action_running = false;
		}
	}

	call(method, args = {}, { freeze = true, freeze_message } = {}) {
		return this.enqueue(async () => {
			await this.save_if_dirty();
			const message = await this.run(method, args, { freeze, freeze_message });
			await this.frm.reload_doc();
			return message;
		});
	}

	update_row(method, args) {
		return this.enqueue(async () => {
			await this.save_if_dirty();
			await this.run(method, args);
			this.frm.refresh_fields();
			this.render();
		});
	}

	enqueue(task) {
		const result = this.pending.then(task);
		this.pending = result.catch(() => {});
		return result;
	}

	async run(method, args, opts = {}) {
		const { doctype, name, __onload } = this.frm.doc;
		const { message } = await frappe.call({
			method: "run_doc_method",
			args: { dt: doctype, dn: name, method, args },
			...opts,
		});
		this.frm.doc.__onload = { ...__onload, ...this.frm.doc.__onload };
		return message;
	}

	async save_if_dirty() {
		if (!this.frm.is_new() && !this.frm.is_dirty()) return;
		if (!frappe.ui.form.check_mandatory(this.frm)) throw new Error("Mandatory fields missing");

		let failed = false;
		const action = this.frm.doc.docstatus === 1 ? "Update" : "Save";
		await this.frm.save(action, null, null, () => (failed = true));
		if (failed || this.frm.is_new() || this.frm.is_dirty()) throw new Error("Save failed");
	}
};
