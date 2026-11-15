// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt

frappe.provide("erpnext.job_offer");

frappe.ui.form.on("Job Offer", {
	onload: function (frm) {
		frm.set_query("select_terms", function () {
			return { filters: { hr: 1 } };
		});

		frm.set_query("salary_structure", function () {
			return {
				filters: {
					company: frm.doc.company,
					docstatus: 1,
					is_active: "Yes",
				},
			};
		});

		frm.set_query("department", function () {
			return { filters: { company: frm.doc.company } };
		});

		frm.set_query("reports_to", function () {
			return { filters: { company: frm.doc.company, status: "Active" } };
		});

		frm.set_query("offer_letter_print_format", function () {
			return { filters: { doc_type: "Job Offer", disabled: 0 } };
		});

		set_default_leave_and_holidays(frm);
	},

	setup: function (frm) {
		frm.email_field = "applicant_email";
		frm.hide_submit_message = true;
	},

	salary_structure: function (frm) {
		set_per_cycle_label(frm);

		if (!set_calculation_basis(frm)) {
			update_compensation(frm);
		}
	},

	select_terms: function (frm) {
		erpnext.utils.get_terms(frm.doc.select_terms, frm.doc, function (r) {
			if (!r.exc) {
				frm.set_value("terms", r.message);
			}
		});
	},
	job_offer_term_template: function (frm) {
		if (!frm.doc.job_offer_term_template) return;

		frappe.db
			.get_doc("Job Offer Term Template", frm.doc.job_offer_term_template)
			.then((doc) => {
				frm.clear_table("offer_terms");
				doc.offer_terms.forEach((term) => {
					frm.add_child("offer_terms", term);
				});
				refresh_field("offer_terms");
			});
	},

	leave_policy: function (frm) {
		set_leave_allocations(frm);
	},

	holiday_list: function (frm) {
		set_holiday_summary(frm);
	},

	offer_letter_print_format: function (frm) {
		render_offer_letter_preview(frm);
	},

	signature: function (frm) {
		render_offer_letter_preview(frm);
	},

	letter_head: function (frm) {
		render_offer_letter_preview(frm);
	},

	start_time: function (frm) {
		set_working_hours(frm);
	},

	end_time: function (frm) {
		set_working_hours(frm);
	},

	refresh: function (frm) {
		set_per_cycle_label(frm);
		bind_regional_inputs(frm);
		bind_grade_reselect(frm);
		add_email_button(frm);
		add_mark_as_buttons(frm);
		set_draft_intro(frm);
		prefill_new_offer(frm);
		render_offer_letter_preview(frm);

		const onload = frm.doc.__onload || {};
		const accepted =
			!frm.doc.__islocal && frm.doc.status == "Accepted" && frm.doc.docstatus === 1;

		if (accepted && !onload.employee_onboarding) {
			frm.add_custom_button(
				__("Employee Onboarding"),
				function () {
					erpnext.job_offer.make_employee_onboarding(frm);
				},
				__("Create"),
			);
			frm.page.set_inner_btn_group_as_primary(__("Create"));
		}

		if (accepted && !onload.employee) {
			frm.add_custom_button(
				__("Employee"),
				function () {
					erpnext.job_offer.make_employee(frm);
				},
				__("Create"),
			);
		}

		if (onload.employee_onboarding) {
			frm.add_custom_button(
				__("Employee Onboarding"),
				function () {
					frappe.set_route("Form", "Employee Onboarding", onload.employee_onboarding);
				},
				__("View"),
			);
		}

		if (onload.employee) {
			frm.add_custom_button(
				__("Employee"),
				function () {
					frappe.set_route("Form", "Employee", onload.employee);
				},
				__("View"),
			);
		}
	},

	on_tab_change: function (frm) {
		capture_tab_view(frm);
		if (frm.get_active_tab()?.df?.fieldname === "printing_tab") {
			render_offer_letter_preview(frm);
		}
	},
});

function capture_job_offer_event(event, props) {
	if (!frappe.telemetry?.enabled) return;
	frappe.telemetry.capture(event, "hrms", props);
}

function capture_tab_view(frm) {
	const tab = frm.get_active_tab()?.df?.fieldname;
	const key = `${frm.docname}:${tab}`;
	frm.viewed_tabs ??= new Set();
	if (!tab || frm.viewed_tabs.has(key)) return;

	frm.viewed_tabs.add(key);
	capture_job_offer_event("job_offer_tab_viewed", {
		tab,
		is_new: frm.is_new(),
		docstatus: frm.doc.docstatus,
	});
}

function is_awaiting_answer(frm) {
	return (
		frm.doc.docstatus === 1 && ["Ready to Send", "Awaiting Response"].includes(frm.doc.status)
	);
}

function add_email_button(frm) {
	if (!is_awaiting_answer(frm)) return;

	// "Mark as Sent" also moves the status on, so only a letter that was actually emailed is a resend
	const resend = Boolean((frm.doc.__onload || {}).offer_letter_sent);
	const label = resend ? __("Resend Offer Letter") : __("Email Offer Letter");
	frm.add_custom_button(label, () => {
		capture_job_offer_event("offer_letter_email_opened", { resend });
		email_offer_letter(frm);
	});
	if (frm.doc.status !== "Awaiting Response")
		frm.change_custom_button_type(label, null, "primary");
}

const OFFER_ANSWER_API = "hrms.hr.doctype.job_offer.job_offer.set_offer_answer";

function add_mark_as_buttons(frm) {
	if (!is_awaiting_answer(frm)) return;

	const group = __("Mark as");
	const mark = (label, status) =>
		frm.add_custom_button(
			label,
			async () => {
				await frappe.xcall(OFFER_ANSWER_API, { job_offer: frm.doc.name, status });
				frm.reload_doc();
			},
			group,
		);
	if (frm.doc.status === "Ready to Send") mark(__("Sent"), "Awaiting Response");
	mark(__("Accepted"), "Accepted");
	mark(__("Declined"), "Rejected");
}

function set_draft_intro(frm) {
	if (frm.doc.docstatus !== 0 || frm.is_new()) return;
	frm.set_intro(
		__(
			"Submit the offer to lock its terms. Then email the letter, or mark it as sent if you shared it another way.",
		),
		"blue",
	);
}

/** A new offer starts today, in the department and branch of the job opening the applicant applied to. Blanks only. */
async function prefill_new_offer(frm) {
	if (!frm.is_new() || !frm.doc.job_applicant || frm.prefill_done === frm.doc.job_applicant)
		return;
	frm.prefill_done = frm.doc.job_applicant;

	const opening = await get_job_opening(frm.doc.job_applicant, ["department", "location"]);
	const values = {
		offer_date: frm.doc.offer_date || frappe.datetime.get_today(),
		department: frm.doc.department || opening.department,
		branch: frm.doc.branch || opening.location,
	};
	for (const [field, value] of Object.entries(values)) {
		if (value && !frm.doc[field]) await frm.set_value(field, value);
	}
}

async function get_job_opening(job_applicant, fields) {
	const { message: applicant } = await frappe.db.get_value(
		"Job Applicant",
		job_applicant,
		"job_title",
	);
	if (!applicant?.job_title) return {};
	const { message } = await frappe.db.get_value("Job Opening", applicant.job_title, fields);
	return message || {};
}

async function email_offer_letter(frm) {
	const { email_sender: sender } = await frappe.xcall(
		"hrms.hr.doctype.job_offer.job_offer.get_sender_account",
		{},
		"GET",
	);
	if (!sender) {
		frappe.msgprint(
			__(
				"Email isn't set up, so the letter can't be sent from here. Download it and send it yourself, then use Mark as → Sent.",
			),
		);
		return;
	}

	const { job_title } = await get_job_opening(frm.doc.job_applicant, ["job_title"]);
	const position = job_title || frm.doc.designation;
	hrms.print_utils.email_with_print(frm, {
		print_format: frm.doc.offer_letter_print_format || "Job Offer Classic",
		subject: __("Offer of Employment - {0}", [position]),
		sender,
		recipients: frm.doc.applicant_email,
		message: offer_letter_message(frm.doc, position),
	});
}

function render_offer_letter_preview(frm) {
	hrms.print_utils.render_print_preview(
		frm,
		"offer_letter_preview",
		frm.doc.docstatus === 2 ? null : frm.doc.offer_letter_print_format,
	);
}

function offer_letter_message(doc, position) {
	const escape = frappe.utils.escape_html;
	const format_date = (date) => frappe.datetime.global_date_format(date);

	const lines = [
		__("Dear {0},", [escape(doc.applicant_name)]),
		__(
			"We are delighted to offer you the position of {0} at {1}. Please find attached your offer letter, which sets out the details of your role and compensation.",
			[escape(position), escape(doc.company)],
		),
		doc.offer_valid_till
			? __(
					"This offer is valid until {0}. Please review the letter and confirm your acceptance by then.",
					[format_date(doc.offer_valid_till)],
			  )
			: __("Please review the letter and confirm your acceptance at the earliest."),
		doc.date_of_joining
			? __("We look forward to welcoming you on {0}.", [format_date(doc.date_of_joining)])
			: __("We look forward to welcoming you to the team."),
		`${__("Regards,")}<br>${escape(frappe.session.user_fullname || "")}`,
	];

	return lines.map((line) => `<p>${line}</p>`).join("");
}

erpnext.job_offer.make_employee = function (frm) {
	frappe.model.open_mapped_doc({
		method: "hrms.hr.doctype.job_offer.job_offer.make_employee",
		frm: frm,
	});
};

erpnext.job_offer.make_employee_onboarding = function (frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Create Employee Onboarding"),
		fields: [
			{
				fieldname: "boarding_begins_on",
				fieldtype: "Date",
				label: __("Onboarding Begins On"),
				default: frappe.datetime.get_today(),
				reqd: 1,
			},
			{
				fieldname: "date_of_joining",
				fieldtype: "Date",
				label: __("Date of Joining"),
				default: frm.doc.date_of_joining,
				read_only: frm.doc.date_of_joining ? 1 : 0,
				reqd: 1,
			},
		],
		primary_action_label: __("Create"),
		primary_action: (values) =>
			frappe
				.call({
					method: "hrms.hr.doctype.job_offer.job_offer.create_employee_onboarding",
					args: { job_offer: frm.doc.name, ...values },
					freeze: true,
					freeze_message: __("Creating the onboarding"),
				})
				.then((r) => {
					dialog.hide();
					frappe.set_route("Form", "Employee Onboarding", r.message);
				}),
	});
	dialog.show();
};

function set_calculation_basis(frm) {
	const basis = frm.doc.calculate_component_amount_from;

	if (!frm.doc.salary_structure) {
		if (!basis) return false;
		frm.set_value("calculate_component_amount_from", "");
		return true;
	}

	if (basis) return false;

	frm.set_value("calculate_component_amount_from", "Base and Variable");
	return true;
}

function bind_grade_reselect(frm) {
	const $input = frm.get_field("grade").$input;
	if (!$input) return;

	$input.off("awesomplete-selectcomplete.base").on("awesomplete-selectcomplete.base", (e) => {
		const grade = e.originalEvent.text.value;
		if (grade === frm.doc.grade) set_base_from_grade(frm, grade);
	});
}

function set_base_from_grade(frm, grade) {
	if (frm.doc.calculate_component_amount_from === "CTC") return;

	const requested_base = frm.doc.base;
	frappe.db.get_value("Employee Grade", grade, ["default_base_pay", "currency"]).then((r) => {
		const inputs_unchanged =
			frm.doc.grade === grade &&
			frm.doc.calculate_component_amount_from !== "CTC" &&
			frm.doc.base === requested_base;
		const base = r.message && r.message.default_base_pay;
		const grade_currency = r.message && r.message.currency;
		if (grade_currency && grade_currency !== frm.doc.currency) return;
		if (inputs_unchanged && base && base !== frm.doc.base) frm.set_value("base", base);
	});
}

function clear_compensation(frm) {
	if (!(frm.doc.ctc_breakup || []).length && !frm.doc.gross) return;

	frm.clear_table("ctc_breakup");
	frm.refresh_field("ctc_breakup");
	frm.set_value("gross", 0);
}

function update_compensation(frm) {
	if (frm.__updating_compensation) {
		frm.__compensation_pending = true;
		return;
	}

	if (!frm.doc.salary_structure) {
		clear_compensation(frm);
		return;
	}

	if (!compensation_driver(frm)) return;

	const was_empty = !(frm.doc.ctc_breakup || []).length;
	const sent = compensation_signature(frm);
	const release = hold_compensation(frm, sent);

	frappe.call({
		method: "hrms.hr.doctype.job_offer.job_offer.get_compensation_details",
		args: { offer: frm.doc },
		error: release,
		callback: function (r) {
			if (!r.message || compensation_signature(frm) !== sent) return release();

			apply_compensation(frm, r.message, was_empty).then(release);
		},
	});
}

function compensation_driver(frm) {
	if (!frm.doc.calculate_component_amount_from) return 0;

	return frm.doc.calculate_component_amount_from === "CTC" ? frm.doc.ctc : frm.doc.base;
}

function hold_compensation(frm, sent) {
	frm.__updating_compensation = true;
	frm.__compensation_pending = false;

	return () => {
		frm.__updating_compensation = false;
		if (!frm.__compensation_pending) return;

		frm.__compensation_pending = false;
		if (compensation_signature(frm) !== sent) update_compensation(frm);
	};
}

function apply_compensation(frm, details, was_empty) {
	return frm
		.set_value({ base: details.base, ctc: details.ctc, gross: details.gross })
		.then(() => {
			frm.clear_table("ctc_breakup");
			details.components.forEach((row) => frm.add_child("ctc_breakup", row));
			frm.refresh_field("ctc_breakup");

			if (was_empty && details.components.length) {
				frm.scroll_to_field("ctc_breakup", false);
			}

			if (details.ctc_adjusted) announce_ctc_adjustment(frm, details.ctc);
		});
}

function announce_ctc_adjustment(frm, ctc) {
	frappe.show_alert({
		message: __("CTC set to {0}, the closest this salary structure can produce.", [
			format_currency(ctc, frm.doc.currency),
		]),
		indicator: "orange",
	});
}

const bound_regional_inputs = new Set();

function bind_regional_inputs(frm) {
	const handlers = {};

	(frm.meta.fields || []).forEach((df) => {
		if (!df.is_custom_field || bound_regional_inputs.has(df.fieldname)) return;

		bound_regional_inputs.add(df.fieldname);
		handlers[df.fieldname] = (frm) => update_compensation(frm);
	});

	if (Object.keys(handlers).length) frappe.ui.form.on("Job Offer", handlers);
}

function set_per_cycle_label(frm) {
	if (!frm.doc.salary_structure || !frm.fields_dict.ctc_breakup) return;

	frappe.db
		.get_value("Salary Structure", frm.doc.salary_structure, "payroll_frequency")
		.then((r) => {
			const frequency = r.message && r.message.payroll_frequency;
			if (!frequency) return;

			frm.fields_dict.ctc_breakup.grid.update_docfield_property(
				"per_cycle",
				"label",
				__(frequency),
			);
		});
}

const COMPENSATION_INPUTS = [
	"calculate_component_amount_from",
	"base",
	"variable",
	"ctc",
	"company",
	"grade",
	"branch",
	"employment_type",
	"department",
	"designation",
	"date_of_joining",
	"offer_date",
];

function compensation_signature(frm) {
	const solved = frm.doc.calculate_component_amount_from === "CTC" ? "base" : "ctc";
	const fields = ["salary_structure"]
		.concat(COMPENSATION_INPUTS, Array.from(bound_regional_inputs))
		.filter((fieldname) => fieldname !== solved);

	return JSON.stringify(fields.map((fieldname) => frm.doc[fieldname] ?? null));
}

frappe.ui.form.on(
	"Job Offer",
	Object.fromEntries(
		COMPENSATION_INPUTS.map((fieldname) => [fieldname, (frm) => update_compensation(frm)]),
	),
);

function set_leave_allocations(frm) {
	if (!frm.doc.leave_policy) {
		frm.clear_table("leave_allocations");
		frm.refresh_field("leave_allocations");
		return;
	}

	frappe.call({
		method: "hrms.hr.doctype.job_offer.job_offer.get_leave_allocations",
		args: { leave_policy: frm.doc.leave_policy },
		callback: function (r) {
			frm.clear_table("leave_allocations");
			(r.message || []).forEach((row) => frm.add_child("leave_allocations", row));
			frm.refresh_field("leave_allocations");
		},
	});
}

function set_holiday_summary(frm) {
	if (!frm.doc.holiday_list) {
		frm.set_value({ weekly_off_days: "", total_public_holidays: 0 });
		return;
	}

	const holiday_list = frm.doc.holiday_list;
	frappe.call({
		method: "hrms.hr.doctype.job_offer.job_offer.get_holiday_summary",
		args: { holiday_list },
		callback: function (r) {
			if (r.message && frm.doc.holiday_list === holiday_list) frm.set_value(r.message);
		},
	});
}

function set_default_leave_and_holidays(frm) {
	if (!frm.is_new()) return;

	set_latest(frm, "holiday_list", "Holiday List");
	set_latest(frm, "leave_policy", "Leave Policy");
}

function set_latest(frm, fieldname, doctype) {
	if (frm.doc[fieldname]) return;

	frappe.db
		.get_list(doctype, { order_by: "creation desc", limit: 1, pluck: "name" })
		.then((names) => {
			if (names.length && !frm.doc[fieldname]) frm.set_value(fieldname, names[0]);
		});
}

function set_working_hours(frm) {
	if (!frm.doc.start_time || !frm.doc.end_time) return;
	const seconds = (time) => moment.duration(time).asSeconds();
	const day = 24 * 60 * 60;
	const worked = (((seconds(frm.doc.end_time) - seconds(frm.doc.start_time)) % day) + day) % day;
	frm.set_value("working_hours", flt(worked / 3600, 2));
}
