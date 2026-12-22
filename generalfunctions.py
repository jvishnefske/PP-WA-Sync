"""Wild Apricot helpers used by the sync scripts (contacts, invoices, payments, audit log)."""

import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import settings
import WaApi
from parsing import (
    PAYMENT_MESSAGE,
    PROFILE_CREATED_MESSAGE,
    datetime_to_wa_date,
    odata_string,
    parse_audit_amount,
    parse_paypal_date,
)

log = logging.getLogger(__name__)

# OData query option that makes Wild Apricot answer synchronously.
ASYNC = "$async"

RESOURCE_NAMES = {
    "Contacts": "contacts",
    "Events": "events",
    "Event registrations": "event_registrations",
    "Payment allocations": "payment_allocations",
    "Payments": "payments",
    "Invoices": "invoices",
    "Tenders": "tenders",
    "Audit log items": "audit_log",
    "Contact fields": "contact_fields",
    "Membership levels": "membership_levels",
}


class WildApricot:
    """Authenticated client plus the account's resource URLs."""

    def __init__(self, api, urls):
        self.api = api
        self.urls = urls

    @classmethod
    def connect(cls, api_key=None, api_factory=WaApi.WaApiClient):
        api = api_factory()
        api.authenticate_with_apikey(api_key or settings.wa_api_key())
        account = api.execute_request("/v2.2/Accounts")[0]
        urls = {RESOURCE_NAMES[res.Name]: res.Url.rstrip("/")
                for res in account.Resources if res.Name in RESOURCE_NAMES}
        return cls(api, urls)

    def url(self, resource, *parts, **params):
        url = "/".join([self.urls[resource], *(str(part) for part in parts)])
        return f"{url}?{urlencode(params)}" if params else url

    def get(self, resource, *parts, **params):
        return self.api.execute_request(self.url(resource, *parts, **params))

    def send(self, method, resource, *parts, body):
        return self.api.execute_request(self.url(resource, *parts), api_request_object=body, method=method)


_state = {"client": None}


def wa():
    """Module-level client, connected on first use (one connection per process)."""
    if _state["client"] is None:
        _state["client"] = WildApricot.connect()
    return _state["client"]


def use_client(client):
    """Install a client (tests, or callers that connect themselves)."""
    _state["client"] = client


# Invoices and payments

def assign_payment_to_invoice(payment_id, invoice_id, amount):
    body = {"InvoiceId": invoice_id, "Amount": amount}
    return wa().send("POST", "payments", payment_id, "AllocateInvoice", body=body)


def create_invoice(contact_id, value, *, order_type="Undefined", internal_memo="", public_memo="", notes="",
                   document_date=None, created_by_id=None):
    """Create an invoice (needs a full-access API key)."""
    today = datetime.now(UTC).date()
    document_date = document_date or today
    body = {
        "Contact": {"Id": contact_id},
        "DocumentDate": document_date.isoformat(),
        "UpdatedDate": today.isoformat(),
        "CreatedBy": created_by_id,
        "UpdatedBy": created_by_id,
        "Value": value,
        "OrderType": order_type,
        "OrderDetails": [{"Value": value, "OrderDetailType": order_type, "Notes": notes}],
        "Memo": internal_memo,
        "PublicMemo": public_memo,
    }
    return wa().send("POST", "invoices", body=body)


def get_payments_by_contact_id(contact_id, start_date=None, end_date=None):
    params = {"ContactId": contact_id}
    if start_date:
        params["StartDate"] = start_date.strftime("%Y-%m-%dT%H:%M:%SZ")
    if end_date:
        params["EndDate"] = end_date.strftime("%Y-%m-%dT%H:%M:%SZ")
    return wa().get("payments", **params)


def get_invoices_by_contact_id(contact_id, unpaid_only=False):
    params = {"$top": "10", ASYNC: "false", "contactId": str(contact_id)}
    if unpaid_only:
        params["unpaidOnly"] = "true"
    return wa().get("invoices", **params)


def create_payment_for_contact_id(contact_id, amount, *, tender_id=None, pay_type="Unknown", comment="",
                                  pay_date=None):
    body = {
        "Contact": {"Id": contact_id},
        "Value": amount,
        "PaymentType": pay_type,
        "Tender": {"Id": tender_id},
        "DocumentDate": (pay_date or datetime.now(UTC)).isoformat(),
        "Comment": comment,
    }
    return wa().send("POST", "payments", body=body)


# Contacts

def get_contact_by_id(contact_id):
    return wa().get("contacts", contact_id)


def set_member_renewal_date(contact_id, renewal_date, status=None):
    body = {"Id": contact_id, "FieldValues": [{"SystemCode": "RenewalDue", "Value": datetime_to_wa_date(renewal_date)}]}
    if status:
        body["Status"] = status
    return wa().send("PUT", "contacts", contact_id, body=body)


def contact_filter(email, first_name=None, last_name=None):
    """``$filter`` text for contacts whose e-mail contains ``email`` (and, optionally, by name)."""
    clauses = [f"substringof('Email', {odata_string(email)})"]
    if last_name is not None:
        clauses.append(f"'LastName' eq {odata_string(last_name)}")
    if first_name is not None:
        clauses.append(f"'FirstName' eq {odata_string(first_name)}")
    return " And ".join(clauses)


def get_members_by_email_and_name(email, first_name, last_name):
    return wa().get("contacts", **{"$filter": contact_filter(email, first_name, last_name), "$top": "20",
                                   ASYNC: "false"}).Contacts


# Audit log

def get_audit_log(number=10, skip=0, start_date=None, end_date=None):
    end_date = end_date or datetime.now(UTC).date()
    start_date = start_date or end_date - timedelta(days=3000)
    return wa().get("audit_log", StartDate=start_date.isoformat(), EndDate=end_date.isoformat(), **{
        ASYNC: "false", "$top": number, "$skip": skip})


def get_audit_log_by_id(item_id):
    return wa().get("audit_log", item_id)


def profile_id_from_properties(properties):
    values = vars(properties) if properties is not None else {}
    return values.get("PROFILEID") or values.get("recurring_payment_id")


def payment_details(item):
    """Payment row (profile, contact, amount, date) from a PayPal payment audit entry, or None."""
    amount = parse_audit_amount(item.Message)
    if amount is None:
        return None
    entry = get_audit_log_by_id(item.Id)
    props = vars(entry.Properties) if getattr(entry, "Properties", None) is not None else {}
    profile_id = props.get("PROFILEID") or props.get("recurring_payment_id")
    if not profile_id:
        return None
    paid = parse_paypal_date(props.get("payment_date") or props.get("LASTPAYMENTDATE") or "")
    return {"email": entry.Email, "firstname": entry.FirstName, "lastname": entry.LastName,
            "wildapricot_contact_id": entry.Contact.Id, "paypal_subscription_id": profile_id,
            "amount": props.get("amount") or props.get("AMT") or str(amount), "auditlogid": item.Id,
            "paymentdate": paid.isoformat() if paid else None}


def get_contact_and_subscription_ids(number=10, skip=0):
    """Recurring PayPal payments found in one page of the audit log."""
    rows = []
    for item in get_audit_log(number=number, skip=skip).Items:
        row = payment_details(item)
        if row:
            rows.append(row)
    return rows


def get_profile_links(number=10, skip=0):
    """``{"created": {profile_id: contact_id}, "ended": {}, "items": n}`` for one page of the audit log."""
    created = {}
    items = get_audit_log(number=number, skip=skip).Items
    for item in items:
        message = item.Message or ""
        if PROFILE_CREATED_MESSAGE in message or PAYMENT_MESSAGE in message:
            entry = get_audit_log_by_id(item.Id)
            profile_id = profile_id_from_properties(getattr(entry, "Properties", None))
            if profile_id:
                created[profile_id] = entry.Contact.Id
    return {"created": created, "ended": {}, "items": len(items)}
