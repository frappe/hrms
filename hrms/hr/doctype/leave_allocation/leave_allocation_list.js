// Copyright (c) 2019, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt

// render
frappe.listview_settings["Leave Allocation"] = {
	add_fields: ["expired"],
	get_indicator: function (doc) {
		if (doc.docstatus === 1 && doc.expired) {
			return [__("Expired"), "gray", "expired,=,1|docstatus,=,1"];
		}
	},
};
