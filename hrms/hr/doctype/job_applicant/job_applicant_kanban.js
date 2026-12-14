frappe.provide("frappe.kanban_v2.settings");

// only these statuses are a plain save: they take several cards at once, and new applicants can start in them
const PLAIN_STATUSES = ["Applied", "Shortlisted"];

frappe.kanban_v2.settings["Job Applicant"] = {
	boards: {
		"Hiring Pipeline": {
			callbacks: { onBeforeCardMove: before_hiring_move, onAddCard: add_applicant },
			renderCard: render_applicant_card,
		},
	},
};

// a step that did the move itself (scheduled, offered, rejected) saved the applicant, and the board
// moves the card from that save's realtime update, so the drag itself is cancelled
async function before_hiring_move(move) {
	if (move.cardIds.length > 1) {
		if (PLAIN_STATUSES.includes(move.toColumn)) return true;
		frappe.msgprint(__("Move one applicant at a time to {0}", [__(move.toColumn)]));
		return false;
	}
	const { message } = await frappe.db.get_value("Job Applicant", move.cardId, [
		"applicant_name",
		"designation",
	]);
	const applicant = {
		name: move.cardId,
		applicant_name: message?.applicant_name || move.cardId,
		designation: message?.designation,
	};
	const outcome = await hrms.hiring
		.move_to_status(applicant, move.toColumn)
		.catch(() => "cancel");
	return outcome === "move";
}

// Interviewing, Offered and Hired follow interviews and offers, so an applicant added there starts in
// Applied; the board's filters, such as the job opening, carry over as on any column
function add_applicant(column) {
	const values = { status: PLAIN_STATUSES.includes(column) ? column : "Applied" };
	for (const [field, value] of cur_list?.get_search_params?.() || []) {
		if (!field.includes(".") && !value.startsWith("[")) values[field] = value;
	}
	if (values.status !== column) {
		frappe.show_alert({
			message: __("New applicants start in Applied. Schedule an interview to move them on."),
			indicator: "blue",
		});
	}
	frappe.new_doc("Job Applicant", values);
}

// the board's own card, minus the expected salary when the applicant gave none (it would read "₹ 0")
function render_applicant_card(card, el, ctx, page) {
	const fields = page.card_field_list;
	if (!flt(card.lower_range)) page.card_field_list = fields.filter((f) => f !== "lower_range");
	try {
		page.render_card(card, el);
	} finally {
		page.card_field_list = fields;
	}
}
