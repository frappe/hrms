// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt

// For license information, please see license.txt

// for communication
cur_frm.email_field = "email_id";

frappe.ui.form.on("Job Applicant", {
	setup: function (frm) {
		frm.make_methods = {
			Employee: () =>
				frappe.model.open_mapped_doc({
					method: "hrms.hr.doctype.job_applicant.job_applicant.make_employee",
					frm: frm,
				}),
		};
	},

	refresh: function (frm) {
		frm.set_query("job_title", function () {
			return {
				filters: {
					status: "Open",
				},
			};
		});
		frm.events.remember_status(frm);
		frm.events.add_hold_menu_item(frm);
		frm.events.show_indicator(frm);
		frm.events.show_resume(frm);
		frm.events.create_custom_buttons(frm);
		frm.events.get_interview_for_dashboard(frm);
		frm.events.show_status_headline(frm);

		if (!frm.toolbar.page.wrapper.find(".prev-doc").length) {
			frm.toolbar.make_navigation();
		}
	},

	// one control moves the applicant: the same rule as dropping the card on the Hiring Pipeline board
	status: async function (frm) {
		const to = frm.doc.status;
		const from = frm.status_previous;
		if (!to || to === from) return;

		const is_plain_move = ["Applied", "Shortlisted"].includes(to);
		if (frm.doc.__islocal) {
			if (is_plain_move) return (frm.status_previous = to);
			frm.events.revert_status(frm, from, false);
			return frappe.msgprint(__("Save the applicant first."));
		}
		if (is_plain_move) return (frm.status_previous = to);

		const has_other_edits = frm.events.has_unsaved_edits(frm);
		frm.events.revert_status(frm, from, has_other_edits);
		if (
			has_other_edits &&
			!(await frm.save().then(
				() => true,
				() => false,
			))
		)
			return;

		// a failed step has already shown its error; the status stays where it was
		const result = await hrms.hiring
			.move_to_status(frm.events.get_applicant(frm), to, { on_undo: () => frm.reload_doc() })
			.catch(() => "cancel");
		if (result === "done") return frm.reload_doc();
		if (result === "move") frm.set_value("status", to).then(() => (frm.status_previous = to));
	},

	// puts the status back without a change event; the form is clean again unless it had other edits
	revert_status: function (frm, status, is_dirty) {
		frm.doc.status = status;
		frm.refresh_field("status");
		if (is_dirty) return;
		frm.doc.__unsaved = 0;
		frm.toolbar.refresh();
		frm.events.show_indicator(frm);
	},

	remember_status: function (frm) {
		frm.status_previous = frm.saved_status = frm.doc.status;
		frm.saved_values = frm.events.get_plain_values(frm);
	},

	get_plain_values: function (frm) {
		return Object.fromEntries(
			Object.entries(frm.doc).filter(
				([key, value]) =>
					!key.startsWith("__") &&
					key !== "status" &&
					(value === null || typeof value !== "object"),
			),
		);
	},

	// edits besides the status being picked now, including an earlier plain status change
	has_unsaved_edits: function (frm) {
		if (frm.status_previous !== frm.saved_status) return true;
		const values = frm.events.get_plain_values(frm);
		return Object.keys(values).some(
			(key) => (values[key] ?? "") !== (frm.saved_values[key] ?? ""),
		);
	},

	add_hold_menu_item: function (frm) {
		const can_hold = !["Rejected", "Hired"].includes(frm.doc.status);
		const is_on_hold = Boolean(frm.doc.on_hold);
		if (frm.doc.__islocal || !frm.perm[0]?.write || !(can_hold || is_on_hold)) return;
		frm.page.add_menu_item(is_on_hold ? __("Resume") : __("Put on hold"), async () => {
			await frm.call(is_on_hold ? "resume" : "put_on_hold");
			frm.reload_doc();
		});
	},

	// the pill is the status, in the same colours as the applicant list
	show_indicator: function (frm) {
		if (frm.is_dirty() || frm.doc.__islocal || !frm.doc.status) return;
		const { label, theme } = hrms.hiring.get_status_badge(frm.doc);
		frm.page.set_indicator(label, theme);
	},

	show_resume: function (frm) {
		frm.toggle_display("resume_preview_html", false);
		frm.toggle_display("open_resume_button", false);
		if (frm.doc.resume_link) {
			const src_url = frappe.utils.escape_html(frm.doc.resume_link);
			if (src_url.endsWith(".pdf")) {
				frm.toggle_display("resume_preview_html", true);
				frm.events.show_pdf_preview(frm, src_url);
			} else {
				frm.toggle_display("open_resume_button", true);
			}
		}
	},
	show_pdf_preview: function (frm, src_url) {
		let $preview = $(`<div class="img_preview" style="padding-bottom:12px;">
			<object style="background:#323639;" width="100%">
				<embed
				style="background:#323639;"
				width="100%"
				height="1000px"
				src="${src_url}" type="application/pdf"
				>
			</object>
			</div>`);
		frm.get_field("resume_preview_html").$wrapper.html($preview);
	},
	open_resume_button: function (frm) {
		window.open(frm.doc.resume_link, "_blank", "noopener");
	},
	create_custom_buttons: function (frm) {
		if (frm.doc.__islocal) return;

		const status = frm.doc.status;
		if (status === "Applied")
			frm.events.add_status_button(frm, __("Shortlist"), "Shortlisted");
		// an offered applicant moves on through the offer: declining it rejects them, cancelling it brings them back
		if (!["Offered", "Rejected", "Hired"].includes(status)) {
			frm.events.add_status_button(frm, __("Reject"), "Rejected");
			frm.events.add_status_button(frm, __("Schedule Interview"), "Interviewing");
		}

		const onload = frm.doc.__onload || {};
		if (onload.employee) {
			frm.add_custom_button(__("View Employee"), function () {
				frappe.set_route("Form", "Employee", onload.employee);
			});
		}

		if (onload.job_offer) {
			$('[data-doctype="Employee Onboarding"]').find("button").show();
			$('[data-doctype="Job Offer"]').find("button").hide();
			frm.add_custom_button(__("View Job Offer"), function () {
				frappe.set_route("Form", "Job Offer", onload.job_offer);
			});
		} else if (["Shortlisted", "Interviewing"].includes(status)) {
			$('[data-doctype="Employee Onboarding"]').find("button").hide();
			$('[data-doctype="Job Offer"]').find("button").show();
			frm.events.add_status_button(frm, __("Create Job Offer"), "Offered");
		}
	},

	// the buttons move the applicant the same way the Status field and the Hiring Pipeline board do.
	// The move is not returned: the page would show the button busy until a dialog it opens closes.
	add_status_button: function (frm, label, status) {
		frm.add_custom_button(label, () => {
			frm.events.move_to_status(frm, status);
		});
	},

	move_to_status: async function (frm, to) {
		if (
			frm.is_dirty() &&
			!(await frm.save().then(
				() => true,
				() => false,
			))
		)
			return;
		const result = await hrms.hiring
			.move_to_status(frm.events.get_applicant(frm), to, { on_undo: () => frm.reload_doc() })
			.catch(() => "cancel");
		if (result === "done") return frm.reload_doc();
		if (result !== "move") return;
		await frm.set_value("status", to);
		return frm.save();
	},

	get_applicant: function (frm) {
		return {
			name: frm.doc.name,
			applicant_name: frm.doc.applicant_name,
			designation: frm.doc.designation,
		};
	},

	show_status_headline: function (frm) {
		if (frm.doc.__islocal || !frm.doc.job_title) return;

		frappe.call({
			method: "hrms.hr.doctype.job_applicant.job_applicant.get_applicant_status",
			type: "GET",
			args: { job_applicant: frm.doc.name },
			silent: true,
			callback: (r) => {
				const data = r.message;
				if (!data || !data.status) return;

				const parts = [];
				if (data.fact) parts.push(frappe.utils.escape_html(data.fact));
				const route = hrms.hiring.get_pipeline_route(
					frm.doc.job_title,
					data.stage,
					frm.doc.name,
				);
				const href = frappe.router.make_url(route);
				parts.push(`<a href="${href}">${__("View in hiring pipeline")}</a>`);
				// the form can refresh twice before either call returns; keep one headline
				frm.status_headline?.remove();
				frm.status_headline = parts.length
					? frm.dashboard.set_headline(parts.join(" · "))
					: null;
			},
			error: () => {},
		});
	},

	get_interview_for_dashboard: function (frm) {
		frm.toggle_display("interview_summary_section", false);
		if (frm.doc.__islocal) return;

		frappe.call({
			method: "hrms.hr.doctype.job_applicant.job_applicant.get_interview_details",
			args: {
				job_applicant: frm.doc.name,
			},
			callback: function (r) {
				if (r.message) {
					frm.events.make_dashboard(frm, r.message);
				}
			},
		});
	},

	make_dashboard: function (frm, interviews) {
		const can_open = frappe.model.can_read("Interview");
		const items = interviews.map((interview) => ({
			title: interview.interview_type,
			subtitle: hrms.format_interview_time(interview.scheduled_on, interview.from_time),
			href: can_open ? frappe.utils.get_form_link("Interview", interview.name) : undefined,
			controls: [
				interview.average_rating > 0
					? hrms.hiring.rating_html(interview.average_rating, { size: "xs" })
					: "",
				frappe.ui.badge.html(hrms.hiring.get_interview_badge(interview)),
			].join(""),
		}));
		frm.fields_dict.interview_summary_html.$wrapper
			.addClass("mb-4")
			.empty()
			.append(hrms.hiring.rows_html(items));
		frm.toggle_display("interview_summary_section", true);
	},
});
