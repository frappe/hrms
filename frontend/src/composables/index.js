import { createResource, toast } from "frappe-ui"
import { __ } from "@/plugins/translationsPlugin"

function getFileReader() {
	const fileReader = new FileReader()
	const zoneOriginalInstance = fileReader["__zone_symbol__originalInstance"]
	return zoneOriginalInstance || fileReader
}

export class FileAttachment {
	constructor(fileObj) {
		this.fileObj = fileObj
		this.fileName = fileObj.name
	}

	async upload(documentType, documentName, fieldName) {
		return new Promise(async (resolve, reject) => {
			const reader = getFileReader()
			const uploader = createResource({
				url: "hrms.api.upload_base64_file",
				onSuccess: (fileDoc) => resolve(fileDoc),
				onError: (error) => {
					toast({
						title: __("Error"),
						text: `${__("File upload failed for {0}.", [this.fileName])} ${
							error.messages?.[0] || ""
						}`,
						icon: "alert-circle",
						position: "bottom-center",
						iconClasses: "text-red-500",
					})
					reject(error)
				},
			})

			reader.onload = () => {
				console.log("Loaded successfully ✅")
				this.fileContents = reader.result.toString().split(",")[1]

				uploader.submit({
					content: this.fileContents,
					dt: documentType,
					dn: documentName,
					filename: this.fileName,
					fieldname: fieldName,
				})
			}
			reader.readAsDataURL(this.fileObj)
		})
	}

	delete() {
		return createResource({
			url: "hrms.api.delete_attachment",
			onSuccess: () => {
				console.log("Deleted successfully ✅")
			},
			onError: (error) => {
				toast({
					title: __("Error"),
					text: `${__("File deletion failed.")} ${error.messages?.[0] || ""}`,
					icon: "alert-circle",
					position: "bottom-center",
					iconClasses: "text-red-500",
				})
			},
		}).submit({
			filename: this.fileName,
		})
	}
}

const hasWords = (list, status) => list.some((word) => status.includes(word))

export async function guessStatusColor(doctype, status) {
	const statesResource = createResource({
		url: "hrms.api.get_doctype_states",
		params: { doctype: doctype },
	})

	const stateMap = await statesResource.reload()

	if (Object.keys(stateMap || {})?.length) {
		if (stateMap?.[status] === "yellow") return "orange"
		if (stateMap?.[status]) return stateMap?.[status]
	}

	let color = "gray"
	status = status.toLowerCase()

	// a draft is not final whatever else its status says
	if (hasWords(["draft"], status)) {
		return color
	} else if (
		hasWords(
			["open", "pending", "unpaid", "review", "medium", "not approved"],
			status
		)
	) {
		color = "orange"
	} else if (
		hasWords(["urgent", "high", "failed", "rejected", "error"], status)
	) {
		color = "red"
	} else if (
		hasWords(
			[
				"closed",
				"finished",
				"converted",
				"completed",
				"complete",
				"confirmed",
				"approved",
				"yes",
				"active",
				"available",
				"success",
			],
			status
		)
	) {
		color = "green"
	} else if (status === "submitted") {
		color = "blue"
	}

	return color
}
