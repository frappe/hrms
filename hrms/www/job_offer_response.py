import frappe
from frappe import _
from frappe.utils import formatdate

from hrms.hr.doctype.job_offer.job_offer import (
	OFFER_LINK_ANSWERS,
	get_offer_for_response,
	get_offer_letter_url,
	get_offer_response_state,
)
from hrms.utils import set_powered_by

no_cache = 1


def get_context(context):
	context.no_cache = 1
	context.title = _("Your Job Offer")
	set_powered_by(context)
	key = frappe.form_dict.key
	offer = get_offer_for_response(frappe.form_dict.offer, key)
	context.state = get_offer_response_state(offer) if offer else "invalid"
	if not offer:
		return

	answer = frappe.form_dict.answer
	context.step = (isinstance(answer, str) and OFFER_LINK_ANSWERS.get(answer)) or "choose"

	role = (
		frappe.db.get_value(
			"Job Opening", frappe.db.get_value("Job Applicant", offer.job_applicant, "job_title"), "job_title"
		)
		if offer.job_applicant
		else None
	)
	context.offer = frappe._dict(
		name=offer.name,
		key=key,
		applicant_name=offer.applicant_name,
		company=offer.company,
		role=role or offer.designation,
		status=offer.status,
		date_of_joining=offer.date_of_joining and formatdate(offer.date_of_joining),
		valid_till=offer.offer_valid_till and formatdate(offer.offer_valid_till),
		letter_url=get_offer_letter_url(offer, key),
	)
