<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { Avatar, Badge, Button, LoadingIndicator, Select, TabButtons } from "frappe-ui";
import { List, ListCell, ListRow, ListRows } from "frappe-ui/list";
import { __ } from "../translate.js";
import UpcomingInterviews from "../upcoming_interviews/UpcomingInterviews.vue";
import {
	OVERVIEW_API,
	call,
	frappe,
	go_to_openings,
	hiring,
	is_phone,
	time_label,
} from "../hiring/utils.js";

/**
 * The Recruitment home's main block: what waits on the signed-in user, with the coming interviews
 * beside it. Desk draws it inside the Needs You card's frame, which gives the label and the menu. HR
 * gets every open opening's work; an interviewer gets the feedback they owe and the interviews they
 * sit on. The two columns are one block so the layout is ours: side by side on a wide screen, stacked
 * on a phone, and the list never has to match another block's height.
 */
const props = defineProps({
	onActions: { type: Function, default: null },
});

const FIRST_ROWS = 8;
// a phone has less room, so it starts shorter
const PHONE_ROWS = 5;
const FEWEST_ROWS = 5;
// the Show more button, and the box's padding with a little air below it, kept clear of the window's edge
const SHOW_MORE_HEIGHT = 40;
const BOTTOM_SPACE = 32;
const MORE_ROWS = 10;
const KINDS = {
	review: __("Review"),
	schedule: __("Schedule"),
	feedback: __("Feedback"),
	decide: __("Decide"),
	offer: __("Make offer"),
	no_reply: __("Offer reply"),
	onboard: __("Onboard"),
	interview: __("Interview"),
};
const GROUPS = {
	hiring: [
		["applicants", __("Applicants")],
		["interviews", __("Interviews")],
		["offers", __("Offers")],
	],
	panel: [
		["feedback", __("Feedback due")],
		["mine", __("Your interviews")],
	],
};

const data = ref(null);
const tab = ref("all");
const list_box = ref(null);
// rows that fill the window on a wide screen (a phone keeps FIRST_ROWS), plus what Show more added
const fitted = ref(is_phone.value ? PHONE_ROWS : FIRST_ROWS);
const extra = ref(0);
const visible = computed(() => fitted.value + extra.value);
watch(tab, () => (extra.value = 0));

let observer;
onMounted(async () => {
	data.value = await call(`${OVERVIEW_API}.get_needs_you_items`, {}, "GET");
	if (data.value.scope === "hiring") {
		props.onActions?.([{ label: __("Open Hiring Pipeline"), onClick: go_to_openings }]);
	}
	await nextTick();
	fit();
	window.addEventListener("resize", fit);
	// the blocks above, like the setup steps, can load after this one and push it down
	const page = list_box.value?.getRootNode()?.host?.closest(".codex-editor__redactor");
	if (page && window.ResizeObserver) {
		observer = new ResizeObserver(fit);
		observer.observe(page);
	}
});
onBeforeUnmount(() => {
	window.removeEventListener("resize", fit);
	observer?.disconnect();
});

/** As many whole rows as reach the bottom of the window, leaving room for Show more. */
function fit() {
	const box = list_box.value;
	const rendered = Math.min(visible.value, shown.value.length);
	if (is_phone.value || !box || !rendered) {
		fitted.value = is_phone.value ? PHONE_ROWS : FIRST_ROWS;
		return;
	}
	const row_height = box.getBoundingClientRect().height / rendered;
	const top = box.getBoundingClientRect().top + window.scrollY;
	const room = window.innerHeight - top - SHOW_MORE_HEIGHT - BOTTOM_SPACE;
	fitted.value = Math.max(Math.floor(room / row_height), FEWEST_ROWS);
}

const items = computed(() => data.value?.items || []);
const overdue = computed(() => items.value.filter((item) => item.overdue));

const tabs = computed(() => {
	// the server counts every item; it sends only the first rows of each tab
	const counts = data.value?.counts || {};
	const options = [{ value: "all", label: __("All"), count: counts.all || 0 }];
	// no Overdue tab while nothing is late, so the page stays calm
	if (counts.overdue) {
		options.push({ value: "overdue", label: __("Overdue"), count: counts.overdue });
	}
	for (const [value, label] of GROUPS[data.value?.scope] || []) {
		options.push({ value, label, count: counts[value] || 0 });
	}
	return options;
});

// the same tabs as one menu, for a phone where the tabs would run off the screen
const phone_tabs = computed(() =>
	tabs.value.map((option) => ({
		value: option.value,
		label: `${option.label} (${option.count})`,
	})),
);

const not_sent = computed(() => {
	const count = tabs.value.find((option) => option.value === tab.value)?.count || 0;
	return Math.max(count - shown.value.length, 0);
});

const rows = computed(() => shown.value.slice(0, visible.value));
const hidden = computed(() => Math.max(shown.value.length - visible.value, 0));

const shown = computed(() => {
	if (tab.value === "all") return items.value;
	if (tab.value === "overdue") return overdue.value;
	return items.value.filter((item) => item.group === tab.value);
});

function open(item) {
	if (item.status && item.job_opening) {
		frappe().set_route(
			hiring().get_pipeline_route(item.job_opening, item.status, item.applicant),
		);
	} else if (item.interview) {
		frappe().set_route("Form", "Interview", item.interview);
	} else {
		frappe().set_route("Form", "Job Applicant", item.applicant);
	}
}

/** "2 days late", "9 days", "today"; an upcoming interview shows when it is. */
function when(item) {
	if (item.kind === "interview") {
		const day = window.moment(item.since);
		const label = day.isSame(window.moment(), "day")
			? __("Today")
			: day.isSame(window.moment().add(1, "day"), "day")
			  ? __("Tomorrow")
			  : day.format("ddd D MMM");
		return item.from_time ? `${label}, ${time_label(item.from_time)}` : label;
	}
	const days = window
		.moment()
		.startOf("day")
		.diff(window.moment(item.since).startOf("day"), "days");
	if (days <= 0) return __("today");
	const label = days === 1 ? __("1 day") : __("{0} days", [days]);
	return item.kind === "feedback" ? __("{0} late", [label]) : label;
}
</script>

<template>
	<div class="grid gap-x-6 gap-y-5 pt-1 md:min-h-96 md:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
		<section class="flex min-w-0 flex-col gap-3">
			<div v-if="!data" class="flex h-40 items-center justify-center">
				<LoadingIndicator class="size-5 text-ink-gray-5" />
			</div>
			<template v-else>
				<Select
					v-if="is_phone"
					v-model="tab"
					:options="phone_tabs"
					:aria-label="__('Show')"
				/>
				<div v-else class="flex flex-wrap items-center justify-between gap-2">
					<div class="min-w-0 max-w-full overflow-x-auto">
						<TabButtons v-model="tab" :options="tabs">
							<template #suffix="{ button }">
								<Badge
									v-if="button.value === 'overdue'"
									theme="red"
									variant="solid"
									size="sm"
									:label="String(button.count)"
								/>
								<span v-else class="text-sm text-ink-gray-5">{{
									button.count
								}}</span>
							</template>
						</TabButtons>
					</div>
					<Button
						v-if="data.scope === 'hiring'"
						variant="ghost"
						size="sm"
						class="ml-auto shrink-0"
						icon="lucide-square-kanban"
						:label="__('Open Hiring Pipeline')"
						:tooltip="__('Open Hiring Pipeline')"
						@click="go_to_openings"
					/>
				</div>

				<p v-if="!shown.length" class="py-10 text-center text-sm text-ink-gray-5">
					{{ __("Nothing needs you right now") }}
				</p>
				<div v-else ref="list_box">
					<List :columns="['auto', 'minmax(0,1fr)', 'auto']" class="list-row-px-2">
						<ListRows :items="rows" v-slot="{ item }">
							<ListRow @click="open(item)">
								<ListCell>
									<Avatar :label="item.applicant_name" size="md" />
								</ListCell>
								<ListCell class="py-2">
									<div class="flex min-w-0 flex-col gap-0.5">
										<div class="flex min-w-0 items-center gap-2">
											<span
												class="truncate text-sm font-medium text-ink-gray-8"
											>
												{{ item.applicant_name }}
											</span>
											<Badge
												class="shrink-0"
												:theme="item.overdue ? 'red' : 'gray'"
												size="sm"
												:label="KINDS[item.kind]"
											/>
										</div>
										<span class="truncate text-xs text-ink-gray-5">
											<!-- on a phone the wait moves here, so the name keeps its room -->
											<span
												class="sm:hidden"
												:class="item.overdue ? 'text-ink-red-7' : ''"
											>
												{{ when(item) }} ·
											</span>
											{{
												(is_phone
													? [item.opening_title]
													: [item.opening_title, item.detail]
												)
													.filter(Boolean)
													.join(" · ")
											}}
										</span>
									</div>
								</ListCell>
								<ListCell>
									<span class="flex items-center gap-2">
										<span
											class="hidden whitespace-nowrap text-xs sm:inline"
											:class="
												item.overdue ? 'text-ink-red-7' : 'text-ink-gray-5'
											"
										>
											{{ when(item) }}
										</span>
										<span
											class="lucide-chevron-right size-4 text-ink-gray-4"
											aria-hidden="true"
										/>
									</span>
								</ListCell>
							</ListRow>
						</ListRows>
					</List>
				</div>
				<Button
					v-if="hidden"
					variant="ghost"
					size="sm"
					class="self-start"
					:label="__('Show {0} more', [Math.min(hidden, MORE_ROWS)])"
					@click="extra += MORE_ROWS"
				/>
				<p v-if="!hidden && not_sent" class="px-2 text-xs text-ink-gray-5">
					{{ __("{0} more in the Hiring Pipeline", [not_sent]) }}
				</p>
			</template>
		</section>
		<!-- the side column: under the list on a phone, beside it on a wide screen -->
		<!-- on a wide screen the side column takes the list's height and scrolls inside it, so both end
		on the same line whatever each holds; on a phone it follows the list -->
		<div
			class="relative min-w-0 border-t border-outline-gray-1 pt-4 md:border-l md:border-t-0 md:pt-0"
		>
			<UpcomingInterviews class="md:absolute md:inset-0 md:overflow-y-auto md:pl-6" />
		</div>
	</div>
</template>
