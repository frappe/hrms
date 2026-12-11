frappe.provide("hrms.hiring");

const TEMPLATE_API = "frappe.email.doctype.email_template.email_template.get_email_template";

hrms.hiring.html_to_text = (html) => {
	const spaced = (html || "").replace(/<(br|\/p|\/div|\/li|\/h\d)\s*\/?>/gi, "\n");
	return frappe.utils
		.html2text(spaced)
		.replace(/\n{3,}/g, "\n\n")
		.trim();
};

hrms.hiring.get_first_name = (applicant_name) => (applicant_name || "").trim().split(/\s+/)[0];

/** Renders an email template for the applicant `{name, email_sender}`; resolves {subject, text}. */
hrms.hiring.render_template = async (template_name, { name, email_sender }) => {
	const doc = await frappe.db.get_doc("Job Applicant", name);
	const { subject, message } = await frappe.xcall(TEMPLATE_API, {
		template_name,
		doc,
		sender: email_sender,
	});
	return { subject, text: hrms.hiring.html_to_text(message) };
};

/**
 * A small confirm dialog with an HTML `body` (escape record text in it and in `title`).
 * `on_confirm` may return a promise; the dialog closes once it resolves and stays open if it fails.
 */
hrms.hiring.open_confirm_dialog = ({
	title,
	body,
	primary_label,
	theme,
	secondary_label,
	on_confirm,
}) => {
	const dialog = new frappe.ui.Dialog({
		title,
		fields: [{ fieldname: "body", fieldtype: "HTML", options: body }],
		primary_action_label: primary_label,
		primary_action: async () => {
			dialog.disable_primary_action();
			try {
				await on_confirm();
				dialog.hide();
			} catch (error) {
				dialog.enable_primary_action();
				throw error;
			}
		},
		secondary_action_label: secondary_label || __("Cancel"),
		secondary_action: () => dialog.hide(),
	});
	frappe.ui.button.dress(dialog.get_primary_btn(), {
		label: primary_label,
		variant: "solid",
		theme: theme || "gray",
	});
	dialog.show();
	return dialog;
};

/** Read-only stars for a rating out of 5, in half steps, drawn by the desk Rating formatter. */
hrms.hiring.rating_html = (value, { size } = {}) => {
	const rating = Math.max(0, Math.min(5, Number(value) || 0));
	const label = frappe.utils.escape_html(__("{0} out of {1}", [flt(rating, 1), 5]));
	const size_attr = size ? ` data-size="${size}"` : "";
	return `<span class="hiring-rating"${size_attr} role="img" aria-label="${label}">${frappe.form.formatters.Rating(
		rating / 5,
		{},
	)}</span>`;
};

/**
 * Rows of `{title, subtitle, href, badge: {label, theme}, controls}` in a box, or without one
 * when `flat`. Title and subtitle are escaped. `controls` is markup the caller builds.
 */
hrms.hiring.rows_html = (items, { flat = false } = {}) => {
	const escape = frappe.utils.escape_html;
	const rows = items.map(({ title, subtitle, href, badge, controls }) => {
		const tag = href ? "a" : "div";
		const link = href ? ` href="${escape(href)}"` : "";
		const sub = subtitle
			? `<span class="hiring-rows__subtitle">${escape(subtitle)}</span>`
			: "";
		const badge_html = badge
			? frappe.ui.badge.html({ ...badge, css_class: "hiring-rows__badge" })
			: "";
		const controls_html = controls
			? `<span class="hiring-rows__controls">${controls}</span>`
			: "";
		return `<${tag} class="hiring-rows__row"${link}>
			<span class="hiring-rows__text">
				<span class="hiring-rows__title">${escape(title)}</span>${sub}
			</span>${badge_html}${controls_html}
		</${tag}>`;
	});
	return `<div class="hiring-rows"${flat ? ' data-variant="flat"' : ""}>${rows.join("")}</div>`;
};

/** Stage colours, shared by the applicant form pill and the applicant list. */
hrms.hiring.STAGE_THEMES = {
	Applied: "gray",
	Shortlisted: "blue",
	Interviewing: "amber",
	Offered: "purple",
	Hired: "green",
	Rejected: "red",
};

/** The stage badge `{label, theme}` of an applicant; an applicant on hold reads "On hold". */
hrms.hiring.get_stage_badge = ({ stage, status }) =>
	status === "Hold"
		? { label: __("On hold"), theme: "gray" }
		: { label: __(stage), theme: hrms.hiring.STAGE_THEMES[stage] || "gray" };

hrms.hiring.INTERVIEW_BADGE_THEMES = {
	Pending: "gray",
	"Under Review": "amber",
	Cleared: "green",
	Rejected: "red",
	Cancelled: "gray",
};

hrms.hiring.get_interview_status_label = (status) =>
	status === "Under Review" ? __("Under review") : __(status);

/** The badge `{label, theme}` of an interview; feedback that all rejects reads as "Not cleared" while the status is still open. */
hrms.hiring.get_interview_badge = ({ status, is_not_cleared }) => {
	if (is_not_cleared && ["Pending", "Under Review"].includes(status)) {
		return { label: __("Not cleared"), theme: "red" };
	}
	return {
		label: hrms.hiring.get_interview_status_label(status),
		theme: hrms.hiring.INTERVIEW_BADGE_THEMES[status],
	};
};
