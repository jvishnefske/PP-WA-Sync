"""Billing-agreement lookups used by the sync scripts."""

from functools import lru_cache

import settings
from paypal_client import PayPalClient


@lru_cache(maxsize=1)
def client():
    client_id, client_secret, mode = settings.paypal_credentials()
    return PayPalClient(client_id, client_secret, mode)


def get_billing_agreement(profile_id):
    """Agreement (``I-xxxxxxxxxxxx``) as a dict, or None if PayPal does not know it."""
    return client().get_billing_agreement(str(profile_id))


def get_agreement_transactions(profile_id, start_date, end_date):
    return client().get_agreement_transactions(str(profile_id), start_date, end_date)
