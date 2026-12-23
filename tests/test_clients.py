import json
import secrets
from datetime import UTC, datetime, timedelta

import pytest
import requests

from paypal_client import PayPalClient, PayPalError
from tests.conftest import FakeResponse, FakeSession
from WaApi import ApiException, ApiObject, WaApiClient

BASE = "https://api-m.sandbox.paypal.com"


TOKEN = secrets.token_hex(8)
WA_TOKEN = secrets.token_hex(8)


def paypal(routes, clock=lambda: 0.0):
    routes = {("POST", f"{BASE}/v1/oauth2/token"): FakeResponse(200, {"access_token": TOKEN, "expires_in": 3600}),
              **routes}
    session = FakeSession(routes)
    return PayPalClient("id", "secret", "sandbox", session=session, clock=clock), session


def test_paypal_agreement_and_transactions_use_one_token():
    client, session = paypal({
        ("GET", f"{BASE}/v1/payments/billing-agreements/I-ABC123/transactions"):
            FakeResponse(200, {"agreement_transaction_list": []}),
        ("GET", f"{BASE}/v1/payments/billing-agreements/I-ABC123"): FakeResponse(200, {"state": "Active"}),
    })
    assert client.get_billing_agreement("I-ABC123") == {"state": "Active"}
    assert client.get_agreement_transactions("I-ABC123", "2024-01-01", "2024-01-16") == {
        "agreement_transaction_list": []}
    assert [c[0] for c in session.calls].count("POST") == 1
    get = session.calls[-1]
    assert get[2]["params"] == {"start_date": "2024-01-01", "end_date": "2024-01-16"}
    assert get[2]["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert session.calls[0][2]["auth"] == ("id", "secret")


def test_paypal_token_refreshes_after_expiry():
    now = [0.0]
    client, session = paypal({("GET", f"{BASE}/v1/payments/"): FakeResponse(200, {})}, clock=lambda: now[0])
    client.get_billing_agreement("I-A")
    now[0] = 4000
    client.get_billing_agreement("I-A")
    assert [c[0] for c in session.calls].count("POST") == 2


def test_paypal_errors():
    client, _ = paypal({("GET", f"{BASE}/v1/payments/billing-agreements/I-GONE"): FakeResponse(404),
                        ("GET", f"{BASE}/v1/payments/billing-agreements/I-DOWN"): FakeResponse(503),
                        ("GET", f"{BASE}/v1/payments/billing-agreements/I-NET"): requests.ConnectionError("x"),
                        ("GET", f"{BASE}/v1/payments/billing-agreements/I-BAD"): FakeResponse(401)})
    assert client.get_billing_agreement("I-GONE") is None
    with pytest.raises(PayPalError):
        client.get_billing_agreement("I-DOWN")
    with pytest.raises(PayPalError):
        client.get_billing_agreement("I-NET")
    with pytest.raises(requests.HTTPError):
        client.get_billing_agreement("I-BAD")
    with pytest.raises(ValueError):
        client.get_billing_agreement("../oauth2/token")
    with pytest.raises(ValueError):
        PayPalClient("a", "b", "production")


def test_paypal_token_failures():
    for answer in (FakeResponse(401), requests.ConnectionError("x")):
        client = PayPalClient("id", "s", "live", session=FakeSession(
            {("POST", "https://api-m.paypal.com/v1/oauth2/token"): answer}))
        with pytest.raises(PayPalError):
            client.get_billing_agreement("I-A")


def wa_client(routes):
    session = FakeSession({("POST", WaApiClient.auth_endpoint):
                           FakeResponse(200, {"access_token": WA_TOKEN, "expires_in": 1800}), **routes})
    client = WaApiClient(session=session)
    client.authenticate_with_apikey("key")
    return client, session


def test_wa_execute_request_wraps_json():
    client, session = wa_client({("GET", "https://api.wildapricot.org/v2.2/Accounts"):
                                 FakeResponse(200, [{"Id": 1, "Resources": [{"Name": "Contacts", "Url": "u"}]}]),
                                 ("POST", "https://api.wildapricot.org/x"): FakeResponse(200, None)})
    accounts = client.execute_request("/v2.2/Accounts")
    assert accounts[0].Resources[0].Name == "Contacts"
    assert client.execute_request("/x", api_request_object={"a": ApiObject({"b": 1})}) is None
    assert json.loads(session.calls[-1][2]["data"]) == {"a": {"b": 1}}
    assert session.calls[0][2]["headers"]["Authorization"].startswith("Basic ")
    assert client.execute_request("/x", api_request_object={}, dry_run=True, log_body=True) is None


def test_wa_errors_and_refresh():
    client, session = wa_client({("GET", "https://api.wildapricot.org/bad"): FakeResponse(400, text="nope")})
    with pytest.raises(ApiException) as err:
        client.execute_request("/bad")
    assert "nope" in str(err.value)
    client._token.retrieved_at = datetime.now(UTC) - timedelta(hours=1)
    with pytest.raises(ApiException):
        client.execute_request("/bad")
    assert [c[0] for c in session.calls].count("POST") == 2
    with pytest.raises(ApiException):
        WaApiClient().execute_request("/x")
    assert str(ApiObject({"a": [1, {"b": 2}]})) == '{"a": [1, {"b": 2}]}'
    assert repr(ApiObject({})) == "{}"
