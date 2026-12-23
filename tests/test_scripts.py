import io
import secrets
from contextlib import nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

import associate_payments as ap
import compare_payments_to_file as cmp
import database as db
import get_links
import get_paypal_subscription_ids as gsi
import sync
from paypal_client import PayPalError
from tests.conftest import obj

NOW = datetime(2024, 1, 20, 12, tzinfo=UTC)


class FakeWa:
    def __init__(self, status="PendingRenewal", invoices=None, renewal="2024-01-15T00:00:00", payments=None,
                 level="Monthly"):
        self.status = status
        self.invoices = invoices if invoices is not None else [
            obj(Id=500, Value=25.0, OrderType="MembershipRenewal", CreatedDate="2024-01-14T08:00:00")]
        self.renewal = renewal
        self.payments = payments or []
        self.level = level
        self.created_invoices = []
        self.created_payments = []
        self.allocations = []
        self.renewals = []

    def get_contact_by_id(self, contact_id):
        return obj(Id=contact_id, FirstName="Pat", LastName="Lee", Status=self.status,
                   MembershipLevel=obj(Name=self.level),
                   FieldValues=[obj(SystemCode="RenewalDue", Value=self.renewal)])

    def get_invoices_by_contact_id(self, contact_id, unpaid_only=False):
        return obj(Invoices=self.invoices)

    def get_payments_by_contact_id(self, contact_id, start, end):
        return obj(Payments=self.payments)

    def create_invoice(self, contact_id, value, **kwargs):
        self.created_invoices.append((contact_id, value, kwargs))
        self.invoices = [obj(Id=600, Value=float(value), OrderType="MembershipRenewal",
                             CreatedDate="2024-01-16T00:00:00")]

    def create_payment_for_contact_id(self, contact_id, amount, **kwargs):
        self.created_payments.append((contact_id, amount, kwargs))
        return obj(Id=900 + len(self.created_payments))

    def assign_payment_to_invoice(self, payment_id, invoice_id, amount):
        self.allocations.append((payment_id, invoice_id, amount))

    def set_member_renewal_date(self, contact_id, renewal, status):
        self.renewals.append((contact_id, renewal, status))


class FakePayPal:
    def __init__(self, state="Active", transactions=None, failures=0):
        self.state = state
        self.transactions = transactions if transactions is not None else [
            {"transaction_id": "TX1", "status": "Completed", "amount": {"value": "25.00"},
             "time_stamp": "2024-01-15T10:00:00Z"}]
        self.failures = failures

    def get_billing_agreement(self, profile_id):
        if self.failures:
            self.failures -= 1
            raise PayPalError("busy")
        if self.state is None:
            return None
        return {"state": self.state, "agreement_details": {"next_billing_date": "2024-02-15T10:00:00Z"}}

    def get_agreement_transactions(self, profile_id, start, end):
        self.range = (start, end)
        return {"agreement_transaction_list": self.transactions}


def context(session, wa, paypal, **overrides):
    session.add(db.Link(recurring_id="I-ONE", wa_id=42))
    session.commit()
    values = {"session": session, "wa": wa, "paypal": paypal, "now": NOW, "sleep": lambda _s: None}
    values.update(overrides)
    return ap.Context(**values)


def test_applies_payment_to_open_invoice(session):
    wa = FakeWa()
    paypal = FakePayPal()
    ctx = context(session, wa, paypal)
    assert ap.run(ctx) == {"applied": 1}
    assert wa.created_payments[0][0] == 42
    assert wa.created_payments[0][2]["tender_id"] == 506396
    assert wa.allocations == [(901, 500, "25.00")]
    assert wa.renewals[0][2] == "Active"
    assert paypal.range == (datetime(2024, 1, 4, tzinfo=UTC).date(), NOW.date())
    assert session.get(db.Payment, "TX1").wa_payment_id == "901"
    assert ap.run(ctx) == {"already processed": 1}


def test_unattended_run_leaves_decisions_for_a_person(session):
    wa = FakeWa(status="Active")
    assert ap.run(context(session, wa, FakePayPal())) == {"needs approval": 1}
    assert wa.created_payments == []


def test_interactive_approval_creates_invoice_then_payment(session):
    wa = FakeWa(status="Active", invoices=[])
    questions = []
    ctx = context(session, wa, FakePayPal(), approve=lambda q: questions.append(q) or True)
    assert ap.run(ctx) == {"applied": 1}
    assert wa.created_invoices[0][2]["order_type"] == "MembershipRenewal"
    assert wa.allocations == [(901, 600, "25.00")]
    assert "Pat Lee (42)" in questions[0]


def test_existing_same_day_payment_needs_review(session):
    wa = FakeWa(payments=[obj(Value=25.0, DocumentDate="2024-01-15T09:00:00")])
    assert ap.run(context(session, wa, FakePayPal())) == {"needs approval": 1}


def test_no_membership_and_no_invoice(session, new_session):
    wa = FakeWa(status="Active", invoices=[], renewal="", level="Non-Member")
    assert ap.run(context(session, wa, FakePayPal(), approve=lambda q: True)) == {"no active membership": 1}
    wa = FakeWa(status="Active", invoices=[], renewal="2024-02-14T00:00:00")
    session2 = new_session()
    answers = iter([True, False])
    assert ap.run(context(session2, wa, FakePayPal(), approve=lambda q: next(answers))) == {"no invoice": 1}
    assert wa.created_invoices == []


def test_skips_creation_transactions_and_test_mode(session, new_session):
    paypal = FakePayPal(transactions=[{"transaction_id": "TX0", "status": "Created", "amount": {"value": "0.00"},
                                       "time_stamp": "2024-01-15T10:00:00Z"}])
    assert ap.run(context(session, FakeWa(), paypal)) == {"profile creation": 1}
    session2 = new_session()
    outcome = ap.run(context(session2, FakeWa(), FakePayPal(), test_mode=True, test_contact_id=7))
    assert outcome == {"test mode: would apply TX1": 1}


def test_inactive_profile_is_marked_ended_and_paypal_retries(session, new_session):
    ctx = context(session, FakeWa(), FakePayPal(state="Cancelled", failures=2))
    assert ap.run(ctx) == {"ended": 1}
    assert session.get(db.Link, "I-ONE").ended
    failing = context(new_session(), FakeWa(), FakePayPal(failures=99))
    with pytest.raises(PayPalError):
        ap.run(failing)
    session3 = new_session()
    assert ap.run(context(session3, FakeWa(), FakePayPal(state=None))) == {"ended": 1}


def test_build_context_and_main(monkeypatch, session):
    monkeypatch.setenv("PPWA_TEST_MODE", "1")
    monkeypatch.delenv("PPWA_TEST_CONTACT_ID", raising=False)
    with pytest.raises(ap.settings.SettingsError):
        ap.build_context(ap.parse_args(["--no-interactive"]), session)
    monkeypatch.setenv("PPWA_TEST_CONTACT_ID", "7")
    monkeypatch.setenv("PPWA_LOOKBACK_DAYS", "3")
    ctx = ap.build_context(ap.parse_args(["--interactive"]), session)
    assert ctx.test_mode
    assert ctx.test_contact_id == 7
    assert ctx.days == 3
    assert ctx.approve is ap.prompt
    answers = iter(["maybe", "Y"])
    monkeypatch.setattr("builtins.input", lambda _question: next(answers))
    assert ap.prompt("ok?") is True
    monkeypatch.setattr(ap.db, "open_session", lambda: nullcontext(session))
    monkeypatch.setattr(ap, "run", lambda ctx: {})
    assert ap.main(["--no-interactive", "--days", "2"]) == 0


def test_get_links_scan_resume_and_save(session):
    pages = {0: {"created": {"I-A": 1}, "ended": {}, "items": 2},
             100: {"created": {}, "ended": {"I-B": 2}, "items": 2},
             200: {"created": {}, "ended": {}, "items": 0}}
    failures = {100: OSError("timeout")}

    def fetch(number, skip):
        if skip in failures:
            raise failures.pop(skip)
        return pages[skip]

    assert get_links.run(session, fetch=fetch, sleep=lambda _s: None) == (1, 1)
    assert session.get(db.Link, "I-A").wa_id == 1
    assert session.get(db.Link, "I-B").ended
    status = session.query(db.Status).one()
    assert status.complete
    assert status.skip == 200
    assert get_links.save_links(session, {"I-A": 1}, {"I-A": 1}) == (0, 1)


def test_get_links_gives_up_after_errors(session):
    def fetch(number, skip):
        raise OSError("down")

    created, ended, skip, finished = get_links.fetch_pages(500, fetch=fetch, sleep=lambda _s: None)
    assert (created, ended, skip, finished) == ({}, {}, 500, False)
    get_links.run(session, fetch=fetch, sleep=lambda _s: None)
    get_links.run(session, fetch=lambda number, skip: {"created": {}, "ended": {}, "items": 0},
                  sleep=lambda _s: None)
    assert session.query(db.Status).count() == 1


def test_compare_payments(monkeypatch):
    rows = cmp.read_rows(io.StringIO("firstname, lastname, email, paymentdate, amount\n"
                                     "Pat, Lee, p@l.org, 2021-01-01T00:00:01+06:00, 25.00\n"
                                     "Al, Bo, a@b.org, 2021-01-01T00:00:01+00:00, 10\n"
                                     "No, One, n@o.org, 2021-01-01T00:00:01+00:00, 5\n"))
    created = []

    class Wa:
        def get_members_by_email_and_name(self, email, first, last):
            return {"p@l.org": [obj(Id=1, DisplayName="Lee, Pat")], "a@b.org": [obj(Id=2, DisplayName="Bo, Al")],
                    "n@o.org": []}[email]

        def get_payments_by_contact_id(self, contact_id):
            return obj(Payments=[obj(Value=25.0, DocumentDate="2020-12-31T19:00:00+00:00")] if contact_id == 1 else [])

        def create_payment_for_contact_id(self, contact_id, amount, pay_date=None):
            created.append((contact_id, amount))

    unmatched = cmp.compare(rows, wa=Wa(), confirm=lambda q: True)
    assert [row["email"] for row in unmatched] == ["a@b.org"]
    assert created == [(2, "10")]


def test_subscription_ids_csv(monkeypatch, tmp_path):
    monkeypatch.setattr(gsi.generalfunctions, "get_contact_and_subscription_ids",
                        lambda number, skip: [dict.fromkeys(gsi.FIELDS, "v")])
    monkeypatch.setenv("PPWA_DATA_DIR", str(tmp_path))
    assert gsi.main(["--output", "out.csv"]) == 0
    assert (tmp_path / "out.csv").read_text().splitlines()[0] == ",".join(gsi.FIELDS)


@pytest.mark.parametrize("name", ["../out.csv", "/var/out.csv", "sub/out.csv", "..", ""])
def test_subscription_ids_output_stays_in_data_dir(monkeypatch, tmp_path, name):
    monkeypatch.setattr(gsi.generalfunctions, "get_contact_and_subscription_ids",
                        lambda number, skip: pytest.fail("no rows should be fetched"))
    monkeypatch.setenv("PPWA_DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(SystemExit) as exit_info:
        gsi.main(["--output", name])
    assert exit_info.value.code == 2
    assert not (tmp_path / "out.csv").exists()


def test_sync_exit_codes(monkeypatch, session):
    monkeypatch.setattr(sync.db, "open_session", lambda: nullcontext(session))
    monkeypatch.setattr(sync.get_links, "run", lambda s: (0, 0))
    monkeypatch.setattr(sync.associate_payments, "build_context", lambda args, s: SimpleNamespace(args=args))
    monkeypatch.setattr(sync.associate_payments, "run", lambda ctx: {"applied": 2})
    assert sync.main([]) == 0
    monkeypatch.setattr(sync.associate_payments, "run", lambda ctx: {"needs approval": 1})
    assert sync.main([]) == 3


def test_compare_main(monkeypatch, tmp_path):
    csv_file = tmp_path / "p.csv"
    csv_file.write_text("firstname,lastname,email,paymentdate,amount\n")
    monkeypatch.setenv("PPWA_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cmp, "compare", lambda rows, confirm=None: [])
    assert cmp.main(["p.csv"]) == 0
    monkeypatch.setattr(cmp, "compare", lambda rows, confirm=None: [{"email": "x"}])
    assert cmp.main(["p.csv"]) == 0


def test_compare_main_refuses_paths_outside_data_dir(monkeypatch, tmp_path):
    outside = tmp_path / "secret.csv"
    outside.write_text("firstname,lastname,email,paymentdate,amount\n")
    monkeypatch.setenv("PPWA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(cmp, "compare", lambda rows, confirm=None: pytest.fail("nothing should be read"))
    for name in ("../secret.csv", str(outside)):
        with pytest.raises(SystemExit) as exit_info:
            cmp.main([name])
        assert exit_info.value.code == 2


def test_paypal_functions_use_environment(monkeypatch):
    import paypalfunctions

    paypalfunctions.client.cache_clear()
    monkeypatch.setenv("PAYPAL_CLIENT_ID", "id")
    monkeypatch.setenv("PAYPAL_CLIENT_SECRET", secrets.token_hex(8))
    monkeypatch.setenv("PAYPAL_MODE", "sandbox")
    client = paypalfunctions.client()
    assert client.base == "https://api-m.sandbox.paypal.com"
    monkeypatch.setattr(client, "get_billing_agreement", lambda pid: {"id": pid})
    monkeypatch.setattr(client, "get_agreement_transactions", lambda pid, s, e: {"range": (s, e)})
    assert paypalfunctions.get_billing_agreement("I-A") == {"id": "I-A"}
    assert paypalfunctions.get_agreement_transactions("I-A", 1, 2) == {"range": (1, 2)}
    paypalfunctions.client.cache_clear()


def test_model_reprs(session):
    assert "I-A" in repr(db.Link(recurring_id="I-A", wa_id=1))
    assert "skip=3" in repr(db.Status(id=1, skip=3, complete=False))
    assert "TX" in repr(db.Payment(pp_transaction_id="TX", wa_payment_id="9"))
