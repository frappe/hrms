<script setup>
import { __ } from "../../translate.js";
import { hiring } from "../utils.js";

/**
 * A PDF resume in the browser's viewer, or an image resume on a gray backdrop. Phone browsers cannot
 * show a PDF inside the page, so there the PDF is left to the Open button.
 */
defineProps({
	// from hrms.hiring.get_resume: { url, is_pdf, is_image }
	resume: { type: Object, required: true },
	name: { type: String, required: true },
});
</script>

<template>
	<div v-if="resume.is_image" class="border-t border-outline-gray-1 bg-surface-gray-2 px-6 py-6">
		<img
			:src="resume.url"
			:alt="__('Resume of {0}', [name])"
			class="mx-auto w-full max-w-2xl shadow-sm"
		/>
	</div>
	<iframe
		v-else
		:src="hiring().get_pdf_viewer_url(resume.url)"
		:title="__('Resume of {0}', [name])"
		class="hidden h-[80vh] w-full border-t border-outline-gray-1 md:block"
	/>
</template>
