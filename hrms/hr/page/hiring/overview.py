from collections import Counter, defaultdict
from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.utils import add_days, cint, getdate, now_datetime, nowdate

from hrms.hr.doctype.interview.interview import INTERVIEW_ACTIVE
from hrms.hr.doctype.job_applicant.status_info import (
	APPLICANT_FIELDS,
	ApplicantRecords,
	get_rows,
	group_by,
	short_date,
)
from hrms.hr.page.hiring.hiring import get_department_names, get_page_status_info, get_user_names

OFFER_REPLY_DAYS = 7
ATTENTION_STATUSES = {
	"no_reply": "Offered",
	"feedback": "Interviewing",
	"offer": "Interviewing",
	"decide": "Interviewing",
	"schedule": "Shortlisted",
	"review": "Applied",
	"onboard": "Hired",
}
OVERDUE_KINDS = ("no_reply", "feedback")
STUCK_KINDS = ("no_reply", "feedback", "offer", "decide")
OPENING_FIELDS = [
	"name",
	"job_title",
	"department",
	"location",
	"status",
	"closes_on",
	"closed_on",
	"vacancies",
	"creation",
]
# applicants with interviews or offers; a rejected one can still hold an offer that needs attention
RECORD_STATUSES = ["Interviewing", "Offered", "Hired", "Rejected"]


@frappe.whitelist(methods=["GET"])
def get_overview() -> dict:
	"""Every opening with its applicant counts and what needs attention, for the Recruitment home."""
	frappe.has_permission("Job Applicant", throw=True)
	openings = get_rows("Job Opening", None, OPENING_FIELDS)
	counts = get_status_counts()
	attention = get_attention_counts([row.name for row in openings if row.status == "Open"], counts)
	offers_out = get_offers_out()
	department_names = get_department_names({row.department for row in openings if row.department})
	for row in openings:
		statuses = Counter()
		for (status, _on_hold), count in counts[row.name].items():
			statuses[status] += count
		row.update(
			department=department_names.get(row.department, row.department),
			applicants=sum(statuses.values()),
			new=statuses["Applied"],
			hired=statuses["Hired"],
			offers_out=offers_out[row.name],
			active=statuses["Interviewing"] + statuses["Offered"],
			**get_attention(row, attention[row.name]),
		)
		row.needs_you = get_needs_you(row)
	return {"openings": sorted_openings(openings)}


def get_status_counts() -> defaultdict:
	"""Counter of applicants per (status, on hold), per opening."""
	rows = frappe.get_list(
		"Job Applicant",
		filters={"job_title": ["is", "set"]},
		fields=["job_title", "status", "on_hold", {"COUNT": "*", "as": "count"}],
		group_by="job_title, status, on_hold",
	)
	counts = defaultdict(Counter)
	for row in rows:
		counts[row.job_title][(row.status, row.on_hold)] += row.count
	return counts


def get_offers_out() -> Counter:
	"""Submitted offers still waiting for an answer, per job opening."""
	offers = get_rows(
		"Job Offer",
		{"docstatus": 1, "status": ["in", ["Ready to Send", "Awaiting Response"]]},
		["job_applicant"],
	)
	applicants = list({offer.job_applicant for offer in offers if offer.job_applicant})
	if not applicants:
		return Counter()
	openings = dict(
		get_rows(
			"Job Applicant",
			{"name": ["in", applicants], "job_title": ["is", "set"]},
			["name", "job_title"],
			as_list=True,
		)
	)
	return Counter(openings[offer.job_applicant] for offer in offers if offer.job_applicant in openings)


def get_stuck_label(kind, count) -> str:
	labels = {
		"no_reply": _("{0} offer awaiting reply") if count == 1 else _("{0} offers awaiting reply"),
		"feedback": _("{0} feedback due"),
		"offer": _("{0} ready for offer"),
		"decide": _("{0} to decide"),
	}
	return labels[kind].format(count)


def get_needs_you(opening):
	"""The one stuck item of an opening, or None. A filled opening with offers out comes first."""
	if opening.vacancies > 0 and opening.hired >= opening.vacancies and opening.offers_out > 0:
		label = _("{0} offer still out") if opening.offers_out == 1 else _("{0} offers still out")
		return {
			"label": label.format(opening.offers_out),
			"kind": "offers_out",
			"status": "Offered",
			"is_late": True,
		}
	for entry in opening.attention:
		if entry["kind"] in STUCK_KINDS:
			return {
				"label": get_stuck_label(entry["kind"], entry["count"]),
				"kind": entry["kind"],
				"status": ATTENTION_STATUSES[entry["kind"]],
				"is_late": entry["kind"] in OVERDUE_KINDS,
			}
	return None


def get_attention(opening, counts):
	"""Attention entries of an open opening, most urgent first."""
	entries = [
		{"kind": kind, "count": counts[kind]}
		for kind in ATTENTION_STATUSES
		if opening.status == "Open" and counts[kind]
	]
	return {
		"attention": entries,
		"attention_status": ATTENTION_STATUSES[entries[0]["kind"]] if entries else None,
		"is_overdue": any(entry["kind"] in OVERDUE_KINDS for entry in entries),
	}


def sorted_openings(openings):
	def last(value):
		return (value is None, value)

	def urgency(opening):
		total = sum(entry["count"] for entry in opening.attention)
		return (not opening.is_overdue, last(opening.closes_on), -total)

	open_ones = sorted((o for o in openings if o.status == "Open"), key=urgency)
	# a closed opening with candidates still interviewing or holding an offer is live work: it
	# follows the open ones, and the rest of the closed ones come last
	closed_ones = sorted(
		(o for o in openings if o.status != "Open"),
		key=lambda o: (not o.active, newest_first(o.closed_on)),
	)
	return open_ones + closed_ones


def newest_first(date):
	# an unset date sorts last, a later one first
	return (date is None, -getdate(date).toordinal() if date else 0)


def get_attention_counts(open_openings, counts) -> defaultdict:
	"""Counter of attention kinds per open opening, using the same rules the pipeline uses."""
	attention = defaultdict(Counter)
	for opening in open_openings:
		for (status, on_hold), count in counts[opening].items():
			if status == "Applied":
				attention[opening]["review"] += count
			elif status == "Shortlisted" and not on_hold:
				attention[opening]["schedule"] += count
	if open_openings:
		count_record_attention(attention, open_openings)
	return attention


def count_record_attention(attention, open_openings):
	"""Adds the kinds that come from interviews and offers."""
	applicants = get_rows(
		"Job Applicant",
		{"job_title": ["in", open_openings], "status": ["in", RECORD_STATUSES]},
		[*APPLICANT_FIELDS, "on_hold"],
	)
	live = [applicant for applicant in applicants if applicant.status != "Rejected"]
	records = ApplicantRecords(live)
	for applicant in live:
		if get_page_status_info(records, applicant)["can_make_offer"]:
			attention[applicant.job_title]["offer"] += 1
		for interview in records.interviews.get(applicant.name, []):
			kind = get_interview_kind(interview)
			if kind:
				attention[applicant.job_title][kind] += 1
	openings = {applicant.name: applicant.job_title for applicant in applicants}
	for offer, kind in iter_offer_attention(list(openings)):
		attention[openings[offer.job_applicant]][kind] += 1


def get_interview_kind(interview):
	if interview.docstatus != 0 or not interview.panel:
		return None
	if all(user in interview.feedback_from for user in interview.panel):
		return "decide"
	if interview.status in INTERVIEW_ACTIVE and getdate(interview.scheduled_on) < getdate():
		return "feedback"
	return None


def iter_offer_attention(applicants):
	"""Yield (offer, kind) for offers of these applicants that wait too long or need onboarding."""
	if not applicants:
		return
	offers = get_rows(
		"Job Offer",
		{
			"docstatus": 1,
			"status": ["in", ["Awaiting Response", "Accepted"]],
			"job_applicant": ["in", applicants],
		},
		["name", "job_applicant", "status", "offer_date", "accepted_on", "creation"],
	)
	handled = get_onboarded_offers(offers)
	for offer in offers:
		if offer.status == "Awaiting Response" and is_unanswered(offer):
			yield offer, "no_reply"
		elif offer.status == "Accepted" and offer.name not in handled:
			yield offer, "onboard"


def is_unanswered(offer):
	return bool(offer.offer_date) and getdate(offer.offer_date) <= getdate(
		add_days(nowdate(), -OFFER_REPLY_DAYS)
	)


def get_onboarded_offers(offers):
	"""Names of accepted offers that already have an onboarding or an employee."""
	accepted = [offer for offer in offers if offer.status == "Accepted"]
	if not accepted:
		return set()
	onboarding = get_rows(
		"Employee Onboarding",
		{"job_offer": ["in", [o.name for o in accepted]], "docstatus": ["<", 2]},
		["job_offer"],
	)
	employees = get_rows(
		"Employee", {"job_applicant": ["in", [o.job_applicant for o in accepted]]}, ["job_applicant"]
	)
	employed = {row.job_applicant for row in employees}
	handled = {row.job_offer for row in onboarding}
	return handled | {o.name for o in accepted if o.job_applicant in employed}


# the Number Cards on the Recruitment home that HRMS islands draw, by card name
HOME_ISLANDS = {
	"Needs You": "hrms.needs_you",
	"Upcoming Interviews": "hrms.upcoming_interviews",
}
# the Needs You tab each kind of work falls under
NEEDS_YOU_GROUPS = {
	"review": "applicants",
	"schedule": "applicants",
	"feedback": "interviews",
	"decide": "interviews",
	"offer": "offers",
	"no_reply": "offers",
	"onboard": "offers",
}
UPCOMING_DAYS = 7
# bounds on what the home asks for, so one request can't load every interview or applicant
MAX_UPCOMING_DAYS = 31
MAX_UPCOMING_ROWS = 50
ITEMS_PER_GROUP = 100


def claim_home_cards(doc, method=None):
	"""Has desk draw the Recruitment home's Needs You and Upcoming Interviews cards with HRMS islands.
	Desk keeps the card's frame: its label and its menu. Both cards count Interviews, so desk shows them to
	interviewers too, and each island asks for only what the user may see."""
	if island := HOME_ISLANDS.get(doc.name):
		doc.set_onload("island", {"name": island, "props": {}})


@frappe.whitelist(methods=["GET"])
def get_needs_you_items() -> dict:
	"""What waits on the signed-in user, overdue first and then oldest first, for the Recruitment home.

	Whoever can read applicants gets the work of every open opening, by the rules the Hiring page counts
	with. Anyone else who can read interviews, like an interviewer, gets the interviews they sit on."""
	if frappe.has_permission("Job Applicant"):
		scope, items = "hiring", get_hiring_items()
	else:
		frappe.has_permission("Interview", throw=True)
		scope, items = "panel", get_panel_items(frappe.session.user)
	items.sort(key=lambda item: (not item["overdue"], str(item["since"] or "")))
	counts = Counter(item["group"] for item in items)
	counts.update(all=len(items), overdue=sum(item["overdue"] for item in items))
	return {"scope": scope, "counts": counts, "items": first_of_each_group(items)}


def first_of_each_group(items) -> list[dict]:
	"""The first items of each tab, in order. The counts cover the rest."""
	kept, taken = [], Counter()
	for item in items:
		if taken[item["group"]] < ITEMS_PER_GROUP:
			taken[item["group"]] += 1
			kept.append(item)
	return kept


def get_hiring_items() -> list[dict]:
	openings = dict(get_rows("Job Opening", {"status": "Open"}, ["name", "job_title"], as_list=True))
	if not openings:
		return []
	applicants = get_rows(
		"Job Applicant",
		{"job_title": ["in", list(openings)], "status": ["in", ["Applied", "Shortlisted", *RECORD_STATUSES]]},
		[*APPLICANT_FIELDS, "on_hold"],
	)

	def item(kind, applicant, since, detail, interview=None):
		return {
			"kind": kind,
			"group": NEEDS_YOU_GROUPS[kind],
			"overdue": kind in OVERDUE_KINDS,
			"since": since,
			"detail": detail,
			"applicant": applicant.name,
			"applicant_name": applicant.applicant_name,
			"job_opening": applicant.job_title,
			"opening_title": openings[applicant.job_title],
			# the pipeline tab that shows this work
			"status": ATTENTION_STATUSES[kind],
			"interview": interview,
		}

	items = []
	for applicant in applicants:
		if applicant.status == "Applied":
			items.append(item("review", applicant, applicant.creation, applicant.source or ""))
		elif applicant.status == "Shortlisted" and not applicant.on_hold:
			items.append(item("schedule", applicant, applicant.modified, _("Shortlisted")))

	live = [applicant for applicant in applicants if applicant.status in ("Interviewing", "Offered", "Hired")]
	records = ApplicantRecords(live)
	names = get_user_names(
		{
			user
			for interviews in records.interviews.values()
			for interview in interviews
			for user in interview.panel
		}
	)
	for applicant in live:
		info = get_page_status_info(records, applicant)
		if info["can_make_offer"]:
			cleared = info["interview"]
			detail = (
				_("{0} cleared").format(cleared.interview_type) if cleared.interview_type else _("Cleared")
			)
			items.append(item("offer", applicant, cleared.scheduled_on, detail, cleared.name))
		for interview in records.interviews.get(applicant.name, []):
			if kind := get_interview_kind(interview):
				detail = describe_interview_work(kind, interview, names)
				items.append(item(kind, applicant, interview.scheduled_on, detail, interview.name))

	by_name = {applicant.name: applicant for applicant in applicants}
	for offer, kind in iter_offer_attention(list(by_name)):
		if kind == "no_reply":
			detail, since = _("Offer sent {0}").format(short_date(offer.offer_date)), offer.offer_date
		else:
			since = offer.accepted_on or offer.offer_date
			detail = _("Offer accepted {0}").format(short_date(since)) if since else _("Offer accepted")
		items.append(item(kind, by_name[offer.job_applicant], since, detail))
	return items


def describe_interview_work(kind, interview, names) -> str:
	parts = [interview.interview_type, short_date(interview.scheduled_on)]
	if kind == "feedback":
		waiting = [user for user in interview.panel if user not in interview.feedback_from]
		if len(waiting) == 1:
			parts.append(_("Waiting on {0}").format(names.get(waiting[0]) or waiting[0]))
		else:
			parts.append(_("{0} of {1} submitted").format(len(interview.feedback_from), len(interview.panel)))
	else:
		labels = {"Cleared": _("{0} cleared"), "Rejected": _("{0} rejected")}
		results = Counter(result for result in interview.feedback_results if result in labels)
		parts.append(", ".join(labels[result].format(count) for result, count in results.items()))
	return " · ".join(part for part in parts if part)


def get_panel_items(user) -> list[dict]:
	"""The feedback the user owes and the interviews they sit on in the coming days."""
	interviews = get_panel_interviews(user)
	if not interviews:
		return []
	submitted = set(
		get_rows(
			"Interview Feedback",
			{"interview": ["in", [row.name for row in interviews]], "interviewer": user, "docstatus": 1},
			["interview"],
			pluck="interview",
		)
	)
	titles = get_opening_titles(interviews)
	today, now = getdate(), now_datetime()
	last_day = add_days(today, UPCOMING_DAYS - 1)
	items = []
	for interview in interviews:
		scheduled_on = getdate(interview.scheduled_on)
		if scheduled_on < today and interview.name not in submitted:
			kind, group = "feedback", "feedback"
		elif today <= scheduled_on <= last_day and get_interview_end(interview) > now:
			kind, group = "interview", "mine"
		else:
			continue
		items.append(
			{
				"kind": kind,
				"group": group,
				"overdue": kind == "feedback",
				"since": interview.scheduled_on,
				# a coming interview shows its day and time beside the row
				"detail": " · ".join(
					filter(
						None,
						[
							interview.interview_type,
							short_date(interview.scheduled_on) if kind == "feedback" else None,
						],
					)
				),
				"applicant": interview.job_applicant,
				"applicant_name": interview.applicant_name,
				"job_opening": None,
				"opening_title": titles.get(interview.job_opening),
				"status": None,
				"interview": interview.name,
				"from_time": str(interview.from_time or ""),
			}
		)
	return items


def get_panel_interviews(user, filters=None):
	"""The user's live interviews: not cancelled, and not yet decided."""
	names = get_rows(
		"Interview Detail", {"interviewer": user}, ["parent"], parent_doctype="Interview", pluck="parent"
	)
	if not names:
		return []
	return get_rows(
		"Interview",
		{
			"name": ["in", list(set(names))],
			"docstatus": 0,
			"status": ["in", INTERVIEW_ACTIVE],
			**(filters or {}),
		},
		INTERVIEW_FIELDS,
		"scheduled_on asc, from_time asc, creation asc",
	)


def get_opening_titles(interviews) -> dict:
	"""Titles of the interviews' openings. Read without the user's permissions: an interviewer may not read
	Job Opening, and an opening's title is public on the careers page."""
	openings = list({row.job_opening for row in interviews if row.job_opening})
	if not openings:
		return {}
	return dict(
		frappe.get_all(
			"Job Opening", filters={"name": ["in", openings]}, fields=["name", "job_title"], as_list=True
		)
	)


INTERVIEW_FIELDS = [
	"name",
	"interview_type",
	"scheduled_on",
	"from_time",
	"to_time",
	"job_applicant",
	"applicant_name",
	"job_opening",
	"creation",
]


@frappe.whitelist(methods=["GET"])
def get_upcoming_interviews(days: int = UPCOMING_DAYS, limit: int = 5) -> dict:
	"""Live interviews scheduled from today for `days` days, soonest first, for the Recruitment home.
	`count` covers every upcoming interview; `interviews` holds the first `limit`. Someone who can't read
	applicants, like an interviewer, gets only the interviews they sit on."""
	can_read_applicants = bool(frappe.has_permission("Job Applicant"))
	days = min(max(cint(days), 1), MAX_UPCOMING_DAYS)
	limit = min(max(cint(limit), 0), MAX_UPCOMING_ROWS)
	today = getdate()
	window = {"scheduled_on": ["between", [today, add_days(today, days - 1)]]}
	if can_read_applicants:
		rows = get_rows(
			"Interview",
			{"docstatus": ["<", 2], "status": ["!=", "Cancelled"], **window},
			INTERVIEW_FIELDS,
			"scheduled_on asc, from_time asc, creation asc",
		)
	else:
		frappe.has_permission("Interview", throw=True)
		rows = get_panel_interviews(frappe.session.user, window)
	now = now_datetime()
	upcoming = [row for row in rows if get_interview_end(row) > now]
	shown = upcoming[:limit]
	return {
		"count": len(upcoming),
		"interviews": describe_upcoming(shown) if can_read_applicants else describe_panel_upcoming(shown),
		"can_read_applicants": can_read_applicants,
	}


def get_interview_end(interview):
	"""When the interview ends; one without a time lasts until the end of its day."""
	end = interview.to_time or interview.from_time or timedelta(hours=23, minutes=59, seconds=59)
	return datetime.combine(getdate(interview.scheduled_on), (datetime.min + end).time())


def describe_upcoming(interviews):
	if not interviews:
		return []
	applicants = get_rows(
		"Job Applicant", {"name": ["in", [row.job_applicant for row in interviews]]}, APPLICANT_FIELDS
	)
	by_applicant = {applicant.name: applicant for applicant in applicants}
	opening_names = list({applicant.job_title for applicant in applicants if applicant.job_title})
	openings = dict(
		get_rows("Job Opening", {"name": ["in", opening_names]}, ["name", "job_title"], as_list=True)
	)
	panels, names = get_panels(interviews)
	# an interview whose applicant the user cannot read is left out
	return [
		get_upcoming_row(interview, by_applicant[interview.job_applicant], openings, panels, names)
		for interview in interviews
		if interview.job_applicant in by_applicant
	]


def describe_panel_upcoming(interviews):
	"""Rows for someone who can't read applicants: what the interview itself says, opened on its form."""
	titles = get_opening_titles(interviews)
	panels, names = get_panels(interviews)
	return [
		{
			"name": interview.name,
			"interview_type": interview.interview_type,
			"scheduled_on": interview.scheduled_on,
			"from_time": str(interview.from_time or ""),
			"job_applicant": interview.job_applicant,
			"applicant_name": interview.applicant_name,
			"job_opening": None,
			"opening_title": titles.get(interview.job_opening),
			"status": None,
			"panel": get_panel(interview, panels, names),
		}
		for interview in interviews
	]


def get_panels(interviews):
	panel_rows = get_rows(
		"Interview Detail",
		{"parent": ["in", [row.name for row in interviews]]},
		["parent", "interviewer"],
		parent_doctype="Interview",
	)
	return group_by(panel_rows, "parent"), get_user_names({row.interviewer for row in panel_rows})


def get_panel(interview, panels, names):
	return [
		{"user": row.interviewer, "full_name": names.get(row.interviewer) or row.interviewer}
		for row in panels.get(interview.name, [])
	]


def get_upcoming_row(interview, applicant, openings, panels, names):
	return {
		"name": interview.name,
		"interview_type": interview.interview_type,
		"scheduled_on": interview.scheduled_on,
		"from_time": str(interview.from_time or ""),
		"job_applicant": applicant.name,
		"applicant_name": applicant.applicant_name,
		"job_opening": applicant.job_title,
		"opening_title": openings.get(applicant.job_title) or applicant.job_title,
		"status": applicant.status,
		"panel": get_panel(interview, panels, names),
	}
