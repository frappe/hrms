frappe.views.calendar["Interview"] = {
	field_map: {
		start: "from",
		end: "to",
		id: "name",
		title: "subject",
		allDay: "allDay",
		color: "color",
	},
	order_by: "scheduled_on",
	// one point on the day: an interview's times are apart from its date
	gantt: {
		field_map: {
			start: "scheduled_on",
			end: "scheduled_on",
			id: "name",
			title: "job_applicant",
		},
	},
	gantt_statuses: {
		done: ["Cleared", "Rejected"],
		stopped: ["Cancelled"],
		// it took place and waits for feedback
		never_late: ["Under Review"],
	},
	get_events_method: "hrms.hr.doctype.interview.interview.get_events",
};
