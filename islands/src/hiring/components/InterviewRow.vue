<script setup>
import { computed, ref } from "vue";
import { Badge, Button, Dropdown } from "frappe-ui";
import { __ } from "../../translate.js";
import {
	APPLICANT_API,
	call,
	confirm,
	frappe,
	hiring,
	short_date,
	time_label,
	toast,
	toast_with_undo,
} from "../utils.js";

const props = defineProps({
	interview: { type: Object, required: true },
	applicant: { type: Object, required: true },
});
const emit = defineEmits(["changed", "reject"]);

const RESULTS = ["Cleared", "Rejected"];
const DRAFT_STATUSES = ["Pending", "Under Review", "Cleared", "Rejected", "Cancelled"];
const busy = ref(false);

const label = (status) => hiring().get_interview_status_label(status);
const badge = computed(() => hiring().get_interview_badge(props.interview));

const subtitle = computed(() => {
	const i = props.interview;
	const parts = [short_date(i.scheduled_on), time_label(i.from_time)];
	if (i.interviewer_count) {
		parts.push(__("{0} of {1} feedback in", [i.feedback_count, i.interviewer_count]));
	}
	if (i.average_rating) parts.push(`★ ${i.average_rating}`);
	return parts.filter(Boolean).join(" · ");
});

function message(status) {
	const type = props.interview.interview_type;
	return {
		Cleared: __("{0} marked cleared", [type]),
		Rejected: __("{0} marked rejected", [type]),
		Cancelled: __("{0} cancelled", [type]),
		"Under Review": __("{0} moved back to under review", [type]),
		Pending: __("{0} moved back to pending", [type]),
	}[status];
}

async function guarded(action) {
	if (busy.value) return;
	busy.value = true;
	try {
		await action();
	} finally {
		busy.value = false;
	}
}

async function set_status(status) {
	const { previous_status } = await call(`${APPLICANT_API}.set_interview_result`, {
		interview: props.interview.name,
		status,
	});
	toast_with_undo(
		message(status),
		() =>
			call(`${APPLICANT_API}.set_interview_result`, {
				interview: props.interview.name,
				status: previous_status,
			}),
		() => emit("changed"),
	);
	emit("changed");
	if (status === "Rejected" && props.applicant.status !== "Rejected") offer_to_reject();
}

async function submit(status) {
	const is_cleared = status === "Cleared";
	const type = props.interview.interview_type;
	const ok = await confirm({
		title: is_cleared
			? __("Mark {0} as cleared?", [type])
			: __("Mark {0} as rejected?", [type]),
		message: __(
			"This submits the interview. You can still switch between cleared and rejected later.",
		),
		primary: is_cleared ? __("Mark cleared") : __("Mark rejected"),
		theme: is_cleared ? "gray" : "red",
	});
	if (!ok) return;
	const result = await call(`${APPLICANT_API}.submit_interview`, {
		interview: props.interview.name,
		status,
	});
	toast(message(status));
	emit("changed");
	if (result.reject_applicant) offer_to_reject();
}

async function offer_to_reject() {
	const ok = await confirm({
		title: __("Also reject {0}?", [props.applicant.applicant_name]),
		message: __("The interview was marked rejected."),
		primary: __("Reject applicant"),
		theme: "red",
	});
	if (ok) emit("reject");
}

// a panel member who has not given feedback can, from the interview date on, as on the form
const can_give_feedback = computed(() => {
	const i = props.interview;
	const user = frappe().session.user;
	return (
		i.docstatus === 0 &&
		i.panel.some((member) => member.user === user) &&
		!i.feedback_from.includes(user) &&
		i.scheduled_on <= frappe().datetime.get_today()
	);
});

async function open_feedback() {
	const skills = await call(
		"hrms.hr.doctype.interview.interview.get_expected_skill_set",
		{ interview_type: props.interview.interview_type },
		"GET",
	);
	await frappe().require("interview.bundle.js");
	window.hrms.open_interview_feedback({
		interview: {
			name: props.interview.name,
			job_applicant: props.applicant.name,
			applicant_name: props.applicant.applicant_name,
			interview_type: props.interview.interview_type,
			designation: props.applicant.designation,
			scheduled_on: props.interview.scheduled_on,
		},
		skills,
		on_submitted: () => emit("changed"),
	});
}

// once the applicant is past interviewing, the rounds are history: shown, not changed
const is_settled = computed(() =>
	["Offered", "Hired", "Rejected"].includes(props.applicant.status),
);

const options = computed(() => {
	const i = props.interview;
	if (is_settled.value) return null;
	if (i.docstatus === 1 && RESULTS.includes(i.status)) {
		return RESULTS.map((status) => ({
			label: label(status),
			icon: status === i.status ? "lucide-check" : null,
			onClick: () => status !== i.status && guarded(() => set_status(status)),
		}));
	}
	if (i.docstatus !== 0) return null;
	// a result is decided on feedback, so Cleared and Rejected wait until someone has given it
	const needs_feedback = !i.feedback_count;
	const items = DRAFT_STATUSES.map((status) => {
		const is_result = RESULTS.includes(status);
		return {
			label:
				is_result && needs_feedback
					? __("{0} (needs feedback)", [label(status)])
					: label(status),
			icon: status === i.status ? "lucide-check" : null,
			disabled: is_result && needs_feedback,
			onClick: () => {
				if (is_result) return guarded(() => submit(status));
				if (status !== i.status) return guarded(() => set_status(status));
			},
		};
	});
	if (can_give_feedback.value) {
		items.unshift({
			label: __("Add your feedback"),
			icon: "lucide-message-square-plus",
			onClick: open_feedback,
		});
	}
	const is_upcoming = i.scheduled_on >= frappe().datetime.get_today();
	if (i.status === "Pending" && is_upcoming) {
		items.push({
			label: __("Reschedule"),
			icon: "lucide-calendar-clock",
			onClick: () =>
				window.hrms.reschedule_interview({
					interview: i,
					on_rescheduled: () => emit("changed"),
				}),
		});
	}
	return items;
});
</script>

<template>
	<div class="flex items-center gap-3 px-4 py-3">
		<button
			class="min-w-0 flex-1 text-left"
			@click="frappe().set_route('Form', 'Interview', interview.name)"
		>
			<div class="truncate font-medium text-ink-gray-8 hover:underline">
				{{ interview.interview_type }}
			</div>
			<div class="mt-0.5 truncate text-xs text-ink-gray-5">{{ subtitle }}</div>
		</button>
		<Dropdown v-if="options" :options="options" align="end">
			<Button
				size="xs"
				:label="badge.label"
				icon-right="lucide-chevron-down"
				:loading="busy"
				:aria-label="__('{0} status: {1}', [interview.interview_type, badge.label])"
			/>
		</Dropdown>
		<Badge v-else :label="badge.label" :theme="badge.theme" />
	</div>
</template>
