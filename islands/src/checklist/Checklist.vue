<template>
	<section ref="sectionRef">
		<div class="flex items-baseline justify-between gap-4 px-2">
			<span class="min-w-0 truncate text-base font-semibold text-ink-gray-9">{{
				title
			}}</span>
			<span class="whitespace-nowrap text-base tabular-nums text-ink-gray-5">{{
				count
			}}</span>
		</div>
		<div v-if="progress.total" class="mx-2 mb-2 mt-3">
			<Progress :value="percent" size="md" />
		</div>
		<div>
			<ChecklistItem
				v-for="item in ordered"
				:key="item.id"
				:item="item"
				:sortable="Boolean(onReorder)"
				:dragging="item.id === draggingId"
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
				class="m-0 flex min-h-10 cursor-text items-center gap-3 rounded-4 px-2 hover:bg-surface-gray-1"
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
import { Progress } from "frappe-ui";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import LucidePlus from "~icons/lucide/plus";

import { __ } from "../translate.js";
import ChecklistItem from "./ChecklistItem.vue";

const props = defineProps({
	title: { type: String, default: "" },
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

const progress = computed(() => {
	return {
		total: props.items.length,
		done: props.items.filter((item) => item.done).length,
		skipped: props.items.filter((item) => !item.done && item.skipped).length,
	};
});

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
	return ordered.value.map((item) => item.id);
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
	reorder(next);
}

function dragOver(id) {
	if (!draggingId.value || draggingId.value === id) return;
	const next = ids();
	const from = next.indexOf(draggingId.value);
	next.splice(next.indexOf(id), 0, ...next.splice(from, 1));
	order.value = next;
}

function dragEnd() {
	draggingId.value = null;
	reorder(ids());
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

onMounted(() => {
	sectionRef.value.getRootNode().addEventListener("mousedown", keepFocusInComboboxSearch, true);
});

onBeforeUnmount(() => {
	sectionRef.value
		?.getRootNode()
		.removeEventListener("mousedown", keepFocusInComboboxSearch, true);
});

function cancelAdd(input) {
	newLabel.value = "";
	input.blur();
}
</script>
