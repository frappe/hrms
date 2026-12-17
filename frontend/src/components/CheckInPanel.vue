<template>
	<div class="flex flex-col bg-white rounded w-full py-6 px-4 border-none">
		<h2 class="text-lg font-bold text-gray-900">
			{{ __("Hey, {0} 👋", [employee?.data?.first_name]) }}
		</h2>

		<template v-if="settings.data?.allow_employee_checkin_from_mobile_app">
			<div class="font-medium text-sm text-gray-500 mt-1.5" v-if="lastLog?.time">
				<span>{{ __("Last {0} was at {1}", [__(lastLogType), formatTimestamp(lastLog.time)]) }}</span>
				<span class="whitespace-pre"> &middot; </span>
				<router-link :to="{ name: 'EmployeeCheckinListView' }" v-slot="{ navigate }">
					<span @click="navigate" class="underline">{{ __("View List") }}</span>
				</router-link>
			</div>
			<div
				v-if="!state && hasLoadFailed"
				class="flex items-center gap-2 font-medium text-sm text-red-600 mt-1.5"
			>
				<span>{{ __("Could not load your last check-in") }}</span>
				<Button
					id="retry-checkin-state"
					variant="outline"
					size="sm"
					:loading="isLoading"
					@click="reloadState"
				>
					{{ __("Retry") }}
				</Button>
			</div>
			<Button
				class="mt-4 mb-1 drop-shadow-sm py-5 text-base"
				id="open-checkin-modal"
				:loading="isLoading"
				:disabled="!nextAction"
				@click="handleEmployeeCheckin"
			>
				<template #prefix>
					<FeatherIcon
						:name="nextAction?.action === 'OUT' ? 'arrow-left-circle' : 'arrow-right-circle'"
						class="w-4"
					/>
				</template>
				{{ nextAction?.label || __("Check In / Check Out") }}
			</Button>
		</template>

		<div v-else class="font-medium text-sm text-gray-500 mt-1.5">
			{{ dayjs().format("ddd, D MMMM, YYYY") }}
		</div>
	</div>

	<ion-modal
		v-if="settings.data?.allow_employee_checkin_from_mobile_app"
		ref="modal"
		trigger="open-checkin-modal"
		:initial-breakpoint="1"
		:breakpoints="[0, 1]"
		@did-dismiss="stopClock"
	>
		<div class="h-120 w-full flex flex-col items-center justify-center gap-5 p-4 mb-5">
			<div class="flex flex-col gap-1.5 mt-2 items-center justify-center">
				<div class="font-bold text-xl">
					{{ currentTime.format("hh:mm:ss a") }}
				</div>
				<div class="font-medium text-gray-500 text-sm">
					{{ currentTime.format("D MMM, YYYY") }}
				</div>
			</div>

			<template v-if="settings.data?.allow_geolocation_tracking">
				<span v-if="locationStatus" class="font-medium text-gray-500 text-sm">
					{{ locationStatus }}
				</span>

				<div class="rounded border-4 translate-z-0 block overflow-hidden w-full h-170">
					<iframe
						width="100%"
						height="170"
						frameborder="0"
						scrolling="no"
						marginheight="0"
						marginwidth="0"
						style="border: 0"
						:src="`https://maps.google.com/maps?q=${latitude},${longitude}&hl=en&z=15&amp;output=embed`"
					>
					</iframe>
				</div>
			</template>

			<Button
				:loading="isSubmitting"
				variant="solid"
				class="w-full py-5 text-sm disabled:bg-gray-700"
				@click="submitLog"
			>
				{{ __("Confirm {0}", [nextAction?.label]) }}
			</Button>
		</div>
	</ion-modal>
</template>

<script setup>
import { createResource, toast, FeatherIcon } from "frappe-ui"
import { computed, inject, ref, onMounted, onBeforeUnmount } from "vue"
import { IonModal, modalController } from "@ionic/vue"

import { formatTimestamp } from "@/utils/formatters"
import { settings } from "@/data/settings"
import { useCheckinState } from "@/composables/useCheckinState"

const DOCTYPE = "Employee Checkin"

const socket = inject("$socket")
const employee = inject("$employee")
const dayjs = inject("$dayjs")
const __ = inject("$translate")
const currentTime = ref(dayjs())
const latitude = ref(0)
const longitude = ref(0)
const locationStatus = ref("")
const isSubmitting = ref(false)
let clock = null

const { state, isLoading, hasLoadFailed, loadState, reloadState } = useCheckinState()
reloadState()

const checkinInsert = createResource({
	url: "frappe.client.insert",
	makeParams: (values) => ({ doc: { doctype: DOCTYPE, ...values } }),
})

const lastLog = computed(() => state.value?.last_log)

const lastLogType = computed(() => {
	return lastLog.value?.log_type === "IN" ? "check-in" : "check-out"
})

const nextAction = computed(() => {
	if (!state.value) return null

	return state.value.next_log_type === "IN"
		? { action: "IN", label: __("Check In") }
		: { action: "OUT", label: __("Check Out") }
})

function handleLocationSuccess(position) {
	latitude.value = position.coords.latitude
	longitude.value = position.coords.longitude

	locationStatus.value = [
		__("Latitude: {0}°", [Number(latitude.value).toFixed(5)]),
		__("Longitude: {0}°", [Number(longitude.value).toFixed(5)]),
	].join(", ")
}

function handleLocationError(error) {
	locationStatus.value = __("Unable to retrieve your location")
	if (error) locationStatus.value += `: ERROR(${error.code}): ${error.message}`
}

const fetchLocation = () => {
	if (!navigator.geolocation) {
		locationStatus.value = __("Geolocation is not supported by your current browser")
	} else {
		locationStatus.value = __("Locating...")
		navigator.geolocation.getCurrentPosition(handleLocationSuccess, handleLocationError)
	}
}

const stopClock = () => {
	clearInterval(clock)
	clock = null
}

const handleEmployeeCheckin = () => {
	stopClock()
	currentTime.value = dayjs()
	clock = setInterval(() => (currentTime.value = dayjs()), 1000)

	if (settings.data?.allow_geolocation_tracking) {
		fetchLocation()
	}
}

const showError = (message) => {
	toast({
		title: __("Error"),
		text: message,
		icon: "alert-circle",
		position: "bottom-center",
		iconClasses: "text-red-500",
	})
}

const insertLog = async (logType, time) => {
	const actionLabel = logType === "IN" ? __("Check-in") : __("Check-out")

	await checkinInsert.submit(
		{
			employee: employee.data.name,
			log_type: logType,
			time: time,
			latitude: latitude.value,
			longitude: longitude.value,
		},
		{
			onSuccess(data) {
				if (!data?.name) {
					showError(__("{0} failed!", [actionLabel]))
					return
				}

				modalController.dismiss()
				toast({
					title: __("Success"),
					text: __("{0} successful!", [actionLabel]),
					icon: "check-circle",
					position: "bottom-center",
					iconClasses: "text-green-500",
				})
				reloadState()
			},
			onError(error) {
				const messages = error.messages?.length
					? error.messages
					: [__("{0} failed!", [actionLabel])]
				for (const message of messages) {
					showError(message || __("{0} failed!", [actionLabel]))
				}
			},
		}
	)
}

const submitLog = async () => {
	if (isSubmitting.value) return

	const time = dayjs().format("YYYY-MM-DD HH:mm:ss")
	const shownAction = nextAction.value.action
	isSubmitting.value = true

	try {
		const latestState = await loadState().catch(() => null)
		if (!latestState) {
			showError(__("Could not verify your last check-in. Please try again."))
			return
		}

		if (latestState.next_log_type !== shownAction) {
			toast({
				title: __("Check-in updated"),
				text:
					shownAction === "IN"
						? __("You are already checked in. Use Check Out.")
						: __("You are already checked out. Use Check In."),
				icon: "info",
				position: "bottom-center",
			})
			return
		}

		// frappe-ui rethrows after onError has shown the message
		await insertLog(shownAction, time).catch(() => {})
	} finally {
		isSubmitting.value = false
	}
}

const subscribe = () => socket.emit("doctype_subscribe", DOCTYPE)

const onListUpdate = (data) => {
	if (data.doctype == DOCTYPE) reloadState()
}

const onSocketConnect = () => {
	subscribe()
	reloadState()
}

const onVisibilityChange = () => {
	if (document.visibilityState === "visible") reloadState()
}

onMounted(() => {
	subscribe()
	socket.on("list_update", onListUpdate)
	socket.on("connect", onSocketConnect)
	document.addEventListener("visibilitychange", onVisibilityChange)
})

onBeforeUnmount(() => {
	stopClock()
	socket.emit("doctype_unsubscribe", DOCTYPE)
	socket.off("list_update", onListUpdate)
	socket.off("connect", onSocketConnect)
	document.removeEventListener("visibilitychange", onVisibilityChange)
})
</script>
