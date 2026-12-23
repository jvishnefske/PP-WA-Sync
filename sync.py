#!/usr/bin/env python3
"""Unattended sync run (what the systemd timer starts): refresh profile links from the Wild
Apricot audit log, then apply recent PayPal payments."""

import logging
import sys

import associate_payments
import database as db
import get_links


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = associate_payments.parse_args(["--no-interactive", *(argv or [])])
    with db.open_session() as session:
        get_links.run(session)
        outcomes = associate_payments.run(associate_payments.build_context(args, session))
    # A non-zero exit makes the systemd unit show that transactions are waiting for a person.
    return 0 if not outcomes.get("needs approval") and not outcomes.get("no active membership") else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
