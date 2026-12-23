<script setup>
import { computed, onMounted, ref } from "vue";
import { Badge, Button, Dropdown, LoadingIndicator, TabButtons, TextInput } from "frappe-ui";
import { List, ListCell, ListRow, ListRows } from "frappe-ui/list";
import { __ } from "../../translate.js";
import BoardEmbed from "./BoardEmbed.vue";
import BoardFilters from "./BoardFilters.vue";
import {
	OVERVIEW_API,
	call,
	frappe,
	get_view_options,
	is_phone,
	go_to,
	hiring,
	keep_view,
} from "../utils.js";

const props = defineProps({
	view: { type: String, default: null },
});
const emit = defineEmits(["actions"]);

// desk's page head takes only a menu from an island, so the page's actions live there
onMounted(() =>
	emit("actions", [
		{ label: __("New opening"), onClick: () => frappe().new_doc("Job Opening") },
	]),
);

const openings = ref(null);
const search = ref("");
const department = ref(null);
const location = ref(null);
const sort = ref("attention");
const show_closed = ref(false);

const view = ref(props.view === "board" ? "board" : "list");
const view_options = computed(() => get_view_options(is_phone.value));
const board_search = ref("");
const board_source = ref(null);
const board_group = ref("job_title");
const group_options = ref([]);

function switch_view(next) {
	view.value = next;
	keep_view(next);
}

onMounted(async () => {
	openings.value = (await call(`${OVERVIEW_API}.get_overview`, {}, "GET")).openings;
});

// a closed opening stays listed while candidates are still interviewing or holding an offer
const is_live = (opening) => opening.status === "Open" || opening.active > 0;

const SORTS = {
	attention: { label: __("Needs attention"), compare: null },
	newest: { label: __("Newest"), compare: (a, b) => (a.creation < b.creation ? 1 : -1) },
	closing: {
		label: __("Closing soonest"),
		compare: (a, b) => ((a.closes_on || "9999") > (b.closes_on || "9999") ? 1 : -1),
	},
};

function matches(opening) {
	const text = search.value.trim().toLowerCase();
	return (
		(!text || opening.job_title.toLowerCase().includes(text)) &&
		(!department.value || opening.department === department.value) &&
		(!location.value || opening.location === location.value)
	);
}

function arrange(rows) {
	const filtered = rows.filter(matches);
	const compare = SORTS[sort.value].compare;
	return compare ? [...filtered].sort(compare) : filtered;
}

const listed = computed(() => arrange((openings.value || []).filter(is_live)));
const closed = computed(() => arrange((openings.value || []).filter((o) => !is_live(o))));
const open_count = computed(
	() => (openings.value || []).filter((o) => o.status === "Open").length,
);
const is_filtered = computed(() => Boolean(search.value || department.value || location.value));

const FILTERS = { department, location };

function values_of(field) {
	return [...new Set((openings.value || []).map((o) => o[field]).filter(Boolean))].sort();
}

function filter_options(field, all_label) {
	const model = FILTERS[field];
	return [
		{ label: all_label, onClick: () => (model.value = null) },
		...values_of(field).map((value) => ({
			label: value,
			onClick: () => (model.value = value),
		})),
	];
}

const sort_options = computed(() =>
	Object.entries(SORTS).map(([value, { label }]) => ({
		label,
		onClick: () => (sort.value = value),
	})),
);

/** "Closes in 3 days" for an open opening closing within a week, else nothing. */
function closing_label(opening) {
	if (opening.status !== "Open" || !opening.closes_on) return null;
	const days = frappe().datetime.get_day_diff(opening.closes_on, frappe().datetime.get_today());
	if (days < 0 || days > hiring().CLOSING_SOON_DAYS) return null;
	return hiring().get_closing_label(days);
}

function subtitle(opening) {
	return [opening.department, opening.location].filter(Boolean).join(" · ");
}

function clear_filters() {
	search.value = "";
	department.value = null;
	location.value = null;
}
</script>

<template>
	<div class="flex h-full flex-col">
		<template v-if="view === 'board'">
			<div class="flex items-center gap-2 border-b border-outline-gray-1 px-3 py-3 sm:px-5">
				<div class="min-w-0 flex-1">
					<BoardFilters
						v-model:search="board_search"
						v-model:source="board_source"
						v-model:group="board_group"
						:group_options="group_options"
					/>
				</div>
				<TabButtons
					class="shrink-0"
					:model-value="view"
					:options="view_options"
					@update:model-value="switch_view"
				/>
			</div>
			<BoardEmbed
				:search="board_search"
				:source="board_source"
				:group="board_group"
				@ready="(board) => (group_options = board.group_by_options)"
			/>
		</template>

		<div v-else class="min-h-0 flex-1 overflow-y-auto">
			<div class="mx-auto w-full max-w-3xl px-4 pb-12 pt-5 sm:px-6 sm:pt-8">
				<div class="flex items-start gap-3">
					<div class="min-w-0">
						<div class="flex items-center gap-2">
							<h2 class="text-sm font-semibold text-ink-gray-9">
								{{ __("Openings") }}
							</h2>
							<Badge v-if="openings" :label="String(open_count)" />
						</div>
						<p class="mt-1 text-sm text-ink-gray-6">
							{{ __("Select an opening to see its pipeline.") }}
						</p>
					</div>
					<div class="ml-auto flex shrink-0 items-center gap-2">
						<TabButtons
							:model-value="view"
							:options="view_options"
							@update:model-value="switch_view"
						/>
					</div>
				</div>

				<div class="mt-4 flex flex-wrap items-center gap-2">
					<TextInput
						v-model="search"
						class="w-full sm:w-auto sm:min-w-0 sm:flex-1"
						:placeholder="__('Search openings')"
						:debounce="200"
					/>
					<Dropdown :options="filter_options('department', __('All departments'))">
						<Button
							:label="department || __('Department')"
							icon-right="lucide-chevron-down"
						/>
					</Dropdown>
					<Dropdown :options="filter_options('location', __('All locations'))">
						<Button
							:label="location || __('Location')"
							icon-right="lucide-chevron-down"
						/>
					</Dropdown>
					<Dropdown :options="sort_options" align="end">
						<Button icon="lucide-arrow-up-down" :tooltip="SORTS[sort].label" />
					</Dropdown>
				</div>

				<div v-if="!openings" class="flex justify-center py-16">
					<LoadingIndicator class="size-5 text-ink-gray-5" />
				</div>

				<template v-else>
					<div
						v-if="listed.length"
						class="mt-3 rounded-6 border border-outline-gray-2 px-1 py-1"
					>
						<List :columns="['minmax(0,1fr)', 'auto']" class="list-row-px-3">
							<ListRows :items="listed" v-slot="{ item }">
								<ListRow @click="go_to(item.name, item.needs_you?.status)">
									<ListCell class="py-2.5">
										<div class="flex min-w-0 flex-col">
											<span
												class="truncate text-sm font-medium text-ink-gray-8"
											>
												{{ item.job_title }}
											</span>
											<span class="mt-1 truncate text-xs text-ink-gray-5">
												{{ subtitle(item) }}
											</span>
											<div
												v-if="closing_label(item) || item.needs_you"
												class="mt-1.5 flex flex-wrap items-center gap-2 sm:hidden"
											>
												<Badge
													v-if="closing_label(item)"
													:label="closing_label(item)"
													theme="amber"
												/>
												<span
													v-if="item.needs_you"
													class="text-xs text-ink-amber-7"
												>
													{{ item.needs_you.label }}
												</span>
											</div>
										</div>
									</ListCell>
									<ListCell class="hidden gap-3 sm:flex">
										<Badge
											v-if="closing_label(item)"
											:label="closing_label(item)"
											theme="amber"
										/>
										<span
											v-if="item.needs_you"
											class="whitespace-nowrap text-sm text-ink-amber-7"
										>
											{{ item.needs_you.label }}
										</span>
									</ListCell>
								</ListRow>
							</ListRows>
						</List>
					</div>

					<div
						v-else
						class="mt-3 flex flex-col items-center gap-3 rounded-6 border border-dashed border-outline-gray-2 py-12 text-center"
					>
						<p class="text-sm text-ink-gray-6">
							{{ is_filtered ? __("No openings match.") : __("No open roles yet.") }}
						</p>
						<Button
							v-if="is_filtered"
							:label="__('Clear filters')"
							@click="clear_filters"
						/>
					</div>

					<template v-if="closed.length">
						<Button
							class="mt-3"
							variant="ghost"
							:label="__('Show closed')"
							:icon-right="show_closed ? 'lucide-chevron-up' : 'lucide-chevron-down'"
							@click="show_closed = !show_closed"
						/>
						<div
							v-if="show_closed"
							class="mt-2 rounded-6 border border-outline-gray-2 px-1 py-1"
						>
							<List :columns="['minmax(0,1fr)', 'auto']" class="list-row-px-3">
								<ListRows :items="closed" v-slot="{ item }">
									<ListRow @click="go_to(item.name)">
										<ListCell class="py-2.5">
											<div class="flex min-w-0 flex-col">
												<span
													class="truncate text-sm font-medium text-ink-gray-6"
												>
													{{ item.job_title }}
												</span>
												<span
													class="mt-1 truncate text-xs text-ink-gray-5"
												>
													{{ subtitle(item) }}
												</span>
											</div>
										</ListCell>
										<ListCell />
									</ListRow>
								</ListRows>
							</List>
						</div>
					</template>
				</template>
			</div>
		</div>
	</div>
</template>
