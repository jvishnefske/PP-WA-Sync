"""associate_payments.py: for every active recurring profile in the database, look at PayPal
transactions from the last few days. When a transaction pays an open membership invoice of
the linked Wild Apricot contact, create the payment in Wild Apricot, allocate it to the
invoice and move the renewal date. Processed transactions are recorded so they are never
applied twice.

Runs unattended by default (systemd timer): anything that needs a person's decision is
logged and left for the next interactive run (``--interactive``).
"""

import argparse
import logging
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

import database as db
import generalfunctions as gf
import paypalfunctions as pp
import settings
from parsing import wa_date_to_datetime
from paypal_client import PayPalError

log = logging.getLogger("associate_payments")

MEMBERSHIP_ORDER_TYPES = ("MembershipApplication", "MembershipRenewal")
INVOICE_WINDOW_DAYS = 15
RENEWAL_TOLERANCE_DAYS = 3
PAYPAL_RETRIES = 5


@dataclass
class Context:
    session: object
    wa: object = gf
    paypal: object = pp
    tender_id: int = 506396
    test_mode: bool = False
    test_contact_id: int | None = None
    approve: object = None  # callable(str) -> bool, None means unattended
    now: datetime = field(default_factory=lambda: datetime.now(UTC))
    sleep: object = time.sleep
    days: int = 16


def as_utc(value):
    """Wild Apricot/PayPal timestamps; naive ones are taken as UTC."""
    parsed = wa_date_to_datetime(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def to_decimal(value):
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def find_invoice(wa, contact_id, value, transaction_date):
    """Open membership invoice for ``value`` created within 15 days of the payment, or None."""
    amount = to_decimal(value)
    invoices = getattr(wa.get_invoices_by_contact_id(contact_id, unpaid_only=True), "Invoices", None) or []
    for invoice in invoices:
        if to_decimal(invoice.Value) != amount or invoice.OrderType not in MEMBERSHIP_ORDER_TYPES:
            continue
        if abs((transaction_date.date() - as_utc(invoice.CreatedDate).date()).days) <= INVOICE_WINDOW_DAYS:
            return invoice
    return None


def renewal_due(wa_user):
    """``(renewal datetime or None, field present?)`` from the contact's RenewalDue field."""
    for item in getattr(wa_user, "FieldValues", None) or []:
        if item.SystemCode == "RenewalDue":
            return (as_utc(item.Value) if item.Value else None), True
    return None, False


def same_day_payment_exists(wa, contact_id, value, transaction_date):
    amount = to_decimal(value)
    result = wa.get_payments_by_contact_id(contact_id, transaction_date - timedelta(days=1),
                                           transaction_date + timedelta(days=1))
    for payment in getattr(result, "Payments", None) or []:
        if to_decimal(payment.Value) == amount and as_utc(payment.DocumentDate).date() == transaction_date.date():
            return True
    return False


def retry(ctx, func, *args):
    for attempt in range(1, PAYPAL_RETRIES + 1):
        try:
            return func(*args)
        except PayPalError:
            if attempt == PAYPAL_RETRIES:
                raise
            log.warning("PayPal request failed (attempt %d); retrying", attempt)
            ctx.sleep(10 * attempt)
    return None


def ask(ctx, question):
    return bool(ctx.approve and ctx.approve(question))


def _skip_reason(ctx, transaction_id, transaction, value):
    """Why the transaction needs no work, or None when it does."""
    if ctx.session.get(db.Payment, transaction_id):
        return "already processed"
    if transaction.get("status") == "Created" and not to_decimal(value):
        return "profile creation"
    return None


def _applies_automatically(ctx, contact_id, value, transaction_date, invoice, wa_user):
    """True when the payment matches an open renewal invoice and nothing needs review."""
    renewal, has_renewal_field = renewal_due(wa_user)
    matches = invoice is not None and wa_user.Status == "PendingRenewal" and (renewal or not has_renewal_field)
    if same_day_payment_exists(ctx.wa, contact_id, value, transaction_date):
        log.warning("Contact %s already has a %s payment on %s; needs review", contact_id, value,
                    transaction_date.date())
        return False
    return bool(matches)


def _renewal_invoice(ctx, contact_id, value, transaction_date, wa_user, new_renewal):
    """``(invoice, outcome)``: create the renewal invoice a payment without one needs.

    ``outcome`` is set when the transaction has to wait for a person.
    """
    renewal, _ = renewal_due(wa_user)
    level = getattr(getattr(wa_user, "MembershipLevel", None), "Name", None)
    if not renewal or level == "Non-Member":
        log.warning("Contact %s has no active membership; fix it in Wild Apricot and re-run", contact_id)
        return None, "no active membership"
    if abs((renewal - new_renewal).days) <= RENEWAL_TOLERANCE_DAYS:
        return None, None
    ctx.wa.create_invoice(contact_id, value, order_type="MembershipRenewal",
                          internal_memo="Generated by python script", document_date=transaction_date.date(),
                          notes=f"Membership renewal. Level: {level}. Renew to {new_renewal.date()}")
    return find_invoice(ctx.wa, contact_id, value, transaction_date), None


def _record_payment(ctx, transaction_id, contact_id, value, transaction_date, invoice, new_renewal):
    payment = ctx.wa.create_payment_for_contact_id(contact_id, amount=value, tender_id=ctx.tender_id,
                                                   comment=f"PayPal_Transaction_ID: {transaction_id}",
                                                   pay_date=transaction_date)
    if invoice is not None:
        ctx.wa.assign_payment_to_invoice(payment.Id, invoice.Id, value)
        ctx.wa.set_member_renewal_date(contact_id, new_renewal, "Active")
    ctx.session.add(db.Payment(pp_transaction_id=transaction_id, wa_payment_id=str(payment.Id)))
    ctx.session.commit()
    log.info("Created WA payment %s from PayPal transaction %s%s", payment.Id, transaction_id,
             f" for invoice {invoice.Id}" if invoice is not None else "")


def process_transaction(ctx, link, agreement, transaction):
    """Handle one PayPal transaction; returns a short outcome string."""
    transaction_id = transaction["transaction_id"]
    value = transaction.get("amount", {}).get("value", "0")
    skipped = _skip_reason(ctx, transaction_id, transaction, value)
    if skipped:
        return skipped

    transaction_date = as_utc(transaction["time_stamp"])
    contact_id = ctx.test_contact_id if ctx.test_mode else link.wa_id
    wa_user = ctx.wa.get_contact_by_id(contact_id)
    new_renewal = as_utc(agreement["agreement_details"]["next_billing_date"])
    invoice = find_invoice(ctx.wa, contact_id, value, transaction_date)
    auto = _applies_automatically(ctx, contact_id, value, transaction_date, invoice, wa_user)
    if ctx.test_mode:
        return f"test mode: would {'apply' if auto else 'ask about'} {transaction_id}"
    renewal, _ = renewal_due(wa_user)
    summary = (f"Modify user {wa_user.FirstName} {wa_user.LastName} ({contact_id}): status {wa_user.Status}, "
               f"renewal {renewal}, new renewal {new_renewal}, invoice {invoice.Id if invoice else 'not found'}?")
    if not (auto or ask(ctx, summary)):
        log.info("Manual approval required for PayPal transaction %s: %s", transaction_id, summary)
        return "needs approval"

    if invoice is None:
        invoice, waiting = _renewal_invoice(ctx, contact_id, value, transaction_date, wa_user, new_renewal)
        if waiting:
            return waiting
    if invoice is None and not ask(ctx, f"Create payment {transaction_id} for {contact_id} without an invoice?"):
        log.info("No invoice for PayPal transaction %s; left for review", transaction_id)
        return "no invoice"
    _record_payment(ctx, transaction_id, contact_id, value, transaction_date, invoice, new_renewal)
    return "applied"


def process_link(ctx, link):
    agreement = retry(ctx, ctx.paypal.get_billing_agreement, link.recurring_id)
    if not agreement or agreement.get("state") != "Active":
        # Ended or unknown profiles are remembered so they are skipped from now on.
        link.ended = True
        ctx.session.commit()
        return ["ended"]
    start = (ctx.now - timedelta(days=ctx.days)).date()
    transactions = retry(ctx, ctx.paypal.get_agreement_transactions, link.recurring_id, start, ctx.now.date()) or {}
    return [process_transaction(ctx, link, agreement, t) for t in transactions.get("agreement_transaction_list", [])]


def run(ctx):
    outcomes = {}
    for link in ctx.session.query(db.Link).filter_by(ended=False).all():
        for outcome in process_link(ctx, link):
            outcomes[outcome] = outcomes.get(outcome, 0) + 1
    log.info("Done: %s", outcomes)
    return outcomes


def prompt(question):
    while True:
        answer = input(f"{question} [y/n] ").strip().lower()
        if answer in ("y", "n"):
            return answer == "y"


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--interactive", action=argparse.BooleanOptionalAction, default=None,
                        help="ask before changes that need a decision (default: only on a terminal)")
    parser.add_argument("--days", type=int, default=None, help="days of PayPal history to examine")
    return parser.parse_args(argv)


def build_context(args, session):
    interactive = sys.stdin.isatty() if args.interactive is None else args.interactive
    test_mode = settings.test_mode()
    test_contact = settings.int_setting("PPWA_TEST_CONTACT_ID", 0) or None
    if test_mode and test_contact is None:
        raise settings.SettingsError("PPWA_TEST_MODE needs PPWA_TEST_CONTACT_ID")
    return Context(session=session, tender_id=settings.int_setting("PPWA_TENDER_ID", 506396), test_mode=test_mode,
                   test_contact_id=test_contact, approve=prompt if interactive else None,
                   days=args.days or settings.int_setting("PPWA_LOOKBACK_DAYS", 16))


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = parse_args(argv)
    with db.open_session() as session:
        run(build_context(args, session))
    return 0


if __name__ == "__main__":
    sys.exit(main())
