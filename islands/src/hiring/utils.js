import { useMediaQuery } from "@vueuse/core";
import { __ } from "../translate.js";

export const API = "hrms.hr.page.hiring.hiring";
export const APPLICANT_API = "hrms.hr.page.hiring.applicant";
export const OVERVIEW_API = "hrms.hr.page.hiring.overview";

export const STATUSES = ["Applied", "Shortlisted", "Interviewing", "Offered", "Hired", "Rejected"];
export const PAGE_LENGTH = 50;
// matches the 30 second delay before a rejection email goes
const UNDO_MS = 30 * 1000;

export const frappe = () => window.frappe;
// the badge and label helpers the desk forms use too (hrms/public/js/utils/hiring_helpers.js)
export const hiring = () => window.hrms.hiring;

export function status_from_slug(slug) {
	return STATUSES.find((status) => status.toLowerCase() === slug) || null;
}

/** The router keeps the query string, so the List or Board choice is dropped before moving to
 * another opening or back to the openings: each page opens on its list. */
function clear_view() {
	delete frappe().route_options?.view;
	const url = new URL(window.location.href);
	if (!url.searchParams.has("view")) return;
	url.searchParams.delete("view");
	history.replaceState(history.state, "", url);
}

export function go_to(opening, status, applicant) {
	if (opening !== frappe().get_route()[1]) clear_view();
	frappe().set_route(hiring().get_pipeline_route(opening, status, applicant));
}

export function go_to_openings() {
	clear_view();
	frappe().set_route("hiring");
}

/** Keeps the List or Board choice in the URL, so a reload or Back keeps it. */
export function keep_view(view) {
	const url = new URL(window.location.href);
	if (view === "board") url.searchParams.set("view", "board");
	else url.searchParams.delete("view");
	history.replaceState(history.state, "", url);
	// the router builds the next URL's query from route_options, not from the address bar
	const options = (frappe().route_options ||= {});
	if (view === "board") options.view = "board";
	else delete options.view;
}

/** Below 768px, where desk calls a screen mobile and the page shows the list or the applicant, not both. */
export const is_phone = useMediaQuery("(max-width: 767px)");

/** List / Board; icons only when `compact`, with the label kept for screen readers. */
export const get_view_options = (compact = false) => [
	{ value: "list", label: __("List"), [compact ? "icon" : "iconLeft"]: "lucide-list" },
	{
		value: "board",
		label: __("Board"),
		[compact ? "icon" : "iconLeft"]: "lucide-square-kanban",
	},
];

export function ago(datetime) {
	if (!datetime) return "";
	const short = frappe().datetime.prettyDate(datetime, true);
	if (!short) return "";
	return short === __("now") ? short : __("{0} ago", [short.replace(/\s/g, "")]);
}

export function short_date(date) {
	return date ? window.moment(date).format("D MMM") : "";
}

export function time_label(time) {
	return time ? window.moment(time, "HH:mm:ss").format("h:mm A") : "";
}

export function call(method, args, type = "POST") {
	return frappe().xcall(method, args, type);
}

/** A toast with Undo; the undo runs, then `after` refreshes what it changed. */
export function toast_with_undo(message, undo, after) {
	const toast = frappe().ui.toast({
		message,
		duration: UNDO_MS,
		action: {
			label: __("Undo"),
			onclick: async () => {
				toast.dismiss();
				await undo();
				after?.();
			},
		},
	});
	return toast;
}

export function toast(message) {
	frappe().ui.toast({ message });
}

export function confirm({ title, message, primary, theme = "gray" }) {
	return new Promise((resolve) => {
		const dialog = hiring().open_confirm_dialog({
			title: frappe().utils.escape_html(title),
			body: `<p>${frappe().utils.escape_html(message)}</p>`,
			primary_label: primary,
			theme,
			on_confirm: () => resolve(true),
		});
		const hide = dialog.onhide;
		dialog.onhide = () => {
			hide?.();
			resolve(false);
		};
	});
}
