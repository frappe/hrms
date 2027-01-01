<template>
	<div
		class="eo-row-shell group relative pl-2 pr-1.5"
		:class="{
			'opacity-40': dragging,
			'eo-tap': opens && !(expanded && !phone),
			'bg-surface-gray-1': expanded && !phone,
		}"
		:style="depth ? { paddingLeft: `${8 + depth * INDENT}px` } : null"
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

		<template v-if="depth">
			<!-- the line down from the parent's checkbox, and a curved branch into each step -->
			<span
				aria-hidden="true"
				class="pointer-events-none absolute border-l border-outline-gray-3"
				:style="threadStyle"
			/>
			<span
				aria-hidden="true"
				class="pointer-events-none absolute rounded-bl-[10px] border-b border-l border-outline-gray-3"
				:style="branchStyle"
			/>
		</template>

		<!-- the row: what matters at a glance. Clicking it opens the details below
		     (a bottom sheet on phones). -->
		<div
			ref="rowRef"
			class="flex min-h-10 items-center gap-3 py-1.5"
			:class="{ 'cursor-pointer select-none': opens }"
			:role="opens ? 'button' : null"
			:tabindex="opens ? 0 : null"
			:aria-expanded="opens && !phone ? expanded : null"
			@click="onRowClick"
			@keydown.enter.self.prevent="onRowClick"
			@keydown.space.self.prevent="onRowClick"
		>
			<Tooltip :text="markerTip" :disabled="!markerTip">
				<span class="flex size-4 shrink-0 items-center justify-center" @click.stop>
					<LucideLock
						v-if="lockReason && !item.parent"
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

			<div class="flex min-h-7 min-w-0 flex-1 items-center gap-2">
				<Tooltip :text="item.description" :disabled="!item.description">
					<span
						class="relative min-w-0 truncate text-base"
						:class="[labelClass, wave && 'eo-wavy -mb-1.5 pb-1.5']"
						>{{ item.label }}</span
					>
				</Tooltip>
				<Badge
					v-if="item.status && !finished && !phone"
					:label="STATUSES[item.status].label"
					:theme="item.status === 'stuck' ? 'red' : 'amber'"
					variant="outline"
					size="md"
				/>
			</div>

			<!-- phones: the one fact that matters most, in words; the rest lives in the sheet -->
			<span
				v-if="phone && phoneMeta"
				class="flex shrink-0 items-center gap-1.5 whitespace-nowrap text-base"
				:class="phoneMeta.textClass"
			>
				<component
					:is="phoneMeta.icon"
					v-if="phoneMeta.icon"
					class="size-3.5"
					:class="phoneMeta.iconClass"
					aria-hidden="true"
				/>
				{{ phoneMeta.text }}
			</span>

			<div v-if="!phone" class="flex shrink-0 items-center gap-2">
				<div class="w-28">
					<span v-if="item.skipped && !item.done" class="text-base text-ink-gray-4">{{
						__("Skipped")
					}}</span>
					<DatePicker
						v-else-if="canSetDueDate"
						v-model:open="dateOpen"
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
							<span v-else class="block h-7 w-0" :aria-label="__('Set due date')" />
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
				</div>
				<div class="w-28">
					<Combobox
						v-if="canAssign"
						trigger="button"
						:model-value="item.assignee?.value ?? null"
						:options="userOptions"
						:filterable="false"
						:loading="searching"
						v-model:open="assignOpen"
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
							<span v-else class="block h-7 w-0" :aria-label="assigneeTitle" />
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
						<Avatar
							:label="item.assignee.label"
							:image="item.assignee.image"
							size="sm"
						/>
						{{ item.assignee.label }}
					</span>
				</div>
				<Dropdown v-if="moreOptions.length" :options="moreOptions" align="end">
					<Button
						variant="ghost"
						:icon="LucideEllipsis"
						:aria-label="__('More')"
						class="!text-ink-gray-5"
					/>
				</Dropdown>
				<span v-else class="size-7 shrink-0" />
			</div>
		</div>

		<!-- details, revealed on click: what the step is for, its state, and its action -->
		<div
			v-if="!phone && hasPanel"
			class="grid transition-[grid-template-rows] duration-200 ease-out"
			:class="expanded ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]'"
			:inert="!expanded || null"
		>
			<div class="min-h-0 overflow-hidden">
				<div class="flex flex-col items-start gap-2.5 pb-3 pl-7 pr-2">
					<p v-if="item.description" class="max-w-prose text-p-base text-ink-gray-6">
						{{ item.description }}
					</p>
					<div
						v-if="panelFacts"
						class="flex flex-wrap items-center gap-x-3 gap-y-1 text-base text-ink-gray-6"
					>
						<Badge
							v-if="item.badge && !finished"
							:label="item.badge.label"
							:theme="item.badge.theme"
							variant="outline"
							size="md"
						/>
						<span v-if="item.value && !item.done">{{ item.value }}</span>
						<span v-if="lockReason" class="flex items-center gap-1.5 text-ink-gray-5">
							<LucideLock class="size-3.5" />
							{{ lockReason }}
						</span>
					</div>
					<div v-if="panelButtons.length" class="flex gap-2">
						<Button
							v-for="action in panelButtons"
							:key="action.label"
							:variant="action.variant"
							:label="action.label"
							:icon-left="action.iconLeft"
							:icon-right="action.iconRight"
							:disabled="Boolean(action.disabled)"
							@click="call(action.onClick)"
						/>
					</div>
				</div>
			</div>
		</div>

		<BottomSheet v-if="phone" v-model:open="sheetOpen" :title="item.label">
			<div class="flex flex-col gap-4 p-4 pb-8 pt-0" @click.stop>
				<div
					v-if="sheetSubtitle || (item.badge && !finished)"
					class="flex flex-wrap items-center justify-center gap-2 text-base text-ink-gray-5"
				>
					<Badge
						v-if="item.badge && !finished"
						:label="item.badge.label"
						:theme="item.badge.theme"
						variant="outline"
						size="md"
					/>
					<span v-if="sheetSubtitle">{{ sheetSubtitle }}</span>
				</div>

				<p v-if="item.description" class="text-p-base text-ink-gray-6">
					{{ item.description }}
				</p>
				<p
					v-if="lockReason"
					class="flex items-start gap-2.5 rounded-6 bg-surface-gray-1 px-3.5 py-3 text-p-base text-ink-gray-6"
				>
					<LucideLock class="mt-0.5 size-4 shrink-0 text-ink-gray-5" />
					{{ lockReason }}
				</p>

				<div
					v-if="showStatusField || showDueField || showAssigneeField"
					class="overflow-hidden rounded-6 bg-surface-gray-1"
				>
					<Dropdown
						v-if="showStatusField"
						:options="statusMenu"
						align="end"
						class="block w-full"
					>
						<button type="button" :class="FIELD_ROW">
							<span class="flex-1 text-ink-gray-6">{{ __("Status") }}</span>
							<component
								:is="currentStatus.icon"
								class="size-4"
								:class="currentStatus.iconClass"
							/>
							<span class="text-ink-gray-8">{{ currentStatus.label }}</span>
							<LucideChevronRight class="size-4 text-ink-gray-4" />
						</button>
					</Dropdown>
					<template v-if="showDueField">
						<DatePicker
							v-if="canSetDueDate"
							:model-value="item.due_date || ''"
							@update:model-value="setDueDate"
						>
							<template #trigger="{ setOpen, open: pickerOpen }">
								<button
									type="button"
									:class="FIELD_ROW"
									@click="setOpen(!pickerOpen)"
								>
									<span class="flex-1 text-ink-gray-6">{{ __("Due") }}</span>
									<span :class="dueValueClass">{{
										item.due_date_label || __("Set date")
									}}</span>
									<LucideChevronRight class="size-4 text-ink-gray-4" />
								</button>
							</template>
						</DatePicker>
						<div v-else :class="FIELD_ROW">
							<span class="flex-1 text-ink-gray-6">{{ __("Due") }}</span>
							<span :class="dueValueClass" :title="item.due_date_title">{{
								item.due_date_label
							}}</span>
						</div>
					</template>
					<template v-if="showAssigneeField">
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
								<button type="button" :class="FIELD_ROW">
									<span class="flex-1 text-ink-gray-6">{{
										__("Assigned to")
									}}</span>
									<Avatar
										v-if="item.assignee"
										:label="item.assignee.label"
										:image="item.assignee.image"
										size="sm"
									/>
									<span class="text-ink-gray-8">{{
										item.assignee?.label || __("No one")
									}}</span>
									<LucideChevronRight class="size-4 text-ink-gray-4" />
								</button>
							</template>
							<template #item-prefix="{ item: option }">
								<Avatar :label="option.label" :image="option.image" size="sm" />
							</template>
						</Combobox>
						<div v-else :class="FIELD_ROW">
							<span class="flex-1 text-ink-gray-6">{{ __("Assigned to") }}</span>
							<Avatar
								:label="item.assignee.label"
								:image="item.assignee.image"
								size="sm"
							/>
							<span class="text-ink-gray-8">{{ item.assignee.label }}</span>
						</div>
					</template>
				</div>

				<!-- Espresso sheet footer: default-size buttons side by side, main action last -->
				<div v-if="sheetButtons.length" class="flex flex-wrap gap-2">
					<Button
						v-for="action in sheetButtons"
						:key="action.label"
						class="min-w-[40%] flex-1"
						:variant="action.variant"
						:label="action.label"
						:icon-left="action.iconLeft"
						:icon-right="action.iconRight"
						@click="sheetCall(action.onClick)"
					/>
				</div>
			</div>
		</BottomSheet>
	</div>
</template>

<script setup>
import {
	Avatar,
	Badge,
	BottomSheet,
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
import LucideChevronRight from "~icons/lucide/chevron-right";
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

const STATUS_LABELS = { in_progress: __("In progress"), stuck: __("Stuck") };
const STATUS_ICONS = { in_progress: LucideCircleDot, stuck: LucideCircleAlert };

// one step in: the child's checkbox lines up with the parent's label
const INDENT = 28;

const props = defineProps({
	item: { type: Object, required: true },
	depth: { type: Number, default: 0 },
	firstChild: Boolean,
	lastChild: Boolean,
	sortable: Boolean,
	dragging: Boolean,
	// narrow screen: one line per step, details in a bottom sheet
	phone: Boolean,
	// pointed out from the header: a wavy line runs under the title
	wave: Boolean,
	// desktop: this step's details are open under the row
	expanded: Boolean,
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

const emit = defineEmits(["move", "drag-start", "drag-over", "drag-end", "toggle"]);

const draggable = ref(false);
const searching = ref(false);
const searchResults = ref([]);
const checking = ref(null);
const assigning = ref(false);
const assignOpen = ref(false);
const dateOpen = ref(false);
const sheetOpen = ref(false);
const rowRef = ref(null);

const FIELD_ROW =
	"flex min-h-12 w-full items-center gap-2.5 px-3.5 text-start text-base active:bg-surface-gray-2";
const STATUSES = {
	todo: { label: __("To do"), icon: LucideCircleDashed, iconClass: "text-ink-gray-5" },
	in_progress: {
		label: __("In progress"),
		icon: LucideCircleDot,
		iconClass: "text-ink-amber-7",
	},
	stuck: { label: __("Stuck"), icon: LucideCircleAlert, iconClass: "text-ink-red-7" },
};

// The first child starts the line just under the parent's checkbox; the rest
// continue it from the row above. Every step gets its own curved branch; the
// line runs on past it unless this is the last step.
const CURVE = 10;
// middle of the first line of a row (rows wrap on phones, so not 50%)
const MID = 20;
const threadLeft = computed(() => `${15 + (props.depth - 1) * INDENT}px`);
const threadStyle = computed(() => {
	const top = props.firstChild ? "-6px" : "0px";
	return {
		left: threadLeft.value,
		top,
		height: props.lastChild ? `calc(${MID}px - ${CURVE}px - ${top})` : `calc(100% - ${top})`,
	};
});
const branchStyle = computed(() => ({
	left: threadLeft.value,
	top: `${MID - CURVE}px`,
	height: `${CURVE + 1}px`,
	width: `${INDENT - 13}px`,
}));

const finished = computed(() => isFinished(props.item));
const lockReason = computed(() => (finished.value ? null : props.item.locked));
const checked = computed(() => checking.value ?? props.item.done);

const markerTip = computed(() => {
	if (lockReason.value) return lockReason.value;
	if (props.item.onToggleDone || props.item.skipped) return "";
	const action = props.item.actions?.[0];
	if (!action) return "";
	return __("Ticks itself when you click {0}", [action.label]);
});

const labelClass = computed(() => {
	if (props.item.done) return "text-ink-gray-5 line-through decoration-outline-gray-4";
	if (props.item.skipped) return "text-ink-gray-4";
	if (lockReason.value) return "text-ink-gray-5";
	return "text-ink-gray-8";
});

const dueClass = computed(() => (props.item.overdue ? "!text-ink-gray-8" : "!text-ink-gray-5"));

// Who's on it only matters while it's open.
const showAssignee = computed(() =>
	Boolean(props.item.assignee && !props.item.assignee.mine && !finished.value),
);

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
	if (props.canAssign && !showAssignee.value && !finished.value) {
		options.push({
			label: item.assignee ? __("Reassign") : __("Assign"),
			icon: LucideUserPlus,
			// Wait for the menu to close and hand focus back before the picker opens.
			onClick: () => setTimeout(() => (assignOpen.value = true), 150),
		});
	}
	if (props.canSetDueDate && !item.due_date && !finished.value) {
		options.push({
			label: __("Set due date"),
			icon: LucideCalendar,
			onClick: () => setTimeout(() => (dateOpen.value = true), 150),
		});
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

// Phones show one fact per row, the most urgent first. Stuck and in progress
// carry the same icons as the header's status buttons.
const phoneMeta = computed(() => {
	const item = props.item;
	if (item.done) return null;
	if (item.skipped) return { text: __("Skipped"), textClass: "text-ink-gray-4" };
	if (item.status === "stuck")
		return {
			icon: LucideCircleAlert,
			iconClass: "text-ink-red-7",
			text: STATUS_LABELS.stuck,
			textClass: "text-ink-gray-7",
		};
	// late reads the way it does on desktop: darker ink, no icon, no bold
	if (item.overdue) return { text: item.due_date_label, textClass: "text-ink-gray-8" };
	if (item.status === "in_progress")
		return {
			icon: LucideCircleDot,
			iconClass: "text-ink-amber-7",
			text: STATUS_LABELS.in_progress,
			textClass: "text-ink-gray-7",
		};
	if (item.due_date_label) return { text: item.due_date_label, textClass: "text-ink-gray-5" };
	return null;
});

const sheetSubtitle = computed(() => {
	const item = props.item;
	if (item.done) return item.value ? __("Done · {0}", [item.value]) : __("Done");
	if (item.skipped) return __("Skipped");
	return item.value || "";
});

const showDueField = computed(
	() => !finished.value && (props.canSetDueDate || Boolean(props.item.due_date_label)),
);
const showAssigneeField = computed(
	() => !finished.value && (props.canAssign || Boolean(props.item.assignee)),
);
const dueValueClass = computed(() => (props.item.overdue ? "text-ink-gray-9" : "text-ink-gray-8"));

const showStatusField = computed(() => props.canSetStatus && !finished.value && !lockReason.value);
const currentStatus = computed(() => STATUSES[props.item.status || "todo"]);
const statusMenu = computed(() =>
	Object.entries(STATUSES).map(([value, status]) => ({
		label: status.label,
		icon: status.icon,
		onClick: () => setStatus(value),
	})),
);

function setStatus(value) {
	const status = value === "todo" ? null : value;
	if (status === (props.item.status || null)) return;
	call(props.onStatus, status);
}

// The step's own action leads; ticking it off comes next for manual steps.
const sheetActions = computed(() => {
	const item = props.item;
	const actions = [];
	if (!finished.value && !lockReason.value)
		for (const action of item.actions || [])
			actions.push({ label: action.label, variant: "solid", onClick: action.onClick });
	if (item.done)
		for (const action of item.actions || [])
			actions.push({
				label: item.value || action.label,
				variant: "subtle",
				iconRight: LucideArrowUpRight,
				onClick: action.onClick,
			});
	if (item.onToggleDone && !item.skipped)
		actions.push({
			label: item.done ? __("Mark as not done") : __("Mark done"),
			variant: actions.length ? "subtle" : "solid",
			onClick: () => toggleDone(!item.done),
		});
	return actions;
});

// Skip and remove stay quiet at the bottom; status, date and person have their own controls.
const SHEET_HANDLED = [
	LucideUserPlus,
	LucideCalendar,
	LucideCircleDot,
	LucideCircleAlert,
	LucideCircleDashed,
];
const sheetOptions = computed(() =>
	moreOptions.value.filter((option) => !SHEET_HANDLED.includes(option.icon)),
);

// Secondary choices (skip, remove) first, the step's own action last, like the
// frappe-ui sheet examples.

const sheetButtons = computed(() =>
	[
		...sheetOptions.value.map((option) => ({
			label: option.label,
			variant: "subtle",
			onClick: option.onClick,
		})),
		...sheetActions.value,
	].filter(Boolean),
);

// Desktop details panel: the buttons the slim row no longer carries. The step's
// own action, the record it made, un-skip, or ticking it off for manual steps,
// so every row opens the same way.
const panelButtons = computed(() => {
	const item = props.item;
	const buttons = [];
	if (item.done)
		for (const action of item.actions || [])
			buttons.push({
				label: item.value || action.label,
				variant: "subtle",
				iconRight: LucideArrowUpRight,
				onClick: action.onClick,
			});
	else if (item.skipped) {
		const unskip = moreOptions.value.find((option) => option.icon === LucideUndo2);
		if (unskip)
			buttons.push({ label: unskip.label, variant: "subtle", onClick: unskip.onClick });
	} else if (!lockReason.value)
		for (const action of item.actions || [])
			buttons.push({
				label: action.label,
				variant: "solid",
				disabled: action.disabled,
				onClick: action.onClick,
			});
	if (item.onToggleDone && !item.skipped)
		buttons.push({
			label: item.done ? __("Mark as not done") : __("Mark done"),
			variant: buttons.length || item.done ? "subtle" : "solid",
			onClick: () => toggleDone(!item.done),
		});
	return buttons;
});
const panelFacts = computed(() => {
	const item = props.item;
	return Boolean(
		(!finished.value && item.badge) || (item.value && !item.done) || lockReason.value,
	);
});
const hasPanel = computed(() =>
	Boolean(props.item.description || panelFacts.value || panelButtons.value.length),
);
// phones always open the sheet; desktop rows open only when there's more to show
const opens = computed(() => props.phone || hasPanel.value);

// Clicks on the row's own controls (checkbox, date, person, ⋯) do their own thing.
function onRowClick(event) {
	if (!opens.value) return;
	const control = event?.target?.closest?.("button, a, input, [role='checkbox']");
	if (control && control !== rowRef.value && rowRef.value?.contains(control)) return;
	if (props.phone) sheetOpen.value = true;
	else emit("toggle");
}

function sheetCall(handler) {
	sheetOpen.value = false;
	call(handler);
}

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

<style scoped>
/* A wavy underline draws in left to right, then keeps drifting. */
.eo-wavy::after {
	content: "";
	position: absolute;
	left: 0;
	right: 0;
	bottom: 1px;
	height: 4px;
	background-color: var(--ink-gray-7);
	-webkit-mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='8' height='4' viewBox='0 0 8 4'%3E%3Cpath d='M0 2 Q2 0.2 4 2 T8 2' fill='none' stroke='black' stroke-width='1.25'/%3E%3C/svg%3E")
		repeat-x 0 0 / 8px 4px;
	mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='8' height='4' viewBox='0 0 8 4'%3E%3Cpath d='M0 2 Q2 0.2 4 2 T8 2' fill='none' stroke='black' stroke-width='1.25'/%3E%3C/svg%3E")
		repeat-x 0 0 / 8px 4px;
	animation:
		eo-wave-draw 500ms cubic-bezier(0.22, 1, 0.36, 1) both,
		eo-wave-drift 900ms linear infinite;
}
@keyframes eo-wave-draw {
	from {
		clip-path: inset(0 100% 0 0);
	}
	to {
		clip-path: inset(0 0 0 0);
	}
}
@keyframes eo-wave-drift {
	to {
		-webkit-mask-position: -8px 0;
		mask-position: -8px 0;
	}
}
@media (prefers-reduced-motion: reduce) {
	.eo-wavy::after {
		animation: none;
	}
}

/* Nested corners: the row's ⋯ button is 8px round and sits 6px in. 8 + 6 = 14px
   is the strict match, but it read too round, so it's eased to 12px. */
.eo-row-shell {
	border-radius: 12px;
}

/* Phone rows open a sheet, so they answer a tap; with a mouse they also show hover. */
.eo-tap {
	transition: background-color 150ms ease;
}
.eo-tap:active {
	background-color: var(--surface-gray-2, #f3f3f3);
}
@media (hover: hover) {
	.eo-tap:hover {
		background-color: var(--surface-gray-1, #f8f8f8);
	}
}
</style>
