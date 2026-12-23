<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import {
	Avatar,
	Badge,
	Button,
	Dropdown,
	LoadingIndicator,
	TabButtons,
	TextInput,
} from "frappe-ui";
import { List, ListCell, ListGroup, ListRow, ListRows } from "frappe-ui/list";
import { __ } from "../../translate.js";
import ApplicantPanel from "./ApplicantPanel.vue";
import BoardEmbed from "./BoardEmbed.vue";
import BoardFilters from "./BoardFilters.vue";
import {
	API,
	APPLICANT_API,
	PAGE_LENGTH,
	STATUSES,
	ago,
	call,
	frappe,
	get_view_options,
	is_phone,
	go_to,
	go_to_openings,
	keep_view,
	short_date,
} from "../utils.js";

const props = defineProps({
	opening: { type: String, required: true },
	status: { type: String, default: null },
	applicant: { type: String, default: null },
	view: { type: String, default: null },
});
const emit = defineEmits(["title", "actions"]);

const REALTIME_DOCTYPES = ["Job Applicant", "Interview", "Job Offer"];

const data = ref(null);
const rows = ref([]);
const loading = ref(false);
const loading_more = ref(false);
const search = ref("");
const source = ref(null);
const sort = ref("newest");
// set when the URL names no status: the first one with applicants
const landed_status = ref(null);
const current_status = computed(() => props.status || landed_status.value || "Applied");
let last_load = 0;

function get_empty_descriptions() {
	return {
		Applied: __("New applications land here first."),
		Shortlisted: __(
			"Applicants you shortlist wait here until their first interview is booked.",
		),
		Interviewing: __("Applicants move here once their first interview is booked."),
		Offered: __("Offers you make show here until the applicant replies."),
		Hired: __("Applicants who accept an offer show here."),
		Rejected: __("Rejected applicants show here."),
	};
}

const SORT_LABELS = { newest: __("Newest"), oldest: __("Oldest"), rating: __("Rating") };

async function load({ keep_length = false } = {}) {
	const this_load = ++last_load;
	loading.value = !data.value;
	const page_length = keep_length ? Math.max(rows.value.length, PAGE_LENGTH) : PAGE_LENGTH;
	const response = await call(
		`${API}.get_pipeline`,
		{
			job_opening: props.opening,
			status: current_status.value,
			search: search.value || null,
			source: source.value,
			sort: sort.value,
			start: 0,
			page_length,
			applicant: props.applicant,
		},
		"GET",
	);
	if (this_load !== last_load) return;
	loading.value = false;
	if (!props.status && !landed_status.value && !response.counts[current_status.value]) {
		const first = STATUSES.find((status) => response.counts[status]);
		if (first) {
			landed_status.value = first;
			return load();
		}
	}
	data.value = response;
	rows.value = response.rows;
	emit("title", response.opening.display_title);
	emit("actions", opening_menu.value);
}

async function load_more() {
	loading_more.value = true;
	const response = await call(
		`${API}.get_pipeline`,
		{
			job_opening: props.opening,
			status: current_status.value,
			search: search.value || null,
			source: source.value,
			sort: sort.value,
			start: rows.value.length,
			page_length: PAGE_LENGTH,
		},
		"GET",
	);
	loading_more.value = false;
	rows.value = [...rows.value, ...response.rows];
}

watch(
	() => props.status,
	() => load(),
);
watch([search, source, sort], () => load());
onMounted(load);

// the selected applicant: the one in the URL, else the first row
const selected = computed(() => {
	if (props.applicant && rows.value.some((row) => row.name === props.applicant))
		return props.applicant;
	return rows.value[0]?.name || null;
});
const selected_index = computed(() => rows.value.findIndex((row) => row.name === selected.value));
const total = computed(() => data.value?.total || 0);

function select(name) {
	go_to(props.opening, current_status.value, name);
}

function step(delta) {
	const row = rows.value[selected_index.value + delta];
	if (row) select(row.name);
}

/** After an action, reload; an applicant who left this status gives way to the next row. */
async function after_change() {
	const index = selected_index.value;
	const previous = selected.value;
	await load({ keep_length: true });
	if (previous && !rows.value.some((row) => row.name === previous)) {
		const next = rows.value[Math.min(index, rows.value.length - 1)];
		if (next) select(next.name);
		else go_to(props.opening, current_status.value);
	}
}

const NO_REPLY_DAYS = 3;

/** What the emails say about a row, when it says more than the fact: an unread reply, or our email
 * left without one for a few days. */
function email_line(row) {
	if (row.unread) {
		return {
			text: __("Replied {0}", [ago(row.last_received)]),
			icon: "lucide-mail",
			class: "font-medium text-ink-green-7",
		};
	}
	const awaiting = row.last_sent && (!row.last_received || row.last_received < row.last_sent);
	if (!awaiting) return null;
	const days = frappe().datetime.get_day_diff(
		frappe().datetime.get_today(),
		row.last_sent.slice(0, 10),
	);
	if (days < NO_REPLY_DAYS) return null;
	return {
		text: __("No reply in {0} days", [days]),
		icon: "lucide-clock",
		class: "text-ink-amber-7",
	};
}

// opening an applicant reads their replies
watch(
	// on a phone the list shows until an applicant is opened, so nothing is read before that
	() => (is_phone.value && !props.applicant ? null : selected.value),
	async (name) => {
		const row = rows.value.find((r) => r.name === name);
		if (!row?.unread) return;
		await call(`${APPLICANT_API}.mark_emails_seen`, { job_applicant: name });
		row.unread = 0;
		const status = current_status.value;
		if (data.value.unread?.[status]) data.value.unread[status] -= 1;
	},
);

/** Every row has a second line, so rows keep one height: the fact, else the source, else when they applied. */
function row_subtitle(row, section) {
	const fact = section.label ? row.group_fact : row.fact;
	if (fact) return fact;
	if (row.source) return __(row.source);
	return __("Applied {0}", [short_date(row.created)]);
}

const FACT_ICONS = {
	Applied: "lucide-user-plus",
	Shortlisted: "lucide-user-plus",
	Interviewing: "lucide-calendar",
	Offered: "lucide-file-text",
	Hired: "lucide-file-check",
	Rejected: "lucide-circle-x",
};

/** The icon of the row's second line, by what that line says. */
function row_icon(row, section) {
	const fact = section.label ? row.group_fact : row.fact;
	if (fact) return FACT_ICONS[current_status.value];
	return row.source ? "lucide-link" : "lucide-calendar";
}

// grouped rows: Interviewing is grouped by what happens next
const sections = computed(() => {
	const groups = data.value?.groups || [];
	if (current_status.value !== "Interviewing" || groups.length < 2) {
		return [{ key: "all", label: null, rows: rows.value }];
	}
	return groups.map((group) => ({
		key: group.group,
		label: group.label,
		count: group.count,
		rows: rows.value.filter((row) => row.group === group.group),
	}));
});

// The tabs measure their underline when their options change; new options once the counts load and
// once the web font is in keep the underline as wide as the tab it sits under.
const fonts_loaded = ref(0);
document.fonts?.ready.then(() => fonts_loaded.value++);
const status_tabs = computed(() => {
	fonts_loaded.value;
	data.value?.counts;
	return STATUSES.map((status) => ({ value: status, label: __(status) }));
});

const view_options = computed(() => get_view_options(is_phone.value));

// on a phone the applicant replaces the list, so the back arrow returns to the list first
const back_to_list = computed(() => is_phone.value && Boolean(props.applicant));

// a phone shows only a few tabs, so the open one scrolls into view
const tab_strip = ref(null);
watch(
	[tab_strip, current_status],
	() =>
		nextTick(() =>
			tab_strip.value
				?.querySelector('[data-state="active"]')
				?.scrollIntoView({ block: "nearest", inline: "nearest" }),
		),
	{ immediate: true },
);
const view = ref(props.view === "board" ? "board" : "list");
const board_search = ref("");
const board_source = ref(null);

function switch_view(next) {
	view.value = next;
	keep_view(next);
}

const is_open = computed(() => data.value?.opening.status === "Open");

const opening_menu = computed(() => {
	const opening = data.value?.opening;
	if (!opening) return [];
	return [
		is_open.value && { label: __("Add applicant"), onClick: add_applicant },
		{ label: __("All openings"), onClick: () => go_to_openings() },
		{
			label: __("Edit opening"),
			icon: "lucide-pencil",
			onClick: () => frappe().set_route("Form", "Job Opening", opening.name),
		},
		opening.publish &&
			opening.route && {
				label: __("View job post"),
				icon: "lucide-external-link",
				onClick: () => window.open(`/${opening.route}`, "_blank"),
			},
		{
			label: __("View as list"),
			icon: "lucide-list",
			onClick: () =>
				frappe().set_route("List", "Job Applicant", { job_title: opening.name }),
		},
		{
			label: is_open.value ? __("Close opening") : __("Reopen opening"),
			icon: is_open.value ? "lucide-circle-x" : "lucide-rotate-ccw",
			onClick: () => set_opening_status(is_open.value ? "Closed" : "Open"),
		},
	].filter(Boolean);
});

function set_opening_status(status) {
	const change = () =>
		frappe()
			.db.set_value("Job Opening", props.opening, "status", status)
			.then(() => load({ keep_length: true }));
	if (status === "Open") return change();
	frappe().confirm(
		__("Close {0}? It stops taking applications.", [
			frappe().utils.escape_html(data.value.opening.job_title),
		]),
		change,
	);
}

function add_applicant() {
	const { name, designation } = data.value.opening;
	frappe().new_doc("Job Applicant", { job_title: name, designation });
}

const filter_options = computed(() => [
	{
		group: __("Source"),
		options: [
			{
				label: __("All sources"),
				selected: !source.value,
				onClick: () => (source.value = null),
			},
			...(data.value?.sources || []).map((row) => ({
				label: `${__(row.source)} (${row.count})`,
				selected: source.value === row.source,
				onClick: () => (source.value = row.source),
			})),
		],
	},
	{
		group: __("Sort"),
		options: Object.entries(SORT_LABELS).map(([value, label]) => ({
			label,
			selected: sort.value === value,
			onClick: () => (sort.value = value),
		})),
	},
]);

// j or down and k or up step through the list, as in desk's list views
function on_key(event) {
	if (view.value !== "list" || frappe().get_route()[0] !== "hiring") return;
	if (event.metaKey || event.ctrlKey || event.altKey) return;
	const target = event.composedPath()[0];
	const is_typing =
		target?.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target?.tagName);
	if (is_typing || document.querySelector(".modal.show")) return;
	const delta = { j: 1, ArrowDown: 1, k: -1, ArrowUp: -1 }[event.key];
	if (!delta) return;
	event.preventDefault();
	step(delta);
}
onMounted(() => window.addEventListener("keydown", on_key));
onUnmounted(() => window.removeEventListener("keydown", on_key));

// applicants, interviews and offers change in forms and other tabs; refresh while this page shows
const refresh_soon = frappe().utils.debounce(() => {
	if (frappe().get_route()[0] === "hiring") load({ keep_length: true });
}, 800);
function on_update(update) {
	if (REALTIME_DOCTYPES.includes(update?.doctype)) refresh_soon();
}
onMounted(() => {
	frappe().realtime.on("list_update", on_update);
	REALTIME_DOCTYPES.forEach((doctype) => frappe().realtime.doctype_subscribe(doctype));
});
onUnmounted(() => {
	frappe().realtime.off("list_update", on_update);
	REALTIME_DOCTYPES.forEach((doctype) => frappe().realtime.doctype_unsubscribe(doctype));
});
</script>

<template>
	<div v-if="loading && !data" class="flex flex-1 items-center justify-center">
		<LoadingIndicator class="size-5 text-ink-gray-5" />
	</div>

	<div v-else-if="data" class="flex min-h-0 flex-1 flex-col">
		<!-- the row's border is the tabs' rail; a long row scrolls instead of widening the page -->
		<div class="flex h-11 items-center gap-1 border-b border-outline-gray-1 pl-2 pr-3 sm:pr-5">
			<Button
				class="shrink-0"
				variant="ghost"
				icon="lucide-arrow-left"
				:tooltip="
					back_to_list ? __('Back to {0}', [__(current_status)]) : __('All openings')
				"
				@click="back_to_list ? go_to(opening, current_status) : go_to_openings()"
			/>
			<div
				v-if="view === 'list'"
				ref="tab_strip"
				class="-mb-px min-w-0 flex-1 self-stretch overflow-x-auto [scrollbar-width:none]"
			>
				<TabButtons
					class="flex h-full w-max min-w-full [&>[data-slot=tab-buttons]]:flex-1"
					:model-value="current_status"
					:options="status_tabs"
					variant="underline"
					@update:model-value="(status) => go_to(opening, status)"
				>
					<template #suffix="{ button }">
						<span class="text-xs text-ink-gray-5">{{
							data.counts[button.value]
						}}</span>
						<span
							v-if="data.unread?.[button.value]"
							class="size-1.5 rounded-full bg-surface-green-7"
							:title="__('{0} with unread replies', [data.unread[button.value]])"
						/>
					</template>
				</TabButtons>
			</div>
			<div v-else class="min-w-0 flex-1">
				<BoardFilters v-model:search="board_search" v-model:source="board_source" />
			</div>
			<div class="flex shrink-0 items-center gap-2 pl-2 sm:pl-3">
				<Badge v-if="!is_open" :label="__('Closed')" theme="gray" />
				<TabButtons
					:model-value="view"
					:options="view_options"
					@update:model-value="switch_view"
				/>
			</div>
		</div>

		<BoardEmbed
			v-if="view === 'board'"
			:opening="opening"
			:search="board_search"
			:source="board_source"
		/>

		<div v-else class="flex min-h-0 flex-1">
			<aside
				class="w-full shrink-0 flex-col border-r border-outline-gray-1 md:flex md:w-72 lg:w-80"
				:class="applicant ? 'hidden' : 'flex'"
			>
				<div class="flex items-center gap-2 p-2">
					<TextInput
						v-model="search"
						class="flex-1"
						:placeholder="__('Search applicants')"
						:debounce="300"
					>
						<template #prefix
							><span class="lucide-search size-4 text-ink-gray-5"
						/></template>
					</TextInput>
					<Dropdown :options="filter_options" align="end">
						<Button
							icon="lucide-list-filter"
							:variant="source ? 'subtle' : 'ghost'"
							:tooltip="__('Source and sort')"
						/>
					</Dropdown>
				</div>

				<div class="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
					<p v-if="!rows.length" class="px-2 py-8 text-center text-sm text-ink-gray-5">
						{{
							search || source
								? __("No applicants match.")
								: get_empty_descriptions()[current_status]
						}}
					</p>
					<List
						:active="is_phone && !applicant ? null : selected"
						class="list-row-px-2"
						@update:active="() => {}"
					>
						<ListGroup
							v-for="section in sections"
							:key="section.key"
							:label="
								section.label ? `${section.label} · ${section.count}` : undefined
							"
						>
							<ListRows :items="section.rows" v-slot="{ item, value }">
								<ListRow :value="value" @click="select(item.name)">
									<ListCell>
										<Avatar :label="item.applicant_name" size="lg" />
									</ListCell>
									<ListCell class="flex-col items-start py-2">
										<div class="flex w-full items-center gap-2">
											<span
												class="truncate text-sm text-ink-gray-8"
												:class="
													item.unread ? 'font-semibold' : 'font-medium'
												"
											>
												{{ item.applicant_name }}
											</span>
											<Badge v-if="item.on_hold" :label="__('On hold')" />
										</div>
										<div
											class="mt-1 flex w-full items-center gap-1.5 text-xs"
											:class="email_line(item)?.class || 'text-ink-gray-5'"
										>
											<span
												:class="[
													email_line(item)?.icon ||
														row_icon(item, section),
													'size-3.5 shrink-0',
												]"
											/>
											<span class="truncate">
												{{
													email_line(item)?.text ||
													row_subtitle(item, section)
												}}
											</span>
										</div>
									</ListCell>
									<ListCell class="flex-col items-end gap-1.5 py-2">
										<span
											v-if="item.unread"
											class="min-w-4 rounded-full bg-surface-green-7 px-1 text-center text-xs font-medium text-ink-white"
										>
											{{ item.unread }}
										</span>
										<span class="mt-auto text-xs text-ink-gray-4">
											{{ ago(item.created) }}
										</span>
									</ListCell>
								</ListRow>
							</ListRows>
						</ListGroup>
					</List>
					<Button
						v-if="rows.length < total"
						class="w-full"
						variant="ghost"
						:loading="loading_more"
						:label="__('Load more')"
						@click="load_more"
					/>
				</div>
			</aside>

			<main class="min-w-0 flex-1 md:block" :class="applicant ? 'block' : 'hidden'">
				<ApplicantPanel
					v-if="selected"
					:key="selected"
					:name="selected"
					:opening="data.opening"
					@changed="after_change"
				/>
				<div
					v-else
					class="flex h-full items-center justify-center text-sm text-ink-gray-5"
				>
					{{ __("No one in {0}", [__(current_status)]) }}
				</div>
			</main>
		</div>
	</div>
</template>
