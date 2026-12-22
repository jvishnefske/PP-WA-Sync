"""Compare payments listed in a CSV file (firstname, lastname, email, paymentdate, amount) with
the payments recorded in Wild Apricot, and offer to create the missing ones.

``paymentdate`` is ISO 8601 with a time zone, e.g. ``2021-01-01T00:00:01+06:00``.
The CSV file is read from PPWA_DATA_DIR (default: the current directory).
"""

import argparse
import csv
import logging
import sys
from datetime import timedelta
from decimal import Decimal, InvalidOperation

import generalfunctions
import settings
from parsing import wa_date_to_datetime

log = logging.getLogger("compare_payments")
MARGIN = timedelta(hours=13)


def read_rows(handle):
    return list(csv.DictReader(handle, delimiter=",", skipinitialspace=True))


def amount_of(value):
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def has_matching_payment(payments, amount, paid_at, margin=MARGIN):
    """A payment of the same amount within ``margin`` of ``paid_at``."""
    wanted = amount_of(amount)
    for payment in payments:
        if amount_of(payment.Value) == wanted and abs(wa_date_to_datetime(payment.DocumentDate) - paid_at) < margin:
            return True
    return False


def compare(rows, wa=generalfunctions, confirm=None):
    """Return the rows with no matching Wild Apricot payment; create them when ``confirm`` agrees."""
    unmatched = []
    for row in rows:
        contacts = wa.get_members_by_email_and_name(row["email"], row["firstname"], row["lastname"])
        if len(contacts) != 1:
            log.info("%d contacts match %s %s; skipping", len(contacts), row["firstname"], row["lastname"])
            continue
        contact = contacts[0]
        paid_at = wa_date_to_datetime(row["paymentdate"])
        if has_matching_payment(wa.get_payments_by_contact_id(contact.Id).Payments or [], row["amount"], paid_at):
            continue
        unmatched.append(row)
        question = (f"No matching payment for {contact.DisplayName}: {row['amount']} at {paid_at.isoformat()}."
                    " Create it?")
        if confirm and confirm(question):
            wa.create_payment_for_contact_id(contact.Id, row["amount"], pay_date=paid_at)
    return unmatched


def main(argv=None):
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv_file", nargs="?", default="reoccuring_payments.csv",
                        help="file name inside PPWA_DATA_DIR")
    args = parser.parse_args(argv)
    try:
        csv_path = settings.data_file(args.csv_file)
    except settings.SettingsError as err:
        parser.error(str(err))
    with open(csv_path, encoding="utf8", newline="") as handle:
        rows = read_rows(handle)
    unmatched = compare(rows, confirm=lambda q: input(f"{q} Press Y then Enter to create: ").strip() == "Y")
    if unmatched:
        log.info("%d payments had no match", len(unmatched))
    else:
        log.info("All payments in file matched")
    return 0


if __name__ == "__main__":
    sys.exit(main())
