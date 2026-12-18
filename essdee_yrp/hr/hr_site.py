import frappe
import requests

SETTINGS_DOCTYPE = "SD YRP MRP Settings"
TIMEOUT_SECONDS = 30


class HrSite:
	"""Token-authenticated REST client for the HR site set in SD YRP MRP Settings."""

	def __init__(self, url="", api_key="", api_secret=""):
		self.url = url
		self.api_key = api_key
		self.api_secret = api_secret

	@classmethod
	def from_settings(cls, settings=None):
		settings = settings or frappe.get_single(SETTINGS_DOCTYPE)
		return cls(
			url=(settings.get("hr_site_url") or "").strip().rstrip("/"),
			api_key=(settings.get("hr_api_key") or "").strip(),
			api_secret=settings.get_password("hr_api_secret", raise_exception=False) or "",
		)

	@property
	def is_configured(self):
		return bool(self.url and self.api_key and self.api_secret)

	@property
	def headers(self):
		return {"Accept": "application/json", "Authorization": f"token {self.api_key}:{self.api_secret}"}

	def send(
		self, method, path, phase, *, check_status=True, timeout=TIMEOUT_SECONDS, is_write=False, **kwargs
	):
		"""One request, never retried; connection failures, and HTTP errors when `check_status`, throw sanitized HR errors."""
		failure = None
		try:
			send_request = getattr(requests, method)
			# A redirect would turn a POST into a body-less GET, so it is treated as a wrong HR Site URL.
			response = send_request(
				f"{self.url}{path}", headers=self.headers, timeout=timeout, allow_redirects=False, **kwargs
			)
			if response.is_redirect:
				failure = ("Redirect", response.status_code, False)
			elif check_status:
				response.raise_for_status()
		except requests.RequestException as error:
			failure = (
				type(error).__name__,
				getattr(error.response, "status_code", None),
				isinstance(error, requests.Timeout),
			)
		# Frappe logging captures sys.exc_info() for telemetry. Leave the upstream
		# handler first and retain only safe classification values, never the exception.
		if failure is not None:
			throw_request_failure(phase, *failure, is_write=is_write)
		return response


def throw_request_failure(phase, category, status, timed_out=False, is_write=False):
	"""Logs the failure category only, never credentials or HR content, and throws a generic message."""
	frappe.log_error(
		title=f"HR {phase} request failed",
		message=f"Failure: {category}; HTTP status: {status or 'unavailable'}",
		defer_insert=True,
	)
	if timed_out and is_write:
		frappe.throw(
			"The HR site did not answer in time. It may still have finished this, so reload before trying again.",
			title="HR connection timed out",
		)
	if timed_out:
		frappe.throw("The HR connection timed out. Please try again.", title="HR connection timed out")
	if status in (401, 403):
		frappe.throw(
			"HR rejected the API credentials. Ask your administrator to check the HR integration settings.",
			title="HR authentication failed",
		)
	frappe.throw(
		"Unable to connect to HR or complete the request. Please try again or contact your administrator.",
		title="HR request failed",
	)
