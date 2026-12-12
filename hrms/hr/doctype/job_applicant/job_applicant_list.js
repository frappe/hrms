// Copyright (c) 2020, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

frappe.listview_settings["Job Applicant"] = {
	add_fields: ["status", "stage", "applicant_rating", "designation"],

	// no Status column: the Stage column carries the colour, and "On hold" for an applicant on hold
	formatters: {
		stage(value, df, doc) {
			if (!value) return "";
			const { label, theme } = hrms.hiring.get_stage_badge(doc);
			const filter = doc.status === "Hold" ? "status,=,Hold" : `stage,=,${value}`;
			return frappe.ui.badge.html({
				label,
				theme,
				css_class: "filterable ellipsis",
				attrs: { "data-filter": filter },
			});
		},
	},
};
