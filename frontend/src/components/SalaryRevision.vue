<template>
	<!-- same header, card and text styles as the earnings and deductions lists above it -->
	<div v-if="revision.data" class="flex flex-col mt-7">
		<div class="flex flex-row justify-between items-center">
			<h2 class="text-base font-semibold text-gray-800">{{ title }}</h2>
		</div>

		<TabButtons class="mt-4" :buttons="periodButtons" v-model="selectedPeriod" />
		<p class="mt-3 text-sm text-gray-600">{{ periodDetail }}</p>

		<div v-for="group in componentGroups" :key="group.label" class="flex flex-col mt-4">
			<div class="flex flex-row justify-between items-center">
				<span class="text-base font-medium text-gray-800">{{ group.label }}</span>
				<span class="text-base font-medium text-gray-800">
					{{ formatCurrency(group.total, salarySlip.currency) }}
				</span>
			</div>
			<div class="flex flex-col bg-white mt-3 rounded border overflow-auto">
				<div
					v-for="row in group.rows"
					:key="row.salary_component"
					class="flex flex-row p-3.5 items-center justify-between border-b"
				>
					<span class="text-base font-normal text-gray-800">
						{{ row.salary_component }}
					</span>
					<span class="text-gray-700 font-normal text-base">
						{{ formatCurrency(row.amount, salarySlip.currency) }}
					</span>
				</div>
			</div>
		</div>

		<p class="mt-3 text-sm text-gray-600">
			{{
				__(
					"This list leaves out bonus, other one-time payments and income tax, because they are for the whole pay period."
				)
			}}
		</p>
	</div>
</template>

<script setup>
import { computed, inject, ref } from "vue"
import { createResource } from "frappe-ui"

import TabButtons from "@/components/TabButtons.vue"
import dayjs from "@/utils/dayjs"
import { formatCurrency } from "@/utils/formatters"

const __ = inject("$translate")

const props = defineProps({
	salarySlipName: {
		type: String,
		required: true,
	},
	salarySlip: {
		type: Object,
		required: true,
	},
})

const revision = createResource({
	url: "hrms.api.get_salary_revision",
	params: { salary_slip: props.salarySlipName },
	auto: true,
})

const periods = computed(() => revision.data?.periods || [])

// opens on the latest part, the salary the employee is paid now
const selected = ref(null)
const selectedPeriod = computed({
	get: () => selected.value ?? String(periods.value.length - 1),
	set: (value) => (selected.value = value),
})
const period = computed(() => periods.value[Number(selectedPeriod.value)])

const formatDates = (fromDate, toDate) => {
	const from = dayjs(fromDate)
	const to = dayjs(toDate)
	return from.isSame(to, "month")
		? __("{0} to {1}", [from.format("D"), to.format("D MMM")])
		: __("{0} to {1}", [from.format("D MMM"), to.format("D MMM")])
}

const title = computed(() =>
	__("Salary revision effective {0}", [
		revision.data.effective_dates.map((date) => dayjs(date).format("D MMM YYYY")).join(", "),
	])
)

// two parts read as previous and revised salary; more parts are named by their start date,
// which keeps the buttons short enough for a phone
const periodButtons = computed(() =>
	periods.value.map((p, index) => ({
		key: String(index),
		label:
			periods.value.length === 2
				? index === 0
					? __("Previous")
					: __("Revised")
				: dayjs(p.from_date).format("D MMM"),
	}))
)

const periodDetail = computed(() =>
	__("{0} · {1} days paid", [
		formatDates(period.value.from_date, period.value.to_date),
		period.value.payment_days,
	])
)

const COMPONENT_TYPES = [
	["earnings", __("Earnings")],
	["deductions", __("Deductions")],
	["employer_contributions", __("Employer Contributions")],
]

// what the selected part pays for each component, with a total per section
const componentGroups = computed(() => {
	const index = Number(selectedPeriod.value)
	return COMPONENT_TYPES.map(([componentType, label]) => {
		const rows = revision.data.components
			.filter((row) => row.component_type === componentType)
			.map((row) => ({ salary_component: row.salary_component, amount: row.amounts[index] }))
		return { label, rows, total: rows.reduce((total, row) => total + row.amount, 0) }
	}).filter((group) => group.rows.length)
})
</script>
