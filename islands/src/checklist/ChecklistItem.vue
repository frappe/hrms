<template>
	<div
		class="group relative flex min-h-10 items-center gap-3 rounded-4 px-2 py-1.5 hover:bg-surface-gray-1"
		:class="{ 'opacity-40': dragging }"
		:draggable="draggable || null"
		@dragstart="dragStart"
		@dragover.prevent="emit('drag-over')"
		@dragend="dragEnd"
	>
		<button
			v-if="sortable"
			type="button"
			class="absolute -left-3 top-1.5 flex h-7 w-3 cursor-grab items-center justify-center rounded-1 text-ink-gray-4 opacity-0 focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 group-hover:opacity-100"
			:aria-label="__('Move')"
			@pointerdown="draggable = true"
			@pointerup="draggable = false"
			@keydown.up.prevent="emit('move', -1)"
			@keydown.down.prevent="emit('move', 1)"
		>
			<LucideGripVertical class="size-3" />
		</button>

		<Tooltip :text="markerTip" :disabled="!markerTip">
			<span class="flex size-4 shrink-0 items-center justify-center">
				<LucideLock
					v-if="lockReason"
					class="size-4 text-ink-gray-4"
					:aria-label="lockReason"
				/>
				<Checkbox
					v-else
					:model-value="checked"
					:disabled="!item.onToggleDone"
					:aria-label="item.label"
					@update:model-value="toggleDone"
				/>
			</span>
		</Tooltip>

		<Tooltip :text="item.description" :disabled="!item.description">
			<span class="min-w-0 flex-1 truncate text-base" :class="labelClass">{{
				item.label
			}}</span>
		</Tooltip>

		<div class="flex shrink-0 items-center gap-3">
			<template v-if="!finished">
				<Badge
					v-if="item.status"
					:label="STATUS_LABELS[item.status]"
					:theme="item.status === 'stuck' ? 'red' : 'amber'"
					variant="outline"
					size="lg"
				/>
				<Badge
					v-if="item.badge"
					:label="item.badge.label"
					:theme="item.badge.theme"
					variant="outline"
					size="lg"
				/>
				<span
					v-if="item.value"
					class="max-w-48 truncate text-base text-ink-gray-5"
					:title="item.value"
					>{{ item.value }}</span
				>
			</template>

			<DatePicker
				v-if="canSetDueDate"
				:model-value="item.due_date || ''"
				align="end"
				@update:model-value="setDueDate"
			>
				<template #trigger="{ setOpen, open: pickerOpen }">
					<Button
						v-if="item.due_date_label"
						variant="ghost"
						:class="dueClass"
						:label="item.due_date_label"
						:tooltip="item.due_date_title"
						@click="setOpen(!pickerOpen)"
					/>
					<Button
						v-else
						variant="ghost"
						:icon="LucideCalendar"
						:tooltip="__('Set due date')"
						:aria-label="__('Set due date')"
						:class="pickerOpen ? '' : onHoverOnly"
						@click="setOpen(!pickerOpen)"
					/>
				</template>
				<template v-if="item.due_date" #actions="{ clear }">
					<Button variant="ghost" :label="__('Clear')" @click="clear" />
				</template>
			</DatePicker>
			<span
				v-else-if="item.due_date_label"
				class="whitespace-nowrap text-base"
				:class="dueClass"
				:title="item.due_date_title"
				>{{ item.due_date_label }}</span
			>

			<Combobox
				v-if="canAssign"
				trigger="button"
				:model-value="item.assignee?.value ?? null"
				:options="userOptions"
				:filterable="false"
				:loading="searching"
				:placeholder="__('Set assignee')"
				@update:model-value="assign"
				@update:query="search"
				@update:open="openAssign"
			>
				<template #trigger>
					<Button
						v-if="showAssignee"
						variant="ghost"
						class="!text-ink-gray-5"
						:label="item.assignee.label"
						:tooltip="assigneeTitle"
					>
						<template #prefix>
							<Avatar
								:label="item.assignee.label"
								:image="item.assignee.image"
								size="sm"
							/>
						</template>
					</Button>
					<Button
						v-else
						variant="ghost"
						:icon="LucideUserPlus"
						:tooltip="assigneeTitle"
						:aria-label="assigneeTitle"
						:class="assigning ? '' : onHoverOnly"
					/>
				</template>
				<template #item-prefix="{ item: option }">
					<Avatar :label="option.label" :image="option.image" size="sm" />
				</template>
				<template v-if="item.assignee" #footer="{ clear, close }">
					<Button
						class="w-full !justify-start"
						variant="ghost"
						:label="__('Unassign')"
						@click="clear(), close()"
					/>
				</template>
			</Combobox>
			<span
				v-else-if="showAssignee"
				class="flex items-center gap-1.5 whitespace-nowrap text-base text-ink-gray-5"
				:title="assigneeTitle"
			>
				<Avatar :label="item.assignee.label" :image="item.assignee.image" size="sm" />
				{{ item.assignee.label }}
			</span>

			<template v-if="!finished">
				<Button
					v-for="action in item.actions"
					:key="action.label"
					variant="subtle"
					:label="action.label"
					:disabled="Boolean(lockReason) || Boolean(action.disabled)"
					@click="call(action.onClick)"
				/>
			</template>
			<template v-else-if="item.done">
				<Button
					v-for="action in item.actions"
					:key="action.label"
					variant="ghost"
					class="!text-ink-gray-5"
					:class="onHover"
					:label="item.value || action.label"
					:icon-right="LucideArrowUpRight"
					@click="call(action.onClick)"
				/>
			</template>
			<span v-else class="text-base text-ink-gray-4">{{ __("Skipped") }}</span>

			<Dropdown v-if="moreOptions.length" :options="moreOptions" align="end">
				<Button
					variant="ghost"
					:icon="LucideEllipsis"
					:aria-label="__('More')"
					:class="onHover"
				/>
			</Dropdown>
			<span v-else class="size-7 shrink-0" />
		</div>
	</div>
</template>

<script setup>
import {
	Avatar,
	Badge,
	Button,
	Checkbox,
	Combobox,
	DatePicker,
	Dropdown,
	Tooltip,
} from "frappe-ui";
import { computed, ref } from "vue";
import LucideArrowUpRight from "~icons/lucide/arrow-up-right";
import LucideCalendar from "~icons/lucide/calendar";
import LucideCircleAlert from "~icons/lucide/circle-alert";
import LucideCircleDashed from "~icons/lucide/circle-dashed";
import LucideCircleDot from "~icons/lucide/circle-dot";
import LucideCircleSlash from "~icons/lucide/circle-slash";
import LucideEllipsis from "~icons/lucide/ellipsis";
import LucideGripVertical from "~icons/lucide/grip-vertical";
import LucideLock from "~icons/lucide/lock";
import LucideTrash2 from "~icons/lucide/trash-2";
import LucideUndo2 from "~icons/lucide/undo-2";
import LucideUserPlus from "~icons/lucide/user-plus";

import { __ } from "../translate.js";
import { isFinished } from "./item.js";

const STATUS_LABELS = { in_progress: __("In Progress"), stuck: __("Stuck") };
const STATUS_ICONS = { in_progress: LucideCircleDot, stuck: LucideCircleAlert };

const onHover =
	"opacity-0 group-hover:opacity-100 focus-visible:opacity-100 data-[state=open]:opacity-100";
const onHoverOnly = "hidden group-focus-within:inline-flex group-hover:inline-flex";

const props = defineProps({
	item: { type: Object, required: true },
	sortable: Boolean,
	dragging: Boolean,
	canSetStatus: Boolean,
	canAssign: Boolean,
	canSetDueDate: Boolean,
	canRemove: Boolean,
	searchUsers: { type: Function, default: null },
	onStatus: { type: Function, default: null },
	onAssign: { type: Function, default: null },
	onDueDate: { type: Function, default: null },
	onSkip: { type: Function, default: null },
	onUnskip: { type: Function, default: null },
	onRemove: { type: Function, default: null },
});

const emit = defineEmits(["move", "drag-start", "drag-over", "drag-end"]);

const draggable = ref(false);
const searching = ref(false);
const searchResults = ref([]);
const checking = ref(null);
const assigning = ref(false);

const finished = computed(() => isFinished(props.item));
const lockReason = computed(() => (finished.value ? null : props.item.locked));
const checked = computed(() => checking.value ?? props.item.done);

const markerTip = computed(() => {
	if (lockReason.value) return lockReason.value;
	if (props.item.onToggleDone || props.item.skipped) return "";
	return props.item.actions?.length ? __("Completed by its own record") : "";
});

const labelClass = computed(() => {
	if (props.item.done) return "text-ink-gray-5 line-through decoration-outline-gray-4";
	if (props.item.skipped) return "text-ink-gray-4";
	if (lockReason.value) return "text-ink-gray-5";
	return "text-ink-gray-8";
});

const dueClass = computed(() =>
	props.item.overdue ? "font-medium !text-ink-gray-9" : "!text-ink-gray-5",
);

const showAssignee = computed(() => Boolean(props.item.assignee && !props.item.assignee.mine));

const assigneeTitle = computed(() => {
	const assignee = props.item.assignee;
	if (assignee) return assignee.description || assignee.label;
	return props.canAssign ? __("Set assignee") : __("Unassigned");
});

const moreOptions = computed(() => {
	const item = props.item;
	const options = [];
	if (props.canSetStatus && !finished.value) {
		for (const status of ["in_progress", "stuck"]) {
			if (status === item.status) continue;
			options.push({
				label: STATUS_LABELS[status],
				icon: STATUS_ICONS[status],
				onClick: () => call(props.onStatus, status),
			});
		}
		if (item.status) {
			options.push({
				label: __("Clear status"),
				icon: LucideCircleDashed,
				onClick: () => call(props.onStatus, null),
			});
		}
	}
	if (item.skippable && !item.done) {
		options.push(
			item.skipped
				? {
						label: __("Don't skip"),
						icon: LucideUndo2,
						onClick: () => call(props.onUnskip),
				  }
				: {
						label: __("Skip"),
						icon: LucideCircleSlash,
						onClick: () => call(props.onSkip),
				  },
		);
	}
	if (item.removable && props.canRemove) {
		options.push({
			label: __("Remove"),
			icon: LucideTrash2,
			onClick: () => call(props.onRemove),
		});
	}
	return options;
});

const userOptions = computed(() => {
	const assignee = props.item.assignee;
	const results = searchResults.value.filter((option) => option.value !== assignee?.value);
	return assignee ? [assignee, ...results] : results;
});

function call(handler, ...args) {
	return Promise.resolve(handler?.(...args)).catch(() => {});
}

function toggleDone(value) {
	checking.value = Boolean(value);
	call(props.item.onToggleDone).finally(() => (checking.value = null));
}

function openAssign(isOpen) {
	assigning.value = isOpen;
	if (isOpen) search("");
}

function assign(user) {
	if ((user || null) === (props.item.assignee?.value ?? null)) return;
	call(props.onAssign, user || null);
}

function setDueDate(date) {
	if ((date || null) === (props.item.due_date || null)) return;
	call(props.onDueDate, date || null);
}

let lastQuery = null;
function search(query) {
	if (!props.searchUsers || query === lastQuery) return;
	lastQuery = query;
	searching.value = true;
	Promise.resolve(props.searchUsers(query))
		.then((options) => {
			if (query === lastQuery) searchResults.value = options || [];
		})
		.finally(() => {
			if (query === lastQuery) searching.value = false;
		});
}

function dragStart(event) {
	if (!draggable.value) return event.preventDefault();
	event.dataTransfer.effectAllowed = "move";
	emit("drag-start");
}

function dragEnd() {
	draggable.value = false;
	emit("drag-end");
}
</script>
