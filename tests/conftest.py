from contextlib import ExitStack

import pytest

import database as db
from WaApi import ApiObject


def obj(**fields):
    return ApiObject(fields)


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.content = b"" if payload is None else b"x"

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"HTTP {self.status_code}")


class FakeSession:
    """requests.Session stand-in: queue responses per (method, url prefix)."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def _answer(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        for (route_method, prefix), answer in self.routes.items():
            if route_method == method and url.startswith(prefix):
                result = answer(url, kwargs) if callable(answer) else answer
                if isinstance(result, Exception):
                    raise result
                return result
        raise AssertionError(f"unexpected {method} {url}")

    def post(self, url, **kwargs):
        return self._answer("POST", url, **kwargs)

    def get(self, url, **kwargs):
        return self._answer("GET", url, **kwargs)

    def request(self, method, url, **kwargs):
        return self._answer(method, url, **kwargs)


@pytest.fixture
def session():
    with db.open_session("sqlite://") as opened:
        yield opened


@pytest.fixture
def new_session():
    """Factory for extra in-memory databases; every one is closed after the test."""
    with ExitStack() as stack:
        yield lambda: stack.enter_context(db.open_session("sqlite://"))
