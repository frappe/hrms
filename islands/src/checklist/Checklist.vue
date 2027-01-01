<template>
	<section ref="sectionRef" class="-mx-2 mt-6">
		<div class="mb-3 flex flex-wrap items-center gap-x-3 gap-y-2.5 px-2">
			<span
				class="flex h-6 min-w-0 items-center truncate text-base font-semibold text-ink-gray-9"
				>{{ title }}</span
			>
			<!-- what needs attention, folded into the progress; click one to point those steps out -->
			<div v-if="counts.length" class="ml-auto flex h-6 shrink-0 items-center gap-0.5">
				<Button
					v-for="entry in counts"
					:key="entry.key"
					size="sm"
					:variant="highlight === entry.key ? 'subtle' : 'ghost'"
					:tooltip="entry.tooltip"
					:aria-label="entry.tooltip"
					:aria-pressed="highlight === entry.key"
					class="relative overflow-hidden !gap-1 !px-1.5 tabular-nums !text-ink-gray-7"
					@click="toggleHighlight(entry.key)"
				>
					<template #prefix>
						<component :is="entry.icon" class="size-3.5" :class="entry.iconClass" />
					</template>
					{{ entry.count }}
					<!-- drains while the highlight is on, so you can see it's about to clear -->
					<span
						v-if="highlight === entry.key"
						:key="highlightRun"
						aria-hidden="true"
						class="eo-countdown absolute inset-x-1 bottom-0 h-0.5 bg-ink-gray-4"
						:style="{ animationDuration: `${highlightFor}ms` }"
					/>
				</Button>
			</div>
			<div
				v-if="progress.total"
				class="flex h-6 shrink-0 items-center gap-2"
				:class="counts.length ? 'ml-2' : 'ml-auto'"
			>
				<svg
					aria-hidden="true"
					class="size-4 -rotate-90"
					viewBox="0 0 16 16"
					fill="none"
					stroke-width="2"
				>
					<circle cx="8" cy="8" r="6" class="stroke-current text-ink-gray-2" />
					<circle
						cx="8"
						cy="8"
						r="6"
						class="stroke-current text-ink-gray-7 transition-[stroke-dashoffset] duration-300"
						:stroke-dasharray="RING"
						:stroke-dashoffset="RING * (1 - percent / 100)"
						stroke-linecap="round"
					/>
				</svg>
				<span class="whitespace-nowrap text-base tabular-nums text-ink-gray-5">{{
					count
				}}</span>
			</div>
			<p v-if="description" class="-mt-1.5 basis-full text-base text-ink-gray-5">
				{{ description }}
			</p>
		</div>
		<div>
			<ChecklistItem
				v-for="{ item, depth, first, last } in tree"
				:key="item.id"
				:item="item"
				:depth="depth"
				:first-child="first"
				:last-child="last"
				:sortable="Boolean(onReorder) && depth === 0"
				class="eo-row"
				:class="highlightClass(item)"
				:wave="Boolean(highlight) && item.id in matchIndex"
				:data-item="item.id"
				:dragging="item.id === draggingId"
				:phone="phone"
				:expanded="expandedId === item.id"
				@toggle="expandedId = expandedId === item.id ? null : item.id"
				:can-set-status="Boolean(onStatusChange) && item.status_editable !== false"
				:can-assign="Boolean(onAssign) && item.assignable !== false"
				:can-set-due-date="Boolean(onDueDateChange)"
				:can-remove="Boolean(onRemove)"
				:search-users="searchUsers"
				@status="(status) => onStatusChange(item.id, status)"
				@assign="(user) => onAssign(item.id, user)"
				@due-date="(date) => onDueDateChange(item.id, date)"
				@skip="() => onSkip(item.id)"
				@unskip="() => onUnskip(item.id)"
				@remove="() => onRemove(item.id)"
				@move="(step) => move(item.id, step)"
				@drag-start="draggingId = item.id"
				@drag-over="() => dragOver(item.id)"
				@drag-end="dragEnd"
			/>
			<label
				v-if="onAdd"
				class="m-0 flex min-h-10 cursor-text items-center gap-3 rounded-4 px-2"
			>
				<LucidePlus class="size-4 shrink-0 text-ink-gray-4" />
				<input
					v-model="newLabel"
					type="text"
					class="h-7 min-w-0 flex-1 border-0 bg-transparent p-0 text-base text-ink-gray-8 outline-none ring-0 placeholder:text-ink-gray-5 focus:ring-0"
					:placeholder="addLabel"
					:aria-label="addLabel"
					:readonly="adding"
					@keydown.enter.prevent="add($event.target)"
					@keydown.esc="cancelAdd($event.target)"
				/>
			</label>
		</div>
	</section>
</template>

<script setup>
import { Button } from "frappe-ui";
import LucideCircleAlert from "~icons/lucide/circle-alert";
import LucideCircleDot from "~icons/lucide/circle-dot";
import LucideCircleSlash from "~icons/lucide/circle-slash";
import LucideClock from "~icons/lucide/clock";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import LucidePlus from "~icons/lucide/plus";

import { __ } from "../translate.js";
import ChecklistItem from "./ChecklistItem.vue";

const props = defineProps({
	title: { type: String, default: "" },
	description: { type: String, default: "" },
	items: { type: Array, default: () => [] },
	addLabel: { type: String, default: () => __("Add item") },
	searchUsers: { type: Function, default: null },
	onAdd: { type: Function, default: null },
	onRemove: { type: Function, default: null },
	onReorder: { type: Function, default: null },
	onSkip: { type: Function, default: null },
	onUnskip: { type: Function, default: null },
	onAssign: { type: Function, default: null },
	onDueDateChange: { type: Function, default: null },
	onStatusChange: { type: Function, default: null },
});

const sectionRef = ref(null);
const order = ref(null);
const draggingId = ref(null);
const newLabel = ref("");
const adding = ref(false);

const ordered = computed(() => {
	if (!order.value) return props.items;
	const byId = new Map(props.items.map((item) => [item.id, item]));
	return order.value.map((id) => byId.get(id)).filter(Boolean);
});

// Steps that wait on another step sit under it, so the list reads top-down as a thread.
const tree = computed(() => {
	const items = ordered.value;
	const ids = new Set(items.map((item) => item.id));
	const children = new Map();
	for (const item of items) {
		if (!item.parent || !ids.has(item.parent)) continue;
		if (!children.has(item.parent)) children.set(item.parent, []);
		children.get(item.parent).push(item);
	}
	const rows = [];
	const seen = new Set();
	const visit = (item, depth, first, last) => {
		if (seen.has(item.id)) return;
		seen.add(item.id);
		rows.push({ item, depth, first, last });
		const kids = children.get(item.id) || [];
		kids.forEach((child, i) => visit(child, depth + 1, i === 0, i === kids.length - 1));
	};
	for (const item of items) {
		if (!item.parent || !ids.has(item.parent)) visit(item, 0, false);
	}
	// anything caught in a loop of dependencies still shows, at the top level
	for (const item of items) visit(item, 0, false);
	return rows;
});

const progress = computed(() => {
	return {
		total: props.items.length,
		done: props.items.filter((item) => item.done).length,
		skipped: props.items.filter((item) => !item.done && item.skipped).length,
	};
});

// Counts of what needs attention sit beside the progress. Clicking one points
// those steps out: the rest fade and their titles get a wavy underline.
const open = (item) => !item.done && !item.skipped;
const FILTERS = {
	stuck: {
		match: (item) => open(item) && item.status === "stuck",
		icon: LucideCircleAlert,
		iconClass: "text-ink-red-7",
		tooltip: (n) => (n === 1 ? __("1 stuck step") : __("{0} stuck steps", [n])),
	},
	in_progress: {
		match: (item) => open(item) && item.status === "in_progress",
		icon: LucideCircleDot,
		iconClass: "text-ink-amber-7",
		tooltip: (n) => (n === 1 ? __("1 step in progress") : __("{0} steps in progress", [n])),
	},
	overdue: {
		match: (item) => open(item) && item.overdue,
		icon: LucideClock,
		iconClass: "text-ink-red-7",
		tooltip: (n) => (n === 1 ? __("1 overdue step") : __("{0} overdue steps", [n])),
	},
	skipped: {
		match: (item) => !item.done && item.skipped,
		icon: LucideCircleSlash,
		iconClass: "text-ink-gray-5",
		tooltip: (n) => (n === 1 ? __("1 step skipped") : __("{0} steps skipped", [n])),
	},
};
// one step's details open at a time
const expandedId = ref(null);
const highlight = ref(null);
const highlightFor = ref(0);
const highlightRun = ref(0);
let highlightTimer = null;

const counts = computed(() =>
	Object.entries(FILTERS)
		.map(([key, filter]) => {
			const count = props.items.filter(filter.match).length;
			return (
				count && {
					key,
					count,
					icon: filter.icon,
					iconClass: filter.iconClass,
					tooltip: filter.tooltip(count),
				}
			);
		})
		.filter(Boolean),
);
// drop the highlight once nothing matches it any more
watch(counts, (list) => {
	if (highlight.value && !list.some((entry) => entry.key === highlight.value))
		highlight.value = null;
});

// A highlight clears itself. One or two steps are spotted at a glance, so it
// stays briefly; more steps take longer to scan, up to a ceiling.
function toggleHighlight(key) {
	clearTimeout(highlightTimer);
	if (highlight.value === key) {
		highlight.value = null;
		return;
	}
	const n = props.items.filter(FILTERS[key].match).length;
	highlight.value = key;
	highlightRun.value++;
	highlightFor.value = Math.min(1600 + n * 700, 6000);
	highlightTimer = setTimeout(() => (highlight.value = null), highlightFor.value);
	revealFirstMatch(key);
}

function revealFirstMatch(key) {
	const first = props.items.find(FILTERS[key].match);
	const row = first && sectionRef.value?.querySelector(`[data-item="${CSS.escape(first.id)}"]`);
	if (!row) return;
	const { top, bottom } = row.getBoundingClientRect();
	if (top < 80 || bottom > window.innerHeight)
		row.scrollIntoView({ behavior: "smooth", block: "center" });
}

const matchIndex = computed(() => {
	if (!highlight.value) return {};
	const ids = props.items.filter(FILTERS[highlight.value].match).map((item) => item.id);
	return Object.fromEntries(ids.map((id, i) => [id, i]));
});

function highlightClass(item) {
	if (!highlight.value) return null;
	return item.id in matchIndex.value ? "eo-lit" : "eo-dim";
}

// circumference of the r=6 progress ring
const RING = 2 * Math.PI * 6;
const percent = computed(() => {
	const { total, done, skipped } = progress.value;
	return total > skipped ? (done / (total - skipped)) * 100 : 100;
});

const count = computed(() => {
	const { total, done, skipped } = progress.value;
	return __("{0} of {1} done", [done, total - skipped]);
});

watch(
	() => props.items,
	() => {
		order.value = null;
	},
	{ immediate: true },
);

function ids() {
	return tree.value.filter((row) => row.depth === 0).map((row) => row.item.id);
}

// Top-level order in, full order out: each step followed by the steps under it.
function expand(topIds) {
	const under = new Map();
	let current = null;
	for (const row of tree.value) {
		if (row.depth === 0) current = row.item.id;
		else under.get(current)?.push(row.item.id) ?? under.set(current, [row.item.id]);
	}
	return topIds.flatMap((id) => [id, ...(under.get(id) || [])]);
}

function reorder(next) {
	const previous = props.items.map((item) => item.id);
	if (next.join() === previous.join()) {
		order.value = null;
		return;
	}
	order.value = next;
	Promise.resolve(props.onReorder?.(next)).catch(() => (order.value = null));
}

function move(id, step) {
	const next = ids();
	const from = next.indexOf(id);
	const to = from + step;
	if (to < 0 || to >= next.length) return;
	next.splice(to, 0, ...next.splice(from, 1));
	reorder(expand(next));
}

function dragOver(id) {
	if (!draggingId.value || draggingId.value === id) return;
	const next = ids();
	const from = next.indexOf(draggingId.value);
	const over = next.indexOf(id);
	if (from < 0 || over < 0) return;
	next.splice(over, 0, ...next.splice(from, 1));
	order.value = expand(next);
}

function dragEnd() {
	draggingId.value = null;
	reorder(expand(ids()));
}

function add(input) {
	const label = newLabel.value.trim();
	if (adding.value || !label) return;
	adding.value = true;
	Promise.resolve(props.onAdd?.(label))
		.then(() => (newLabel.value = ""))
		.catch(() => {})
		.finally(() => {
			adding.value = false;
			input.focus();
		});
}

function keepFocusInComboboxSearch(event) {
	if (event.target.closest?.('[role="listbox"]') && !event.target.closest("input")) {
		event.preventDefault();
	}
}

// Below Tailwind's sm breakpoint each step is one line and opens a bottom sheet.
const phoneQuery = window.matchMedia("(max-width: 639px)");
const phone = ref(phoneQuery.matches);
const onPhoneChange = (event) => (phone.value = event.matches);
phoneQuery.addEventListener("change", onPhoneChange);

onMounted(() => {
	sectionRef.value.getRootNode().addEventListener("mousedown", keepFocusInComboboxSearch, true);
});

onBeforeUnmount(() => {
	clearTimeout(highlightTimer);
	phoneQuery.removeEventListener("change", onPhoneChange);
	sectionRef.value
		?.getRootNode()
		.removeEventListener("mousedown", keepFocusInComboboxSearch, true);
});

function cancelAdd(input) {
	newLabel.value = "";
	input.blur();
}
</script>

<style scoped>
/* Highlighted steps keep full ink while the rest fade; their titles get a wavy underline. */
.eo-row {
	transition: opacity 300ms ease;
}
.eo-row.eo-dim {
	opacity: 0.35;
}
.eo-countdown {
	transform-origin: left;
	animation-name: eo-drain;
	animation-timing-function: linear;
	animation-fill-mode: forwards;
}
@keyframes eo-drain {
	from {
		transform: scaleX(1);
	}
	to {
		transform: scaleX(0);
	}
}
</style>
