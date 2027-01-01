import functools
import inspect
from contextlib import contextmanager

import frappe

__version__ = "17.0.0-dev"


def refetch_resource(cache_key: str | list, user=None):
	frappe.publish_realtime(
		"hrms:refetch_resource",
		{"cache_key": cache_key},
		user=user or frappe.session.user,
		after_commit=True,
	)


def get_region(company=None):
	"""Return the country used to resolve regional overrides, based on flag,
	company or global settings. Mirrors erpnext.get_region.

	You can also set the global company flag in `frappe.flags.company`.
	"""
	if not company:
		company = frappe.local.flags.company

	if company:
		return frappe.get_cached_value("Company", company, "country")

	return frappe.flags.country or frappe.get_system_settings("country")


@contextmanager
def use_company_region(company: str | None):
	"""Resolve regional overrides from the company's country inside this block.

	Without it, overrides follow System Settings > Country, so on a site with
	companies in more than one country, only one country gets its regional logic.
	Does nothing if `company` is not set.
	"""
	if not company:
		yield
		return

	previous = frappe.local.flags.company
	frappe.local.flags.company = company
	try:
		yield
	finally:
		frappe.local.flags.company = previous


def allow_regional(fn):
	"""Decorator to make a function regionally overridable. Mirrors
	erpnext.allow_regional so HRMS functions can be overridden per region via the
	`regional_overrides` hook.

	Example:
	@hrms.allow_regional
	def myfunction():
	  pass"""

	@functools.wraps(fn)
	def caller(*args, **kwargs):
		overrides = frappe.get_hooks("regional_overrides", {}).get(get_region())
		function_path = f"{inspect.getmodule(fn).__name__}.{fn.__name__}"

		if not overrides or function_path not in overrides:
			return fn(*args, **kwargs)

		# Priority given to last installed app
		return frappe.get_attr(overrides[function_path][-1])(*args, **kwargs)

	return caller
