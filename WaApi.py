"""Wild Apricot public API v2 client (adapted from Wild Apricot's ApiSamples), using requests.

Example::

    api = WaApi.WaApiClient()
    api.authenticate_with_apikey(settings.wa_api_key())
    accounts = api.execute_request("/v2.2/Accounts")
"""

import base64
import json
import logging
from datetime import UTC, datetime, timedelta

import requests

log = logging.getLogger(__name__)
TIMEOUT = 60


class ApiException(Exception):
    def __init__(self, value):
        super().__init__(value)
        self.value = value

    def __str__(self):
        return repr(self.value)


class ApiObject:
    """Represent any api call input or output object (attribute access to JSON fields)."""

    def __init__(self, state):
        self.__dict__ = {key: _wrap(value) for key, value in state.items()}

    def __str__(self):
        return json.dumps(self.__dict__, cls=_ApiObjectEncoder)

    def __repr__(self):
        return str(self)


def _wrap(value):
    if isinstance(value, dict):
        return ApiObject(value)
    if isinstance(value, list):
        return [_wrap(item) for item in value]
    return value


class _ApiObjectEncoder(json.JSONEncoder):
    def default(self, o):
        if isinstance(o, ApiObject):
            return o.__dict__
        return super().default(o)


class WaApiClient:
    """Wild apricot API client."""

    auth_endpoint = "https://oauth.wildapricot.org/auth/token"
    api_endpoint = "https://api.wildapricot.org"

    def __init__(self, client_id=None, client_secret=None, session=None):
        self.client_id = client_id
        self.client_secret = client_secret
        self.session = session or requests.Session()
        self._token = None
        self._api_key = None

    def _request_token(self, data, auth_user, auth_secret):
        basic = base64.standard_b64encode(f"{auth_user}:{auth_secret}".encode()).decode()
        response = self.session.post(self.auth_endpoint, data=data, timeout=TIMEOUT,
                                     headers={"Authorization": "Basic " + basic,
                                              "Content-Type": "application/x-www-form-urlencoded"})
        response.raise_for_status()
        token = _wrap(response.json())
        token.retrieved_at = datetime.now(UTC)
        return token

    def authenticate_with_apikey(self, api_key, scope=None):
        """Authenticate with the account's API key; the token is used by execute_request."""
        self._api_key = api_key
        self._token = self._request_token({"grant_type": "client_credentials", "scope": scope or "auto"},
                                          "APIKEY", api_key)

    def execute_request(self, api_url, api_request_object=None, method=None, log_body=False, dry_run=False):
        """Perform an API request and return ApiObject(s).

        ``log_body`` logs the request body; ``dry_run`` only logs the request and sends nothing.
        """
        if self._token is None:
            raise ApiException("Access token is not obtained. Call authenticate_with_apikey first.")
        if not api_url.startswith("https://"):
            api_url = self.api_endpoint + api_url
        method = method or ("GET" if api_request_object is None else "POST")
        body = None if api_request_object is None else json.dumps(api_request_object, cls=_ApiObjectEncoder)
        if log_body:
            log.info("%s %s %s", method, api_url, body)
        if dry_run:
            log.info("Test mode, not sending %s %s", method, api_url)
            return None
        response = self.session.request(method, api_url, data=body, timeout=TIMEOUT, headers={
            "Content-Type": "application/json", "Accept": "application/json",
            "Authorization": "Bearer " + self._get_access_token()})
        if response.status_code == 400:
            raise ApiException(response.text)
        response.raise_for_status()
        return _wrap(response.json()) if response.content else None

    def _get_access_token(self):
        expires_at = self._token.retrieved_at + timedelta(seconds=self._token.expires_in - 100)
        if datetime.now(UTC) > expires_at:
            log.info("Refreshing Wild Apricot token")
            self.authenticate_with_apikey(self._api_key)
        return self._token.access_token
