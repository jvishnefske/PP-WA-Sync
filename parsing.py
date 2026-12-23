"""Parsers for values that arrive as text from Wild Apricot audit logs and the PayPal API."""

import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
PAYMENT_MESSAGE = "Payment received via PayPal Express Checkout. Amount "
PROFILE_CREATED_MESSAGE = "PayPal Express Checkout subscription (recurring payment) created"
_AMOUNT = re.compile(r"Amount \$(\d{1,9}(?:,\d{3})*(?:\.\d{1,2})?)\.?(?:\s|$)")
_PAYPAL_LOCAL = re.compile(r"(\d{1,2}:\d{2}:\d{2} [A-Za-z]{3} \d{1,2}, \d{4}) (PST|PDT)")
_PROFILE_ID = re.compile(r"^I-[A-Za-z0-9]{1,32}$")
MAX_TEXT = 4096


def parse_audit_amount(message):
    """Amount in dollars from ``"... Amount $12.34."`` audit messages, or None."""
    if not isinstance(message, str) or len(message) > MAX_TEXT or PAYMENT_MESSAGE not in message:
        return None
    match = _AMOUNT.search(message)
    if not match:
        return None
    try:
        return Decimal(match.group(1).replace(",", ""))
    except InvalidOperation:
        return None


def parse_paypal_date(value):
    """PayPal audit timestamps: ``"10:15:00 Mar 05, 2021 PST"`` (Pacific) or ISO ``...Z`` (UTC).

    Returns an aware datetime, or None when the text is neither.
    """
    if not isinstance(value, str) or len(value) > 64:
        return None
    text = value.strip()
    local = _PAYPAL_LOCAL.fullmatch(text)
    if local:
        try:
            return datetime.strptime(local.group(1), "%H:%M:%S %b %d, %Y").replace(tzinfo=PACIFIC)
        except ValueError:
            return None
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None


MIN_YEAR, MAX_YEAR = 1900, 2200


def wa_date_to_datetime(wa_date):
    """Wild Apricot dates: ``2021-03-05T10:15:00-06:00`` (aware) or without offset (naive).

    Years outside 1900-2200 are refused: they never occur in real data and would overflow
    when converted to UTC.
    """
    if not isinstance(wa_date, str) or len(wa_date) > 64:
        raise ValueError("Wild Apricot date must be a short string")
    parsed = datetime.fromisoformat(wa_date.strip())
    if not MIN_YEAR <= parsed.year <= MAX_YEAR:
        raise ValueError(f"implausible year {parsed.year}")
    return parsed


def datetime_to_wa_date(py_date):
    """``YYYY-MM-DDTHH:MM:SS`` in UTC (naive values are taken as already UTC)."""
    if py_date.tzinfo is not None:
        py_date = py_date.astimezone(UTC)
    return py_date.replace(tzinfo=None, microsecond=0).isoformat(timespec="seconds")


def is_profile_id(value):
    """PayPal recurring-payment profile ids look like ``I-AB12CD34EF56``."""
    return isinstance(value, str) and bool(_PROFILE_ID.fullmatch(value))


def odata_string(value):
    """Quote a value for a Wild Apricot ``$filter`` string literal."""
    return "'" + str(value).replace("'", "''") + "'"
