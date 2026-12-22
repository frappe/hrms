<script setup>
import { computed, onMounted, ref } from "vue";
import { Button, Dropdown, TextInput } from "frappe-ui";
import { __ } from "../../translate.js";
import { frappe } from "../utils.js";

const props = defineProps({
	group_options: { type: Array, default: () => [] },
});
const search = defineModel("search", { type: String, default: "" });
const source = defineModel("source", { type: String, default: null });
const group = defineModel("group", { type: String, default: null });

const sources = ref([]);
onMounted(async () => {
	sources.value = await frappe().db.get_list("Job Applicant Source", {
		pluck: "name",
		order_by: "name asc",
		limit: 0,
	});
});

const source_options = computed(() => [
	{ label: __("All sources"), onClick: () => (source.value = null) },
	...sources.value.map((name) => ({ label: __(name), onClick: () => (source.value = name) })),
]);
const group_menu = computed(() => [
	{ label: __("No grouping"), onClick: () => (group.value = null) },
	...props.group_options.map((option) => ({
		label: option.label,
		onClick: () => (group.value = option.fieldname),
	})),
]);
const group_label = computed(
	() =>
		props.group_options.find((option) => option.fieldname === group.value)?.label ||
		__("Group"),
);
</script>

<template>
	<div class="flex items-center gap-2">
		<TextInput
			v-model="search"
			class="w-64"
			:placeholder="__('Search applicants')"
			:debounce="300"
		>
			<template #prefix><span class="lucide-search size-4 text-ink-gray-5" /></template>
		</TextInput>
		<Dropdown :options="source_options">
			<Button
				icon-left="lucide-link"
				icon-right="lucide-chevron-down"
				:label="source ? __(source) : __('Source')"
			/>
		</Dropdown>
		<Dropdown v-if="group_options.length" :options="group_menu">
			<Button
				icon-left="lucide-layers"
				icon-right="lucide-chevron-down"
				:label="group_label"
			/>
		</Dropdown>
	</div>
</template>
