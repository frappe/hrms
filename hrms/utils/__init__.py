from collections.abc import Generator

import requests

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_days, date_diff

country_info = {}

FRAPPE_HR_URL = "https://frappe.io/hr?source=website_footer"


def set_powered_by(context):
	"""Footer line of the public pages HRMS serves, unless Website Settings has its own."""
	if not context.footer_powered:
		context.footer_powered = _("Powered by {0}").format(
			f'<a href="{FRAPPE_HR_URL}" target="_blank" class="text-muted">Frappe HR</a>'
		)


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=60, seconds=60)
def get_country(fields: list | None = None) -> dict:
	global country_info
	ip = frappe.local.request_ip

	if ip not in country_info:
		fields = ["countryCode", "country", "regionName", "city"]
		res = requests.get(
			"https://pro.ip-api.com/json/{ip}?key={key}&fields={fields}".format(
				ip=ip, key=frappe.conf.get("ip-api-key"), fields=",".join(fields)
			)
		)

		try:
			country_info[ip] = res.json()

		except Exception:
			country_info[ip] = {}

	return country_info[ip]


def get_date_range(start_date: str, end_date: str) -> list[str]:
	"""returns list of dates between start and end dates"""
	no_of_days = date_diff(end_date, start_date) + 1
	return [add_days(start_date, i) for i in range(no_of_days)]


def generate_date_range(start_date: str, end_date: str, reverse: bool = False) -> Generator[str, None, None]:
	no_of_days = date_diff(end_date, start_date) + 1

	date_field = end_date if reverse else start_date
	direction = -1 if reverse else 1

	for n in range(no_of_days):
		yield add_days(date_field, direction * n)


def get_employee_email(employee_id: str) -> str | None:
	employee_emails = frappe.db.get_value(
		"Employee",
		employee_id,
		["prefered_email", "user_id.email as user_email", "company_email", "personal_email"],
		as_dict=True,
	)

	return (
		employee_emails.prefered_email
		or employee_emails.user_email
		or employee_emails.company_email
		or employee_emails.personal_email
	)


def extend_bootinfo(bootinfo):
	bootinfo.hr_only_setup = bool(frappe.conf.sk_hrms)
