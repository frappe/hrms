// Copyright (c) 2020, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

frappe.listview_settings["Job Applicant"] = {
	add_fields: ["status", "on_hold", "applicant_rating", "designation"],

	// the Status column carries the colour, and "On hold" for an applicant on hold
	formatters: {
		status(value, df, doc) {
			if (!value) return "";
			const { label, theme } = hrms.hiring.get_status_badge(doc);
			const filter = doc.on_hold ? "on_hold,=,1" : `status,=,${value}`;
			return frappe.ui.badge.html({
				label,
				theme,
				css_class: "filterable ellipsis",
				attrs: { "data-filter": filter },
			});
		},
	},
};
