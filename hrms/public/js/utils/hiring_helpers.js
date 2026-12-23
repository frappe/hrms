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

/** Status colours, shared by the applicant form pill and the applicant list. */
hrms.hiring.STATUS_THEMES = {
	Applied: "gray",
	Shortlisted: "blue",
	Interviewing: "amber",
	Offered: "purple",
	Hired: "green",
	Rejected: "red",
};

/** The status badge `{label, theme}` of an applicant; an applicant on hold reads "On hold". */
hrms.hiring.get_status_badge = ({ status, on_hold }) =>
	on_hold
		? { label: __("On hold"), theme: "gray" }
		: { label: __(status), theme: hrms.hiring.STATUS_THEMES[status] || "gray" };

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

hrms.hiring.OFFER_BADGE_THEMES = {
	"Ready to Send": "blue",
	"Awaiting Response": "amber",
	Accepted: "green",
	Rejected: "red",
};

/** The badge `{label, theme}` of a job offer status; a stored "Rejected" reads "Declined", as the candidate declined. */
hrms.hiring.get_offer_badge = (status) => {
	const labels = {
		"Ready to Send": __("Ready to send"),
		"Awaiting Response": __("Sent"),
		Rejected: __("Declined"),
	};
	return { label: labels[status] || __(status), theme: hrms.hiring.OFFER_BADGE_THEMES[status] };
};

hrms.hiring.CLOSING_SOON_DAYS = 7;

/** "Closes today", "Closes tomorrow" or "Closes in 3 days", for an opening closing `days` from today. */
hrms.hiring.get_closing_label = (days) => {
	if (days === 0) return __("Closes today");
	if (days === 1) return __("Closes tomorrow");
	return __("Closes in {0} days", [days]);
};

/** The Hiring page route of an opening, at a status and an applicant when given; the URL spells the status lowercase. */
hrms.hiring.get_pipeline_route = (opening, status, applicant) =>
	["hiring", opening, status?.toLowerCase(), applicant].filter(Boolean);

/**
 * An applicant's resume: the attached file, else the link, with https:// added when it was typed
 * without one. `is_pdf` and `is_image` say whether it can be previewed. Null without a resume.
 */
hrms.hiring.get_resume = (doc) => {
	const link = doc.resume_link?.trim();
	// an attachment is a file URL: a site path or http(s), never a script URL
	const file = /^(\/|https?:\/\/)/i.test(doc.resume_attachment || "") && doc.resume_attachment;
	const url = file || (link && (/^https?:\/\//i.test(link) ? link : `https://${link}`));
	if (!url) return null;
	const path = url.split(/[?#]/)[0].toLowerCase();
	return {
		url,
		is_pdf: path.endsWith(".pdf"),
		is_image: /\.(png|jpe?g|webp|gif)$/.test(path),
	};
};

/** The browser's PDF viewer for `url`, fitted to the width, without its toolbar and thumbnails. */
hrms.hiring.get_pdf_viewer_url = (url) => `${url}#toolbar=0&navpanes=0&view=FitH`;
