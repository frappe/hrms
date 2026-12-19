import { ref } from "vue"
import { call } from "frappe-ui"

export function useCheckinState() {
	const state = ref(null)
	const isLoading = ref(false)
	const hasLoadFailed = ref(false)
	let latestRequest = 0

	// Only the latest request updates the state, so a slow earlier response cannot overwrite a newer one.
	async function loadState() {
		const request = ++latestRequest
		isLoading.value = true

		try {
			const freshState = await call("hrms.api.get_checkin_state")
			if (request === latestRequest) {
				state.value = freshState
				hasLoadFailed.value = false
			}
			return freshState
		} catch (error) {
			if (request === latestRequest) hasLoadFailed.value = true
			throw error
		} finally {
			if (request === latestRequest) isLoading.value = false
		}
	}

	const reloadState = () => loadState().catch(() => {})

	return { state, isLoading, hasLoadFailed, loadState, reloadState }
}
