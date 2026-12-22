"""Write recurring PayPal payments found in the Wild Apricot audit log to reoccuring_payments.csv.

The output file is created in PPWA_DATA_DIR (default: the current directory).
"""

import argparse
import csv
import logging
import sys

import generalfunctions
import settings

FIELDS = ["email", "firstname", "lastname", "wildapricot_contact_id", "paypal_subscription_id", "amount",
          "auditlogid", "paymentdate"]


def write_rows(handle, rows):
    writer = csv.DictWriter(handle, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)


def main(argv=None):
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--number", type=int, default=100)
    parser.add_argument("--skip", type=int, default=0)
    parser.add_argument("--output", default="reoccuring_payments.csv", help="file name inside PPWA_DATA_DIR")
    args = parser.parse_args(argv)
    try:
        output = settings.data_file(args.output)
    except settings.SettingsError as err:
        parser.error(str(err))
    rows = generalfunctions.get_contact_and_subscription_ids(number=args.number, skip=args.skip)
    with open(output, "w", encoding="utf8", newline="") as handle:
        write_rows(handle, rows)
    logging.info("Wrote %d payments to %s", len(rows), output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
