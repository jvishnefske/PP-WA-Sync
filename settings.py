"""Settings come only from the environment (never from source files).

Required for a sync run:
  WA_API_KEY            Wild Apricot API key (or WA_API_KEY_FILE: path to a file holding it)
  PAYPAL_CLIENT_ID      PayPal REST app client id
  PAYPAL_CLIENT_SECRET  PayPal REST app secret
  PAYPAL_MODE           "live" or "sandbox"
Optional:
  PPWA_DATABASE_URL     SQLAlchemy URL of the link/payment database (default sqlite:///database)
  PPWA_LOOKBACK_DAYS    days of PayPal transactions to examine (default 16)
  PPWA_TENDER_ID        Wild Apricot tender id used for PayPal payments (default 506396)
  PPWA_TEST_MODE        "1" to make no changes; PPWA_TEST_CONTACT_ID then names the contact to read
"""

import os


class SettingsError(RuntimeError):
    """A required setting is missing or invalid."""


def _require(environ, name):
    value = environ.get(name, "").strip()
    if not value:
        raise SettingsError(f"{name} must be set in the environment")
    return value


def wa_api_key(environ=None):
    environ = os.environ if environ is None else environ
    path = environ.get("WA_API_KEY_FILE", "").strip()
    if path:
        with open(path) as handle:
            key = handle.read().strip()
        if not key:
            raise SettingsError(f"WA_API_KEY_FILE {path} is empty")
        return key
    return _require(environ, "WA_API_KEY")


def paypal_credentials(environ=None):
    """``(client_id, client_secret, mode)`` from the environment."""
    environ = os.environ if environ is None else environ
    mode = _require(environ, "PAYPAL_MODE").lower()
    if mode not in ("live", "sandbox"):
        raise SettingsError("PAYPAL_MODE must be 'live' or 'sandbox'")
    return _require(environ, "PAYPAL_CLIENT_ID"), _require(environ, "PAYPAL_CLIENT_SECRET"), mode


def database_url(environ=None):
    environ = os.environ if environ is None else environ
    return environ.get("PPWA_DATABASE_URL", "").strip() or "sqlite:///database"


def int_setting(name, default, environ=None):
    environ = os.environ if environ is None else environ
    raw = environ.get(name, "").strip()
    if not raw:
        return default
    if not raw.isdigit():
        raise SettingsError(f"{name} must be a whole number")
    return int(raw)


def test_mode(environ=None):
    environ = os.environ if environ is None else environ
    return environ.get("PPWA_TEST_MODE", "").strip().lower() in ("1", "true", "yes")
