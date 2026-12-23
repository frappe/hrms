<script setup>
import { computed, onMounted, ref } from "vue";
import { Avatar, Badge, Button, Dropdown, LoadingIndicator, Rating } from "frappe-ui";
import { CommentComposer, compactToolbar } from "@framework/ui";
import { __ } from "../../translate.js";
import ApplicantActivity from "./ApplicantActivity.vue";
import InterviewRow from "./InterviewRow.vue";
import ResumePreview from "./ResumePreview.vue";
import {
	APPLICANT_API,
	ago,
	call,
	frappe,
	go_to,
	hiring,
	is_phone,
	toast,
	toast_with_undo,
} from "../utils.js";

const props = defineProps({
	name: { type: String, required: true },
	opening: { type: Object, required: true },
});
const emit = defineEmits(["changed"]);

const data = ref(null);
const busy = ref(null);
const comment = ref("");
const posting_comment = ref(false);

const feed = ref(null);
const COMMUNICATION = ["email", "comment"];
// the applicant's timeline, with the emails and comments of their interviews and offer
const feed_docs = computed(() => {
	const d = data.value;
	if (!d) return [];
	return [
		{ doctype: "Job Applicant", name: d.name },
		...d.interviews.map((row) => ({
			doctype: "Interview",
			name: row.name,
			types: COMMUNICATION,
		})),
		...(d.offer ? [{ doctype: "Job Offer", name: d.offer.name, types: COMMUNICATION }] : []),
	];
});
const feed_key = computed(() => feed_docs.value.map((doc) => doc.name).join("|"));

async function load() {
	data.value = await call(
		`${APPLICANT_API}.get_applicant`,
		{ job_applicant: props.name },
		"GET",
	);
}
onMounted(load);

async function changed() {
	await load();
	emit("changed");
}

/** A server call runs busy (see `run`); an action that opens a dialog runs at once. */
function act(action) {
	return action.loads ? run(action.id, action.onClick) : action.onClick();
}

/** Runs an action with its button busy, so a second click can't run it twice. */
async function run(id, action) {
	if (busy.value) return;
	busy.value = id;
	try {
		await action();
	} finally {
		busy.value = null;
	}
}

const applicant = computed(() => ({
	name: data.value.name,
	applicant_name: data.value.applicant_name,
	designation: data.value.designation || props.opening.designation,
	company: props.opening.company,
}));

// --- the next step ---

async function shortlist() {
	const { previous_status } = await call(`${APPLICANT_API}.shortlist_applicant`, {
		job_applicant: props.name,
	});
	toast_with_undo(
		__("{0} shortlisted", [data.value.applicant_name]),
		() =>
			call(`${APPLICANT_API}.undo_shortlist_applicant`, {
				job_applicant: props.name,
				previous_status,
			}),
		() => emit("changed"),
	);
	emit("changed");
}

async function reject() {
	const rejection = await hiring().reject({ ...applicant.value, reject_details: data.value });
	if (!rejection) return;
	hiring().show_reject_toast({
		applicant: applicant.value,
		rejection,
		on_undo: () => emit("changed"),
	});
	emit("changed");
}

async function schedule() {
	if (await hiring().schedule_interview(applicant.value)) changed();
}

async function create_offer() {
	if (await hiring().create_offer(applicant.value)) changed();
}

async function move_back() {
	const { status } = await call(`${APPLICANT_API}.move_back_applicant`, {
		job_applicant: props.name,
	});
	toast(__("{0} moved back to {1}", [data.value.applicant_name, __(status)]));
	emit("changed");
	go_to(props.opening.name, status, props.name);
}

async function set_offer_answer(status) {
	const offer = data.value.offer;
	const method = "hrms.hr.doctype.job_offer.job_offer.set_offer_answer";
	const previous = await call(method, { job_offer: offer.name, status });
	const messages = {
		Accepted: __("Offer marked accepted. {0} moved to Hired.", [data.value.applicant_name]),
		Rejected: __("Offer marked declined. {0} moved to Rejected.", [data.value.applicant_name]),
		"Awaiting Response": __("Offer marked sent"),
		"Ready to Send": __("Offer moved back to ready to send"),
	};
	toast_with_undo(
		messages[status],
		() =>
			call(method, {
				job_offer: offer.name,
				status: previous.previous_status,
				applicant_status: previous.previous_applicant_status,
				closed_interviews: previous.closed_interviews,
			}),
		changed,
	);
	changed();
}

async function remind_interviewers() {
	const interview = data.value.interviews.find(
		(row) => row.name === data.value.current_interview,
	);
	if (!interview) return;
	const waiting = interview.panel.filter(
		(member) => !interview.feedback_from.includes(member.user),
	);
	const doc = await frappe().db.get_doc("Interview", interview.name);
	const link = `${window.location.origin}/desk/interview/${encodeURIComponent(interview.name)}`;
	const escape = frappe().utils.escape_html;
	new (frappe().views.CommunicationComposer)({
		doc,
		recipients: waiting.map((member) => member.user).join(", "),
		subject: __("Feedback reminder: {0} with {1}", [
			interview.interview_type,
			data.value.applicant_name,
		]),
		message: [
			__("Hi,"),
			"",
			escape(
				__("Could you submit your feedback for the {0} with {1} on {2}?", [
					interview.interview_type,
					data.value.applicant_name,
					frappe().datetime.str_to_user(interview.scheduled_on),
				]),
			),
			"",
			`<a href="${escape(link)}">${escape(interview.name)}</a>`,
		].join("<br>"),
	});
}

/**
 * The buttons in the header: the main next step last, as the solid one. `loads` marks a server
 * call, shown busy until it returns; the rest open a dialog, which has its own busy state.
 */
const actions = computed(() => {
	const d = data.value;
	if (!d) return [];
	const reject_button = { id: "reject", label: __("Reject"), theme: "red", onClick: reject };
	const shortlist_button = {
		id: "shortlist",
		label: __("Shortlist"),
		variant: "solid",
		loads: true,
		onClick: shortlist,
	};
	const schedule_button = (variant = "solid") => ({
		id: "schedule",
		label: __("Schedule interview"),
		variant,
		onClick: schedule,
	});
	const offer_button = {
		id: "offer",
		label: __("Create offer"),
		variant: "solid",
		onClick: create_offer,
	};
	const remind_button = {
		id: "remind",
		label: __("Remind interviewers"),
		variant: "solid",
		onClick: remind_interviewers,
	};
	const by_group = {
		cleared: [reject_button, offer_button],
		not_cleared: [schedule_button("subtle"), { ...reject_button, variant: "solid" }],
		feedback_due: [reject_button, remind_button],
		scheduled: [reject_button],
		no_panel: [reject_button],
	};
	if (d.status === "Applied") return [reject_button, shortlist_button];
	if (d.status === "Shortlisted") return [reject_button, schedule_button()];
	if (d.status === "Interviewing")
		return by_group[d.interview_group] || [reject_button, schedule_button()];
	if (d.status === "Offered") return offer_actions(d.offer);
	if (d.status === "Hired") return onboarding_actions(d);
	return [];
});

function offer_actions(offer) {
	if (!offer) return [];
	const is_answerable =
		offer.docstatus === 1 && ["Ready to Send", "Awaiting Response"].includes(offer.status);
	if (!is_answerable) {
		return [
			{
				id: "open_offer",
				label: __("Open offer"),
				variant: "solid",
				onClick: () => frappe().set_route("Form", "Job Offer", offer.name),
			},
		];
	}
	return [
		{
			id: "declined",
			label: __("Mark declined"),
			loads: true,
			onClick: () => set_offer_answer("Rejected"),
		},
		{
			id: "accepted",
			label: __("Mark accepted"),
			loads: true,
			variant: "solid",
			onClick: () => set_offer_answer("Accepted"),
		},
	];
}

function onboarding_actions(d) {
	if (d.onboarding) {
		return [
			{
				id: "onboarding",
				label: __("View onboarding"),
				onClick: () => frappe().set_route("Form", "Employee Onboarding", d.onboarding),
			},
		];
	}
	const offer = d.offer;
	if (!offer || offer.status !== "Accepted" || offer.docstatus !== 1) return [];
	return [
		{
			id: "onboard",
			label: __("Start onboarding"),
			variant: "solid",
			onClick: () => frappe().new_doc("Employee Onboarding", { job_offer: offer.name }),
		},
	];
}

const more_options = computed(() => {
	const d = data.value;
	if (!d) return [];
	const options = [
		{
			label: __("Open profile"),
			icon: "lucide-external-link",
			onClick: () => frappe().set_route("Form", "Job Applicant", d.name),
		},
		{ label: __("Send email"), icon: "lucide-mail", onClick: send_email },
	];
	if (d.status === "Rejected") {
		options.push({ label: __("Move back"), icon: "lucide-rotate-ccw", onClick: move_back });
	}
	const can_offer = ["Applied", "Shortlisted", "Interviewing"].includes(d.status);
	if (can_offer && !actions.value.some((action) => action.id === "offer")) {
		options.push({
			label: __("Create offer"),
			icon: "lucide-file-text",
			onClick: create_offer,
		});
	}
	const can_schedule =
		d.status === "Interviewing" && !actions.value.some((a) => a.id === "schedule");
	if (can_schedule) {
		options.push({
			label: __("Schedule another interview"),
			icon: "lucide-calendar-plus",
			onClick: schedule,
		});
	}
	return options;
});

async function send_email() {
	const doc = await frappe().db.get_doc("Job Applicant", props.name);
	new (frappe().views.CommunicationComposer)({
		doc,
		recipients: data.value.email_id,
		sender: data.value.email_sender || undefined,
		subject: __("{0} at {1}", [props.opening.job_title, props.opening.company]),
	});
}

async function post_comment(payload) {
	posting_comment.value = true;
	try {
		await call("frappe.desk.form.utils.add_comment", {
			reference_doctype: "Job Applicant",
			reference_name: props.name,
			content: payload.body,
			comment_email: frappe().session.user,
			comment_by: frappe().session.user_fullname,
		});
		comment.value = "";
		feed.value?.reload();
	} finally {
		posting_comment.value = false;
	}
}

// --- what the panel shows ---

const since = computed(() => {
	const d = data.value;
	if (!d?.status_since) return __(d?.status || "");
	const when = window.moment(d.status_since).isSame(window.moment(), "day")
		? __("today")
		: ago(d.status_since);
	return d.status === "Applied"
		? __("Applied {0}", [when])
		: __("Moved to {0} {1}", [__(d.status), when]);
});

const status_badge = computed(() => hiring().get_status_badge(data.value));

function money(value) {
	return window.format_currency(value, data.value.currency, 0);
}

const facts = computed(() => {
	const d = data.value;
	const salary =
		d.lower_range || d.upper_range
			? [d.lower_range, d.upper_range].filter(Boolean).map(money).join(" – ")
			: null;
	const source = d.referred_by
		? `${__(d.source || "Referral")} · ${d.referred_by}`
		: __(d.source || "");
	return [
		{
			icon: "lucide-calendar",
			label: __("Applied"),
			value: window.moment(d.applied_on).format("D MMM YYYY"),
		},
		{ icon: "lucide-git-fork", label: __("Source"), value: source },
		{
			icon: "lucide-mail",
			label: __("Email"),
			value: d.email_id,
			href: `mailto:${d.email_id}`,
		},
		{
			icon: "lucide-phone",
			label: __("Phone"),
			value: d.phone_number,
			href: d.phone_number && `tel:${d.phone_number}`,
		},
		{ icon: "lucide-banknote", label: __("Expected salary"), value: salary },
		{ icon: "lucide-star", label: __("Rating"), rating: d.applicant_rating },
	].filter((fact) => fact.value || fact.rating);
});

const offer_badge = computed(
	() => data.value?.offer && hiring().get_offer_badge(data.value.offer.status),
);
const offer_answers = computed(() => {
	const offer = data.value?.offer;
	if (!offer || offer.docstatus !== 1) return null;
	const answers = {
		"Ready to Send": ["Ready to Send", "Awaiting Response", "Accepted", "Rejected"],
		"Awaiting Response": ["Awaiting Response", "Accepted", "Rejected"],
	}[offer.status];
	return answers?.map((status) => ({
		label: hiring().get_offer_badge(status).label,
		icon: status === offer.status ? "lucide-check" : null,
		onClick: () =>
			status !== offer.status && run("offer_status", () => set_offer_answer(status)),
	}));
});

const offer_fact = computed(() => {
	const offer = data.value?.offer;
	if (!offer) return "";
	if (offer.docstatus === 0) return __("Draft");
	if (offer.answered_by_email_on) {
		const on = window.moment(offer.answered_by_email_on).format("D MMM YYYY");
		return offer.status === "Accepted"
			? __("Accepted by the candidate from the offer email on {0}", [on])
			: __("Declined by the candidate from the offer email on {0}", [on]);
	}
	return offer.offer_date
		? __("Sent {0}", [window.moment(offer.offer_date).format("D MMM YYYY")])
		: "";
});

const resume = computed(() => data.value && hiring().get_resume(data.value));
const resume_uploaded = computed(() => {
	const on = data.value?.resume_attachment && data.value.resume_uploaded_on;
	return on ? __("Uploaded {0}", [window.moment(on).format("D MMM YYYY")]) : "";
});
const resume_label = computed(() => {
	const d = data.value;
	if (d.resume_attachment) return d.resume_file_name || __("Resume");
	try {
		return new URL(resume.value.url).hostname;
	} catch {
		return d.resume_link;
	}
});
</script>

<template>
	<div v-if="!data" class="flex h-full items-center justify-center">
		<LoadingIndicator class="size-5 text-ink-gray-5" />
	</div>

	<div v-else class="flex h-full flex-col">
		<div class="min-h-0 flex-1 overflow-y-auto">
			<header
				class="sticky top-0 z-10 border-b border-outline-gray-1 bg-surface-base px-4 py-2.5 sm:px-8"
			>
				<div class="mx-auto flex max-w-4xl items-center gap-3">
					<Avatar :label="data.applicant_name" size="xl" class="size-9" />
					<div class="min-w-0 flex-1">
						<div class="flex items-center gap-1.5">
							<h2 class="truncate text-base font-semibold text-ink-gray-9">
								{{ data.applicant_name }}
							</h2>
							<Badge
								size="sm"
								:label="status_badge.label"
								:theme="status_badge.theme"
							/>
						</div>
						<p
							class="mt-0.5 text-2xs text-ink-gray-5"
							:title="
								data.status_since &&
								frappe().datetime.str_to_user(data.status_since)
							"
						>
							{{ since }}
						</p>
					</div>
					<div class="flex shrink-0 items-center gap-2">
						<template v-if="!is_phone">
							<Button
								v-for="action in actions"
								:key="action.id"
								:label="action.label"
								:variant="action.variant || 'subtle'"
								:theme="action.theme || 'gray'"
								size="xs"
								:loading="action.loads && busy === action.id"
								@click="act(action)"
							/>
						</template>
						<Dropdown :options="more_options" align="end">
							<Button
								:size="is_phone ? 'sm' : 'xs'"
								icon="lucide-ellipsis"
								:aria-label="__('More actions')"
							/>
						</Dropdown>
					</div>
				</div>
			</header>

			<div
				class="mx-auto box-content flex max-w-4xl flex-col gap-7 px-4 py-5 sm:px-8 sm:py-6"
			>
				<dl
					class="grid grid-cols-[repeat(auto-fill,minmax(min(100%,22rem),1fr))] gap-x-8 gap-y-3.5 text-sm"
				>
					<div
						v-for="fact in facts"
						:key="fact.label"
						class="flex min-w-0 items-center gap-2"
					>
						<dt class="flex w-28 shrink-0 sm:w-36 items-center gap-2 text-ink-gray-5">
							<span :class="[fact.icon, 'size-4']" />
							{{ fact.label }}
						</dt>
						<dd class="min-w-0 truncate text-ink-gray-8">
							<Rating
								v-if="fact.rating"
								:model-value="fact.rating * 5"
								:readonly="true"
								size="sm"
							/>
							<a v-else-if="fact.href" :href="fact.href" class="hover:underline">
								{{ fact.value }}
							</a>
							<template v-else>{{ fact.value }}</template>
						</dd>
					</div>
				</dl>

				<div
					v-if="
						data.status === 'Rejected' &&
						(data.rejection_reason || data.rejection_note)
					"
					class="rounded-5 bg-surface-red-2 px-4 py-3 text-sm text-ink-red-7"
				>
					<span class="font-medium">{{ __(data.rejection_reason || "Rejected") }}</span>
					<p v-if="data.rejection_note" class="mt-1 text-ink-gray-7">
						{{ data.rejection_note }}
					</p>
				</div>

				<section v-if="data.interviews.length">
					<h3 class="mb-2 flex items-center gap-2 text-sm font-semibold text-ink-gray-8">
						{{ __("Interviews") }}
						<span class="text-xs font-normal text-ink-gray-5">{{
							data.interviews.length
						}}</span>
					</h3>
					<div
						class="divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-2"
					>
						<InterviewRow
							v-for="interview in data.interviews"
							:key="interview.name"
							:interview="interview"
							:applicant="data"
							@changed="changed"
							@reject="reject"
						/>
					</div>
				</section>

				<section v-if="data.offer">
					<h3 class="mb-2 text-sm font-semibold text-ink-gray-8">{{ __("Offer") }}</h3>
					<div
						class="flex items-center gap-3 rounded-5 border border-outline-gray-2 px-4 py-3"
					>
						<button
							class="min-w-0 flex-1 text-left"
							@click="frappe().set_route('Form', 'Job Offer', data.offer.name)"
						>
							<div class="font-medium text-ink-gray-8 hover:underline">
								{{ __("Job offer") }}
							</div>
							<div class="mt-0.5 text-xs text-ink-gray-5">{{ offer_fact }}</div>
						</button>
						<Dropdown v-if="offer_answers" :options="offer_answers" align="end">
							<Button
								:label="offer_badge.label"
								icon-right="lucide-chevron-down"
								:loading="busy === 'offer_status'"
							/>
						</Dropdown>
						<Badge v-else :label="offer_badge.label" :theme="offer_badge.theme" />
					</div>
				</section>

				<section>
					<h3 class="mb-2 text-sm font-semibold text-ink-gray-8">
						{{ __("Resume") }}
					</h3>
					<p v-if="!resume" class="text-sm text-ink-gray-5">
						{{
							data.resume_missing
								? __("The attached file is missing")
								: __("No resume attached")
						}}
					</p>
					<div v-else class="overflow-hidden rounded-5 border border-outline-gray-2">
						<div class="flex items-center gap-3 px-4 py-3">
							<span
								:class="[
									data.resume_attachment ? 'lucide-file-text' : 'lucide-link',
									'size-4 text-ink-gray-5',
								]"
							/>
							<div class="min-w-0 flex-1">
								<div class="truncate text-sm text-ink-gray-8">
									{{ resume_label }}
								</div>
								<div v-if="resume_uploaded" class="text-xs text-ink-gray-5">
									{{ resume_uploaded }}
								</div>
							</div>
							<Button
								v-if="data.resume_attachment"
								variant="ghost"
								icon="lucide-download"
								:href="resume.url"
								:download="resume_label"
								:aria-label="__('Download resume')"
							/>
							<Button
								variant="ghost"
								icon-right="lucide-arrow-up-right"
								:label="__('Open')"
								:href="resume.url"
							/>
						</div>
						<ResumePreview
							v-if="resume.is_pdf || resume.is_image"
							:key="resume.url"
							:resume="resume"
							:name="data.applicant_name"
						/>
					</div>
				</section>

				<section v-if="data.cover_letter">
					<h3 class="mb-2 text-sm font-semibold text-ink-gray-8">
						{{ __("Cover letter") }}
					</h3>
					<p class="whitespace-pre-line text-sm text-ink-gray-7">
						{{ data.cover_letter }}
					</p>
				</section>

				<ApplicantActivity
					v-if="feed_docs.length"
					:key="feed_key"
					ref="feed"
					:docs="feed_docs"
					:applicant="{ email: data.email_id, name: data.applicant_name }"
					@compose="send_email"
				>
					<template #comment-composer>
						<CommentComposer
							v-model="comment"
							:placeholder="__('Add a comment for your team')"
							:submit-label="__('Comment')"
							:submitting="posting_comment"
							:toolbar="compactToolbar"
							@submit="post_comment"
						/>
					</template>
				</ApplicantActivity>
			</div>
		</div>
		<!-- on a phone the next steps sit at the bottom, in reach of a thumb -->
		<div
			v-if="is_phone && actions.length"
			class="flex shrink-0 gap-2 border-t border-outline-gray-1 bg-surface-base px-4 py-3"
		>
			<Button
				v-for="action in actions"
				:key="action.id"
				class="flex-1"
				:label="action.label"
				:variant="action.variant || 'subtle'"
				:theme="action.theme || 'gray'"
				size="md"
				:loading="action.loads && busy === action.id"
				@click="act(action)"
			/>
		</div>
	</div>
</template>
