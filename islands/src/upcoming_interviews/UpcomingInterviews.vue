<script setup>
import { computed, onMounted, ref } from "vue";
import { Button, LoadingIndicator } from "frappe-ui";
import { __ } from "../translate.js";
import {
	OVERVIEW_API,
	call,
	frappe,
	go_to_openings,
	hiring,
	short_date,
	time_label,
} from "../hiring/utils.js";

/**
 * The next interviews by day and, for HR, the open roles, for the Recruitment home. Desk draws this
 * inside the Upcoming Interviews card's frame, which gives the label and the menu. An interviewer gets
 * only the interviews they sit on.
 */
defineProps({
	onActions: { type: Function, default: null },
});

// short enough that the Needs You block beside it sets the row's height
const INTERVIEWS_SHOWN = 4;
const ROLES_SHOWN = 3;
const data = ref(null);
const openings = ref([]);

onMounted(async () => {
	data.value = await call(
		`${OVERVIEW_API}.get_upcoming_interviews`,
		{ limit: INTERVIEWS_SHOWN },
		"GET",
	);
	if (data.value.can_read_applicants) {
		const overview = await call(`${OVERVIEW_API}.get_overview`, {}, "GET");
		openings.value = overview.openings.filter((row) => row.status === "Open");
	}
});

/** Interviews grouped under "Today", "Tomorrow", else "Sat 26 Dec". */
const days = computed(() => {
	const groups = [];
	for (const row of data.value?.interviews || []) {
		const label = day_label(row.scheduled_on);
		if (groups.at(-1)?.label !== label) groups.push({ label, rows: [] });
		groups.at(-1).rows.push(row);
	}
	return groups;
});

function day_label(date) {
	const day = window.moment(date);
	if (day.isSame(window.moment(), "day")) return __("Today");
	if (day.isSame(window.moment().add(1, "day"), "day")) return __("Tomorrow");
	return day.format("ddd D MMM");
}

function open_interview(row) {
	if (row.job_opening) {
		frappe().set_route(
			hiring().get_pipeline_route(row.job_opening, row.status, row.job_applicant),
		);
	} else {
		frappe().set_route("Form", "Interview", row.name);
	}
}

function view_all() {
	frappe().set_route("List", "Interview", {
		scheduled_on: [">=", frappe().datetime.get_today()],
		status: ["!=", "Cancelled"],
	});
}

function open_role(row) {
	frappe().set_route(hiring().get_pipeline_route(row.name, row.attention_status || "Applied"));
}

function more_label(count) {
	return count === 1 ? __("1 more interview") : __("{0} more interviews", [count]);
}

function hired_label(row) {
	return row.hired >= row.vacancies
		? __("Filled")
		: __("{0} of {1} hired", [row.hired, row.vacancies]);
}

function role_facts(row) {
	const facts = [__("{0} applicants", [row.applicants])];
	facts.push(
		row.closes_on ? __("closes {0}", [short_date(row.closes_on)]) : __("no closing date"),
	);
	return facts.join(" · ");
}
</script>

<template>
	<div class="flex flex-col gap-4 pt-1">
		<div v-if="!data" class="flex h-40 items-center justify-center">
			<LoadingIndicator class="size-5 text-ink-gray-5" />
		</div>
		<template v-else>
			<section class="flex flex-col gap-1">
				<p v-if="!days.length" class="py-6 text-center text-sm text-ink-gray-5">
					{{ __("No interviews in the next 7 days") }}
				</p>
				<div v-for="day in days" :key="day.label" class="flex flex-col">
					<span class="px-1 pb-1 pt-2 text-xs font-medium text-ink-gray-5">{{
						day.label
					}}</span>
					<button
						v-for="row in day.rows"
						:key="row.name"
						type="button"
						class="flex gap-3 rounded px-1 py-1.5 text-left hover:bg-surface-gray-1"
						@click="open_interview(row)"
					>
						<span class="w-16 shrink-0 pt-px text-xs text-ink-gray-6">
							{{ time_label(row.from_time) }}
						</span>
						<span class="flex min-w-0 flex-col gap-0.5">
							<span class="truncate text-sm font-medium text-ink-gray-8">
								{{ row.applicant_name }}
							</span>
							<span class="truncate text-xs text-ink-gray-5">
								{{
									[row.interview_type, row.opening_title]
										.filter(Boolean)
										.join(" · ")
								}}
							</span>
						</span>
					</button>
				</div>
				<Button
					v-if="data.count > data.interviews.length"
					variant="ghost"
					size="sm"
					class="self-start"
					:label="more_label(data.count - data.interviews.length)"
					@click="view_all"
				/>
			</section>

			<section
				v-if="openings.length"
				class="flex flex-col border-t border-outline-gray-1 pt-3"
			>
				<div class="flex items-center justify-between px-1 pb-1">
					<h3 class="text-sm font-medium text-ink-gray-8">{{ __("Open roles") }}</h3>
					<Button
						variant="ghost"
						size="sm"
						:label="__('View all')"
						@click="go_to_openings"
					/>
				</div>
				<button
					v-for="row in openings.slice(0, ROLES_SHOWN)"
					:key="row.name"
					type="button"
					class="flex items-center justify-between gap-3 rounded px-1 py-2 text-left hover:bg-surface-gray-1"
					@click="open_role(row)"
				>
					<span class="flex min-w-0 flex-col gap-0.5">
						<span class="truncate text-sm font-medium text-ink-gray-8">{{
							row.job_title
						}}</span>
						<span class="truncate text-xs text-ink-gray-5">{{ role_facts(row) }}</span>
					</span>
					<span v-if="row.vacancies" class="shrink-0 text-xs text-ink-gray-6">
						{{ hired_label(row) }}
					</span>
				</button>
			</section>
		</template>
	</div>
</template>
