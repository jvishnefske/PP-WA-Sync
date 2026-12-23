"""Minimal PayPal REST client for billing agreements (replaces the archived paypalrestsdk).

Credentials are passed in by the caller (see settings.paypal_credentials); nothing is read
from source files.
"""

import time
from urllib.parse import quote

import requests

from parsing import is_profile_id

API_BASE = {"live": "https://api-m.paypal.com", "sandbox": "https://api-m.sandbox.paypal.com"}
TIMEOUT = 30


class PayPalError(RuntimeError):
    """PayPal could not be reached or answered with a server error; the call may be retried."""


class PayPalClient:
    def __init__(self, client_id, client_secret, mode, session=None, clock=time.monotonic):
        if mode not in API_BASE:
            raise ValueError("mode must be 'live' or 'sandbox'")
        self._auth = (client_id, client_secret)
        self.base = API_BASE[mode]
        self.session = session or requests.Session()
        self._clock = clock
        self._token = None
        self._expires = 0.0

    def _access_token(self):
        if self._token and self._clock() < self._expires:
            return self._token
        try:
            response = self.session.post(f"{self.base}/v1/oauth2/token", auth=self._auth,
                                         data={"grant_type": "client_credentials"},
                                         headers={"Accept": "application/json"}, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise PayPalError("PayPal token request failed") from exc
        if response.status_code != 200:
            raise PayPalError(f"PayPal token request failed with HTTP {response.status_code}")
        body = response.json()
        self._token = body["access_token"]
        self._expires = self._clock() + max(int(body.get("expires_in", 0)) - 60, 0)
        return self._token

    def _get(self, path, params=None):
        try:
            response = self.session.get(f"{self.base}{path}", params=params, timeout=TIMEOUT,
                                        headers={"Authorization": f"Bearer {self._access_token()}",
                                                 "Accept": "application/json"})
        except requests.RequestException as exc:
            raise PayPalError(f"GET {path} failed") from exc
        if response.status_code == 404:
            return None
        if response.status_code >= 500:
            raise PayPalError(f"GET {path} failed with HTTP {response.status_code}")
        response.raise_for_status()
        return response.json()

    @staticmethod
    def _agreement_path(agreement_id):
        if not is_profile_id(agreement_id):
            raise ValueError(f"not a billing agreement id: {agreement_id!r}")
        return f"/v1/payments/billing-agreements/{quote(agreement_id, safe='')}"

    def get_billing_agreement(self, agreement_id):
        """The agreement as a dict, or None if PayPal does not know it."""
        return self._get(self._agreement_path(agreement_id))

    def get_agreement_transactions(self, agreement_id, start_date, end_date):
        """``{"agreement_transaction_list": [...]}`` for the date range, or None."""
        return self._get(self._agreement_path(agreement_id) + "/transactions",
                         params={"start_date": str(start_date), "end_date": str(end_date)})
