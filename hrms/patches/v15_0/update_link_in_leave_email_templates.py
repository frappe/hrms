import frappe

OLD_LINK = "frappe.utils.get_url_to_form('Leave Application', name)"
NEW_LINK = (
	"frappe.utils.get_url(frappe.utils.get_absolute_url('Leave Application', name), "
	"allow_header_override=False)"
)


def execute():
	for template in frappe.get_all("Email Template", fields=["name", "response", "response_html"]):
		updated = {
			field: template[field].replace(OLD_LINK, NEW_LINK)
			for field in ("response", "response_html")
			if OLD_LINK in (template[field] or "")
		}
		if updated:
			frappe.db.set_value("Email Template", template.name, updated, update_modified=False)
