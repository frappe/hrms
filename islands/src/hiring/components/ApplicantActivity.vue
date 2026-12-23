<script setup>
import { computed, ref } from "vue";
import { Avatar, Button, Dropdown, LoadingIndicator, TabButtons } from "frappe-ui";
import { ActivityTimeline, useActivityTimeline } from "@framework/ui/ActivityTimeline";
import { sanitizeHtml } from "@framework/ui/utils/sanitize.ts";
import { splitRecipients } from "@framework/ui/components/ActivityTimeline/utils";
import { __ } from "../../translate.js";
import { frappe } from "../utils.js";

/**
 * Everything said about an applicant in one place: the email thread and comments of the
 * applicant, their interviews and their offer (invites and offer letters are sent from those),
 * then the applicant's other activity. The docs are read once, so the parent keys this by them.
 */
const props = defineProps({
	// [{ doctype, name, types? }]; types limits a linked record to its communication
	docs: { type: Array, required: true },
	// { email, name }: names the applicant's emails, which carry no user behind them
	applicant: { type: Object, required: true },
});
const emit = defineEmits(["compose"]);

// a long thread shows its first email and the last two, the rest folded in between
const LONG_THREAD = 4;
const GREETING = /^(hi|hello|hey|dear)\b[^\n]{0,40}$/i;

const feeds = props.docs.map((doc) => ({
	doc,
	feed: useActivityTimeline(doc.doctype, doc.name, doc.types),
}));

const time = (row) => (row.timestamp ? Date.parse(row.timestamp.replace(" ", "T")) : 0);

const activities = computed(() => {
	const rows = new Map();
	for (const { doc, feed } of feeds) {
		for (const row of feed.activities.value) rows.set(row.key, { ...row, doc });
	}
	return [...rows.values()].sort((a, b) => time(a) - time(b) || a.key.localeCompare(b.key));
});
const loading = computed(() => feeds.some(({ feed }) => feed.loading.value));

const emails = computed(() => activities.value.filter((row) => row.type === "email"));
const comments = computed(() => activities.value.filter((row) => row.type === "comment"));
const others = computed(() =>
	activities.value.filter((row) => !["email", "comment"].includes(row.type)),
);

const tab = ref("email");
const tabs = computed(() => [
	{ label: __("Email"), value: "email", count: emails.value.length },
	{ label: __("Comments"), value: "comments", count: comments.value.length },
]);
const show_activity = ref(false);
// the timeline pads its rows on narrow screens for a full-width page; the panel has its own padding
const TIMELINE_FIT = "[&_.activity>.grid]:px-0";

// --- the thread ---

const show_earlier = ref(false);
const folded = ref(new Map());

const latest = computed(() => emails.value.at(-1));

function is_open(email) {
	if (folded.value.has(email.key)) return !folded.value.get(email.key);
	return email === latest.value;
}

function toggle(email) {
	const map = new Map(folded.value);
	map.set(email.key, is_open(email));
	folded.value = map;
}

/** The cards to show; a long thread folds its middle into one "earlier messages" row. */
const thread = computed(() => {
	const list = emails.value;
	if (list.length <= LONG_THREAD || show_earlier.value) {
		return list.map((email, index) => ({ email, previous: list[index - 1] }));
	}
	return [
		{ email: list[0] },
		{ hidden: list.length - 3 },
		...list.slice(-2).map((email) => ({ email, previous: list[list.indexOf(email) - 1] })),
	];
});

function parse_address(value) {
	const match = (value || "").match(/^(.*)<(.+)>$/);
	return match
		? { name: match[1].trim().replace(/^"|"$/g, ""), address: match[2].trim() }
		: { name: "", address: (value || "").trim() };
}

function is_own(email) {
	return parse_address(email.data.sender).address === frappe().session.user_email;
}

function sender_name(email) {
	if (is_own(email)) return __("You");
	const { name, address } = parse_address(email.data.sender);
	if (address === props.applicant.email) return props.applicant.name;
	const fullname = email.author?.fullname;
	return (fullname && !fullname.includes("@") && fullname) || name || address;
}

function recipient_names(email) {
	return splitRecipients(email.data.to || "")
		.map((value) => {
			const { name, address } = parse_address(value);
			return address === frappe().session.user_email ? __("you") : name || address;
		})
		.join(", ");
}

/** The first words of an email: its own text, without quoted replies or a "Hi Name," line. */
function snippet(email) {
	const doc = new DOMParser().parseFromString(email.data.content || "", "text/html");
	doc.querySelectorAll("blockquote, .gmail_quote, style, script").forEach((el) => el.remove());
	// a parsed document has no layout, so mark line breaks before reading its text
	doc.querySelectorAll("br").forEach((el) => el.after("\n"));
	doc.querySelectorAll("p, div, li, tr").forEach((el) => el.append("\n"));
	const lines = (doc.body.textContent || "")
		.split("\n")
		.map((line) => line.trim())
		.filter(Boolean);
	if (lines.length > 1 && GREETING.test(lines[0])) lines.shift();
	return lines.join(" ");
}

const QUOTES = "blockquote, .gmail_quote, #appendonsend, .reply-to-content, style, script";

/**
 * An email's own message as safe HTML for the page: quoted replies are dropped (the thread shows
 * them already), then DOMPurify cleans it, without the sender's styles, so it reads like the page.
 */
function email_body(content) {
	const doc = new DOMParser().parseFromString(content || "", "text/html");
	doc.querySelectorAll(QUOTES).forEach((el) => el.remove());
	const clean = new DOMParser().parseFromString(
		sanitizeHtml(doc.body.innerHTML, { FORBID_TAGS: ["style"], FORBID_ATTR: ["style"] }),
		"text/html",
	);
	clean.querySelectorAll("a[href]").forEach((link) => {
		link.target = "_blank";
		link.rel = "noopener noreferrer";
	});
	return clean.body.innerHTML;
}
const bodies = computed(
	() => new Map(emails.value.map((email) => [email.key, email_body(email.data.content)])),
);

function strip_reply_prefix(subject) {
	return (subject || "").replace(/^\s*(re|fwd?)\s*:\s*/i, "").trim();
}

/** A subject is shown only where the conversation changes subject. */
function new_subject(email, previous) {
	const subject = email.data.subject;
	if (!subject) return null;
	if (previous && strip_reply_prefix(previous.data.subject) === strip_reply_prefix(subject))
		return null;
	return subject;
}

function mail_time(timestamp, short) {
	const date = window.moment(timestamp);
	const is_yesterday = date.isSame(window.moment().subtract(1, "day"), "day");
	const time_of_day = date.format("h:mm a");
	if (date.isSame(window.moment(), "day"))
		return short ? time_of_day : __("Today, {0}", [time_of_day]);
	const day = is_yesterday ? __("Yesterday") : date.format("D MMM");
	return short ? day : `${day}, ${time_of_day}`;
}

async function reply(email, mode) {
	const [doc, last_email] = await Promise.all([
		frappe().db.get_doc(email.doc.doctype, email.doc.name),
		frappe().db.get_doc("Communication", email.data.name),
	]);
	const forward = mode === "forward";
	new (frappe().views.CommunicationComposer)({
		doc,
		last_email,
		is_a_reply: !forward,
		forward,
		reply_all: mode === "reply_all",
		title: forward ? __("Forward") : __("Reply"),
		recipients: forward ? "" : is_own(email) ? last_email.recipients : last_email.sender,
		subject: last_email.subject,
	});
}

const reply_options = (email) => [
	{ label: __("Reply"), icon: "lucide-reply", onClick: () => reply(email, "reply") },
	{ label: __("Reply all"), icon: "lucide-reply-all", onClick: () => reply(email, "reply_all") },
	{ label: __("Forward"), icon: "lucide-forward", onClick: () => reply(email, "forward") },
];

defineExpose({ reload: () => feeds.forEach(({ feed }) => feed.reload()) });
</script>

<template>
	<div class="flex flex-col gap-3">
		<div class="flex items-center gap-2">
			<TabButtons v-model="tab" :options="tabs">
				<template #suffix="{ button }">
					<span v-if="button.count" class="text-ink-gray-5">{{ button.count }}</span>
				</template>
			</TabButtons>
			<Button
				class="ml-auto"
				variant="ghost"
				icon-left="lucide-mail"
				:label="__('New email')"
				@click="emit('compose')"
			/>
		</div>

		<div v-if="loading && !activities.length" class="flex justify-center py-6">
			<LoadingIndicator class="size-4 text-ink-gray-5" />
		</div>

		<template v-else-if="tab === 'email'">
			<p v-if="!emails.length" class="py-4 text-sm text-ink-gray-5">
				{{ __("No emails yet") }}
			</p>
			<template v-for="item in thread" :key="item.email?.key || 'earlier'">
				<div v-if="item.hidden" class="relative flex justify-center">
					<div class="absolute inset-x-0 top-1/2 border-t border-outline-gray-2" />
					<Button
						class="relative"
						variant="outline"
						icon-left="lucide-chevrons-up-down"
						:label="__('{0} earlier messages', [item.hidden])"
						@click="show_earlier = true"
					/>
				</div>

				<button
					v-else-if="!is_open(item.email)"
					class="flex w-full items-center gap-3 rounded-5 border border-outline-gray-2 px-3 py-3 text-left hover:bg-surface-gray-1 sm:px-4 sm:py-3.5"
					@click="toggle(item.email)"
				>
					<Avatar
						:label="sender_name(item.email)"
						:image="item.email.author?.image"
						size="md"
					/>
					<div class="min-w-0 flex-1 sm:flex sm:items-center sm:gap-3">
						<span
							class="block truncate text-sm font-medium text-ink-gray-8 sm:w-32 sm:shrink-0"
						>
							{{ sender_name(item.email) }}
						</span>
						<span
							class="mt-0.5 block truncate text-sm text-ink-gray-5 sm:mt-0 sm:flex-1"
						>
							{{ snippet(item.email) }}
						</span>
					</div>
					<span class="shrink-0 self-start text-xs text-ink-gray-5 sm:self-center">
						{{ mail_time(item.email.timestamp, true) }}
					</span>
				</button>

				<div
					v-else
					class="rounded-5 border border-outline-gray-2 px-3 py-3 sm:px-4 sm:py-4"
				>
					<div class="flex items-start gap-3">
						<Avatar
							:label="sender_name(item.email)"
							:image="item.email.author?.image"
							size="lg"
						/>
						<button
							class="min-w-0 flex-1 text-left"
							:disabled="item.email === latest"
							@click="toggle(item.email)"
						>
							<div class="flex min-w-0 items-baseline gap-1.5">
								<span class="shrink-0 text-sm font-medium text-ink-gray-8">
									{{ sender_name(item.email) }}
								</span>
								<span class="hidden truncate text-xs text-ink-gray-5 sm:inline">
									&lt;{{ parse_address(item.email.data.sender).address }}&gt;
								</span>
							</div>
							<div
								v-if="item.email.data.to"
								class="mt-0.5 truncate text-xs text-ink-gray-5"
							>
								{{ __("to {0}", [recipient_names(item.email)]) }}
							</div>
						</button>
						<span
							class="shrink-0 pt-0.5 text-xs text-ink-gray-5"
							:title="frappe().datetime.str_to_user(item.email.timestamp)"
						>
							<span class="sm:hidden">{{
								mail_time(item.email.timestamp, true)
							}}</span>
							<span class="hidden sm:inline">{{
								mail_time(item.email.timestamp)
							}}</span>
						</span>
						<Dropdown :options="reply_options(item.email)" align="end">
							<Button
								variant="ghost"
								size="sm"
								icon="lucide-ellipsis-vertical"
								:aria-label="__('Email actions')"
							/>
						</Dropdown>
					</div>
					<div class="sm:pl-10">
						<p
							v-if="new_subject(item.email, item.previous)"
							class="mt-2 text-sm font-medium text-ink-gray-8"
						>
							{{ new_subject(item.email, item.previous) }}
						</p>
						<div
							class="mt-3 break-words text-sm leading-relaxed text-ink-gray-8 [&_a]:underline [&_img]:max-w-full [&_ol]:list-decimal [&_ol]:pl-5 [&_p+p]:mt-3 [&_ul]:list-disc [&_ul]:pl-5"
							v-html="bodies.get(item.email.key)"
						/>
						<div
							v-if="item.email.data.attachments?.length"
							class="mt-2 flex flex-wrap gap-2"
						>
							<Button
								v-for="file in item.email.data.attachments"
								:key="file.file_url"
								size="sm"
								icon-left="lucide-paperclip"
								:label="file.file_name || file.file_url.split('/').pop()"
								:href="file.file_url"
							/>
						</div>
					</div>
				</div>
			</template>
		</template>

		<template v-else>
			<p v-if="!comments.length" class="py-4 text-sm text-ink-gray-5">
				{{ __("No comments yet") }}
			</p>
			<ActivityTimeline v-else :class="TIMELINE_FIT" :activities="comments" />
			<div class="rounded-5 border border-outline-gray-2 px-3 py-2">
				<slot name="comment-composer" />
			</div>
		</template>

		<section v-if="others.length" class="mt-4">
			<button
				class="flex items-center gap-1.5 text-sm font-semibold text-ink-gray-8"
				:aria-expanded="show_activity"
				@click="show_activity = !show_activity"
			>
				{{ __("Activity") }}
				<span class="text-xs font-normal text-ink-gray-5">{{ others.length }}</span>
				<span
					:class="[
						show_activity ? 'lucide-chevron-up' : 'lucide-chevron-down',
						'size-4 text-ink-gray-5',
					]"
				/>
			</button>
			<ActivityTimeline
				v-if="show_activity"
				class="mt-2"
				:class="TIMELINE_FIT"
				:activities="others"
			/>
		</section>
	</div>
</template>
