<script setup>
import { computed, watch } from "vue";
import { __ } from "../translate.js";
import OpeningsView from "./components/OpeningsView.vue";
import OpeningView from "./components/OpeningView.vue";
import { status_from_slug } from "./utils.js";

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);

// /desk/hiring, /desk/hiring/<opening>, /desk/hiring/<opening>/<status>/<applicant>
const opening = computed(() => props.route[0] || null);
const status = computed(() => status_from_slug(props.route[1]));
const applicant = computed(() => props.route[2] || null);

watch(
	opening,
	(name) => {
		if (!name) emit("title", __("Hiring Pipeline"));
		emit("actions", []);
	},
	{ immediate: true },
);
</script>

<template>
	<div class="flex h-full flex-col bg-surface-base text-ink-gray-8">
		<OpeningView
			v-if="opening"
			:key="opening"
			:opening="opening"
			:status="status"
			:applicant="applicant"
			:view="query.view"
			@title="(title) => emit('title', title)"
			@actions="(actions) => emit('actions', actions)"
		/>
		<OpeningsView v-else :view="query.view" @actions="(actions) => emit('actions', actions)" />
	</div>
</template>
