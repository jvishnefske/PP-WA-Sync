"""Fuzz the parsers for Wild Apricot audit-log text and PayPal values (parsing.py).

The first input byte picks the parser; the rest is UTF-8 text.
"""
import sys
from datetime import UTC
from decimal import Decimal

import atheris

with atheris.instrument_imports():
    from parsing import (
        datetime_to_wa_date,
        is_profile_id,
        odata_string,
        parse_audit_amount,
        parse_paypal_date,
        wa_date_to_datetime,
    )


def _amounts_after_marker(text):
    """Every number written right after an ``Amount $`` marker, read independently of the parser."""
    values = []
    for chunk in text.split("Amount $")[1:]:
        digits = ""
        for ch in chunk:
            if ch.isascii() and (ch.isdigit() or ch in ".,"):
                digits += ch
            else:
                break
        digits = digits.replace(",", "").rstrip(".")
        if digits and digits.count(".") <= 1:
            values.append(Decimal(digits))
    return values


def check_amount(text):
    amount = parse_audit_amount(text)
    if amount is not None:
        assert isinstance(amount, Decimal)
        assert amount >= 0
        assert amount.as_tuple().exponent >= -2
        assert amount in _amounts_after_marker(text), (text, amount)


def check_paypal_date(text):
    parsed = parse_paypal_date(text)
    if parsed is not None:
        assert parsed.tzinfo is not None
        utc = parsed.astimezone(UTC)
        if text.strip().endswith("Z"):
            assert utc.strftime("%Y-%m-%dT%H:%M:%SZ") == text.strip()


def check_wa_date(text):
    try:
        parsed = wa_date_to_datetime(text)
    except ValueError:
        return
    assert wa_date_to_datetime(datetime_to_wa_date(parsed)).replace(tzinfo=None) == \
        (parsed.astimezone(UTC) if parsed.tzinfo else parsed).replace(tzinfo=None, microsecond=0)


def check_quoting(text):
    literal = odata_string(text)
    body = literal[1:-1]
    assert literal[0] == literal[-1] == "'"
    assert body.replace("''", "").count("'") == 0
    assert body.replace("''", "'") == text
    if is_profile_id(text):
        assert not any(ch in text for ch in "/.%?#&\\ ")


CHECKS = (check_amount, check_paypal_date, check_wa_date, check_quoting)


def test_one_input(data):
    if not data:
        return
    try:
        text = data[1:].decode("utf-8")
    except UnicodeDecodeError:
        return
    CHECKS[data[0] % len(CHECKS)](text)


def main():
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
