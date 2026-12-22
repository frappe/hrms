<script setup>
import { onMounted, onUnmounted, ref, watch } from "vue";
import { LoadingIndicator } from "frappe-ui";
import { frappe } from "../utils.js";

const props = defineProps({
	opening: { type: String, default: null },
	search: { type: String, default: "" },
	source: { type: String, default: null },
	group: { type: String, default: null },
});
const emit = defineEmits(["ready"]);

const BOARD = "Hiring Pipeline";
const slot = ref(null);
const loading = ref(true);
let board = null;
let host = null;
let observer = null;

/**
 * The board is desk's Kanban, styled by desk CSS, which does not reach into this island's shadow
 * root. So it is drawn in the page's own DOM, laid over the island's empty slot for it.
 */
function make_host() {
	const page_body = slot.value.getRootNode().host.parentElement;
	page_body.style.position = "relative";
	host = document.createElement("div");
	host.className = "hiring-board";
	Object.assign(host.style, { position: "absolute", overflow: "hidden" });
	page_body.appendChild(host);
	const place = () => {
		const outer = page_body.getBoundingClientRect();
		const inner = slot.value.getBoundingClientRect();
		Object.assign(host.style, {
			top: `${inner.top - outer.top}px`,
			left: `${inner.left - outer.left}px`,
			width: `${inner.width}px`,
			height: `${inner.height}px`,
		});
	};
	observer = new ResizeObserver(place);
	observer.observe(slot.value);
	observer.observe(page_body);
	place();
}

function extra_filters() {
	const filters = [];
	const text = props.search.trim();
	if (text) filters.push(["Job Applicant", "applicant_name", "like", `%${text}%`]);
	if (props.source) filters.push(["Job Applicant", "source", "=", props.source]);
	return filters;
}

onMounted(async () => {
	await frappe().require("kanban.bundle.js");
	if (!slot.value) return;
	make_host();
	board = new (frappe().views.KanbanV2Embed)({
		container: host,
		board_name: BOARD,
		filters: props.opening ? [["Job Applicant", "job_title", "=", props.opening]] : [],
	});
	await board.ready;
	loading.value = false;
	if (props.search || props.source) board.set_filters(extra_filters());
	if (props.group) board.set_group_by(props.group);
	emit("ready", { group_by_options: board.group_by_options || [] });
});

watch(
	() => [props.search, props.source],
	() => board?.set_filters(extra_filters()),
);
watch(
	() => props.group,
	(group) => board?.set_group_by(group),
);

onUnmounted(() => {
	observer?.disconnect();
	board?.destroy();
	host?.remove();
});
</script>

<template>
	<div ref="slot" class="relative mx-3 mt-3 min-h-0 flex-1">
		<div v-if="loading" class="flex h-full items-center justify-center">
			<LoadingIndicator class="size-5 text-ink-gray-5" />
		</div>
	</div>
</template>
