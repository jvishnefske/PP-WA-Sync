import pathlib
import secrets
from datetime import UTC, datetime
from decimal import Decimal

import pytest

import settings
from parsing import (
    datetime_to_wa_date,
    is_profile_id,
    odata_string,
    parse_audit_amount,
    parse_paypal_date,
    wa_date_to_datetime,
)

MSG = "Payment received via PayPal Express Checkout. Amount "


@pytest.mark.parametrize(("message", "expected"), [
    (MSG + "$25.00.", Decimal("25.00")), (MSG + "$25.", Decimal("25")), (MSG + "$1,234.50. Thanks", Decimal("1234.50")),
    (MSG + "$7", Decimal("7")),
])
def test_parse_audit_amount(message, expected):
    assert parse_audit_amount(message) == expected


@pytest.mark.parametrize("message", [None, 5, "", "Amount $25.00.", MSG, MSG + "$", MSG + "$abc.", MSG + "$25.000.",
                                     MSG + "$" + "9" * 20, MSG + "x" * 5000])
def test_parse_audit_amount_rejects(message):
    assert parse_audit_amount(message) is None


def test_parse_paypal_date():
    pst = parse_paypal_date("10:15:00 Jan 05, 2021 PST")
    assert pst.astimezone(UTC) == datetime(2021, 1, 5, 18, 15, tzinfo=UTC)
    pdt = parse_paypal_date("10:15:00 Jul 05, 2021 PDT")
    assert pdt.astimezone(UTC) == datetime(2021, 7, 5, 17, 15, tzinfo=UTC)
    assert parse_paypal_date("2021-03-05T10:15:00Z") == datetime(2021, 3, 5, 10, 15, tzinfo=UTC)
    for bad in (None, "", "yesterday", "99:99:99 Jan 05, 2021 PST", "10:15:00 Foo 05, 2021 PST", "x" * 100):
        assert parse_paypal_date(bad) is None


def test_wa_dates_round_trip():
    aware = wa_date_to_datetime("2021-03-05T10:15:00-06:00")
    assert datetime_to_wa_date(aware) == "2021-03-05T16:15:00"
    assert datetime_to_wa_date(wa_date_to_datetime("2021-03-05T10:15:00")) == "2021-03-05T10:15:00"
    with pytest.raises(ValueError):
        wa_date_to_datetime(None)
    # Regressions found by fuzz_audit_parsing: zero-padded years, out-of-range years.
    assert datetime_to_wa_date(datetime(1999, 1, 2, 3, 4, 5, 6, tzinfo=UTC)) == "1999-01-02T03:04:05"
    for bad in ("0021-03-05T10:00:00-06:00", "0001-01-01T00:00:00+05:00", "9999-12-31T23:00:00-05:00", "x" * 70):
        with pytest.raises(ValueError):
            wa_date_to_datetime(bad)


def test_profile_ids_and_quoting():
    assert is_profile_id("I-AB12CD34EF56")
    assert not is_profile_id("I-../../x")
    assert not is_profile_id("B-123")
    assert not is_profile_id(None)
    assert odata_string("O'Neil") == "'O''Neil'"


def test_settings_from_environment(tmp_path):
    client_secret = secrets.token_hex(8)
    env = {"PAYPAL_CLIENT_ID": "id", "PAYPAL_CLIENT_SECRET": client_secret, "PAYPAL_MODE": "Sandbox"}
    assert settings.paypal_credentials(env) == ("id", client_secret, "sandbox")
    with pytest.raises(settings.SettingsError):
        settings.paypal_credentials({**env, "PAYPAL_MODE": "prod"})
    with pytest.raises(settings.SettingsError):
        settings.paypal_credentials({"PAYPAL_MODE": "live"})
    key_file = tmp_path / "wa-key"
    key_file.write_text("abc\n")
    assert settings.wa_api_key({"WA_API_KEY_FILE": str(key_file)}) == "abc"
    assert settings.wa_api_key({"WA_API_KEY": "k"}) == "k"
    empty = tmp_path / "empty"
    empty.write_text("")
    with pytest.raises(settings.SettingsError):
        settings.wa_api_key({"WA_API_KEY_FILE": str(empty)})
    with pytest.raises(settings.SettingsError):
        settings.wa_api_key({})
    assert settings.database_url({}) == "sqlite:///database"
    assert settings.int_setting("N", 4, {"N": "9"}) == 9
    assert settings.int_setting("N", 4, {}) == 4
    with pytest.raises(settings.SettingsError):
        settings.int_setting("N", 4, {"N": "-1"})
    assert settings.test_mode({"PPWA_TEST_MODE": "1"})
    assert not settings.test_mode({})


def test_paypal_credentials_never_come_from_source():
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent
    for path in root.glob("*.py"):
        text = path.read_text()
        assert "client_secret\":" not in text.replace(" ", ""), path
        assert "paypalrestsdk.configure" not in text, path


def test_data_file_is_confined_to_the_data_dir(tmp_path):
    env = {"PPWA_DATA_DIR": str(tmp_path)}
    assert settings.data_dir(env) == tmp_path.resolve()
    assert settings.data_file("report.csv", env) == tmp_path.resolve() / "report.csv"
    assert settings.data_dir({}) == pathlib.Path.cwd().resolve()
    for bad in ("../report.csv", "/etc/passwd", "sub/report.csv", "..", ".", ""):
        with pytest.raises(settings.SettingsError):
            settings.data_file(bad, env)


def test_data_file_refuses_a_link_out_of_the_data_dir(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "link.csv").symlink_to(tmp_path / "elsewhere.csv")
    with pytest.raises(settings.SettingsError):
        settings.data_file("link.csv", {"PPWA_DATA_DIR": str(data)})
