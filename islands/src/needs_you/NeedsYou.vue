<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { Avatar, Badge, Button, LoadingIndicator, TabButtons } from "frappe-ui";
import { List, ListCell, ListRow, ListRows } from "frappe-ui/list";
import { __ } from "../translate.js";
import {
	OVERVIEW_API,
	call,
	frappe,
	go_to_openings,
	hiring,
	time_label,
} from "../hiring/utils.js";

/**
 * What waits on the signed-in user, for the Recruitment home. Desk draws this inside the Needs You
 * card's frame, which gives the label and the menu. HR gets every open opening's work; an interviewer
 * gets the feedback they owe and the interviews they sit on.
 */
defineProps({
	onActions: { type: Function, default: null },
});

const FIRST_ROWS = 8;
const FEWEST_ROWS = 4;
// a row of the list, for the least height the list keeps when the next block is short
const ROW_HEIGHT = 48;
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
const root = ref(null);
const scroller = ref(null);
// the height of the space beside the next block in the row, or null when nothing sits beside the list
const fill_height = ref(null);
const visible = ref(FIRST_ROWS);
watch(tab, () => {
	visible.value = FIRST_ROWS;
	if (scroller.value) scroller.value.scrollTop = 0;
});

let observer;
onMounted(async () => {
	data.value = await call(`${OVERVIEW_API}.get_needs_you_items`, {}, "GET");
	await nextTick();
	observe();
});
onBeforeUnmount(() => observer?.disconnect());

/**
 * Desk makes the blocks of a row as tall as the tallest one. Rather than leave a gap under the list,
 * the list scrolls in exactly the space beside the next block, and is measured again whenever either
 * block changes size. With nothing beside it, as on a phone, it shows a few rows and a Show more.
 */
function observe() {
	const mine = get_island();
	if (!mine || !window.ResizeObserver) return;
	observer = new ResizeObserver(fit);
	observer.observe(mine);
	for (const other of row_neighbours(mine)) observer.observe(other);
	fit();
}

function get_island() {
	return root.value?.getRootNode()?.host?.closest(".number-card-island");
}

function row_neighbours(mine) {
	const block = mine.closest(".ce-block");
	if (!block) return [];
	return [...block.parentElement.querySelectorAll(".number-card-island")].filter(
		(other) =>
			other !== mine && Math.abs(other.closest(".ce-block").offsetTop - block.offsetTop) < 4,
	);
}

function fit() {
	const mine = get_island();
	const neighbours = mine ? row_neighbours(mine) : [];
	if (!neighbours.length || !scroller.value) {
		fill_height.value = null;
		return;
	}
	const bottom = Math.max(...neighbours.map((el) => el.getBoundingClientRect().bottom));
	const height = Math.floor(bottom - scroller.value.getBoundingClientRect().top);
	fill_height.value = Math.max(height, FEWEST_ROWS * ROW_HEIGHT);
}

const items = computed(() => data.value?.items || []);
const overdue = computed(() => items.value.filter((item) => item.overdue));

const tabs = computed(() => {
	const count = (group) => items.value.filter((item) => item.group === group).length;
	const options = [{ value: "all", label: __("All"), count: items.value.length }];
	// no Overdue tab while nothing is late, so the page stays calm
	if (overdue.value.length) {
		options.push({ value: "overdue", label: __("Overdue"), count: overdue.value.length });
	}
	for (const [value, label] of GROUPS[data.value?.scope] || []) {
		options.push({ value, label, count: count(value) });
	}
	return options;
});

const rows = computed(() =>
	fill_height.value ? shown.value : shown.value.slice(0, visible.value),
);
const hidden = computed(() =>
	fill_height.value ? 0 : Math.max(shown.value.length - visible.value, 0),
);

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
	<div ref="root" class="flex flex-col gap-3 pt-1">
		<div v-if="!data" class="flex h-40 items-center justify-center">
			<LoadingIndicator class="size-5 text-ink-gray-5" />
		</div>
		<template v-else>
			<div class="flex flex-wrap items-center justify-between gap-2">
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
							<span v-else class="text-sm text-ink-gray-5">{{ button.count }}</span>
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
			<div
				v-else
				ref="scroller"
				class="overflow-y-auto"
				:style="fill_height ? { maxHeight: `${fill_height}px` } : null"
			>
				<List :columns="['auto', 'minmax(0,1fr)', 'auto']" class="list-row-px-2">
					<ListRows :items="rows" v-slot="{ item }">
						<ListRow @click="open(item)">
							<ListCell>
								<Avatar :label="item.applicant_name" size="md" />
							</ListCell>
							<ListCell class="py-2">
								<div class="flex min-w-0 flex-col gap-0.5">
									<div class="flex min-w-0 items-center gap-2">
										<span class="truncate text-sm font-medium text-ink-gray-8">
											{{ item.applicant_name }}
										</span>
										<Badge
											:theme="item.overdue ? 'red' : 'gray'"
											size="sm"
											:label="KINDS[item.kind]"
										/>
									</div>
									<span class="truncate text-xs text-ink-gray-5">
										{{
											[item.opening_title, item.detail]
												.filter(Boolean)
												.join(" · ")
										}}
									</span>
								</div>
							</ListCell>
							<ListCell>
								<span class="flex items-center gap-2">
									<span
										class="whitespace-nowrap text-xs"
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
				@click="visible += MORE_ROWS"
			/>
		</template>
	</div>
</template>
