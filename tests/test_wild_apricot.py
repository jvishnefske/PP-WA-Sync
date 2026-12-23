from datetime import UTC, date, datetime
from urllib.parse import parse_qs, urlsplit

import pytest

import generalfunctions as gf
from tests.conftest import obj

MSG = "Payment received via PayPal Express Checkout. Amount $25.00."


class RecordingApi:
    def __init__(self, answers=None):
        self.calls = []
        self.answers = answers or {}

    def authenticate_with_apikey(self, key):
        self.key = key

    def execute_request(self, url, api_request_object=None, method=None):
        self.calls.append((url, api_request_object, method))
        for prefix, answer in self.answers.items():
            if url.startswith(prefix):
                return answer(url) if callable(answer) else answer
        return obj(Id=1)


def test_connect_discovers_resource_urls():
    account = obj(Resources=[obj(Name="Contacts", Url="https://api/a/1/contacts/"), obj(Name="Other", Url="x")])
    api = RecordingApi({"/v2.2/Accounts": [account]})
    client = gf.WildApricot.connect(api_key="k", api_factory=lambda: api)
    assert api.key == "k"
    assert client.url("contacts", 5) == "https://api/a/1/contacts/5"
    assert client.url("contacts", **{"$top": 2}) == "https://api/a/1/contacts?%24top=2"


def client(answers=None):
    urls = {name: f"https://api/{name}" for name in gf.RESOURCE_NAMES.values()}
    api = RecordingApi(answers)
    wa = gf.WildApricot(api, urls)
    gf.use_client(wa)
    return api


@pytest.mark.parametrize(
    "call",
    [
        lambda: gf.create_invoice(9, "25.00", "MembershipRenewal"),
        lambda: gf.create_payment_for_contact_id(9, "25.00", 7),
    ],
)
def test_money_call_options_are_keyword_only(call):
    api = client()
    with pytest.raises(TypeError):
        call()
    assert api.calls == []


def test_invoice_and_payment_calls():
    api = client()
    gf.assign_payment_to_invoice(3, 4, "25.00")
    gf.create_invoice(9, "25.00", order_type="MembershipRenewal", document_date=date(2024, 1, 2))
    gf.create_payment_for_contact_id(9, "25.00", tender_id=7, comment="c", pay_date=datetime(2024, 1, 2, tzinfo=UTC))
    gf.set_member_renewal_date(9, datetime(2024, 2, 1, 6, tzinfo=UTC), "Active")
    gf.get_invoices_by_contact_id(9, unpaid_only=True)
    gf.get_payments_by_contact_id(9, datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 3, tzinfo=UTC))
    gf.get_contact_by_id(9)
    urls = [call[0] for call in api.calls]
    assert urls[0] == "https://api/payments/3/AllocateInvoice"
    assert api.calls[0][2] == "POST"
    assert api.calls[1][1]["DocumentDate"] == "2024-01-02"
    assert api.calls[1][1]["OrderType"] == "MembershipRenewal"
    assert api.calls[2][1]["Tender"] == {"Id": 7}
    assert api.calls[2][1]["PaymentType"] == "Unknown"
    assert api.calls[3][1]["FieldValues"][0]["Value"] == "2024-02-01T06:00:00"
    assert api.calls[3][2] == "PUT"
    assert parse_qs(urlsplit(urls[4]).query)["unpaidOnly"] == ["true"]
    assert parse_qs(urlsplit(urls[5]).query)["StartDate"] == ["2024-01-01T00:00:00Z"]
    assert urls[6] == "https://api/contacts/9"


def test_contact_filter_is_quoted():
    api = client({"https://api/contacts?": obj(Contacts=[obj(Id=1)])})
    assert gf.get_members_by_email_and_name("x') or ('1", "Ann", "O'Neil")[0].Id == 1
    query = parse_qs(urlsplit(api.calls[0][0]).query)["$filter"][0]
    assert query == "substringof('Email', 'x'') or (''1') And 'LastName' eq 'O''Neil' And 'FirstName' eq 'Ann'"
    assert gf.contact_filter("a@b.org") == "substringof('Email', 'a@b.org')"


def audit_answers(items, details):
    def log(url):
        return obj(Items=items)

    def detail(url):
        return details[int(url.rsplit("/", 1)[1])]

    return {"https://api/audit_log?": log, "https://api/audit_log/": detail}


def test_profile_links_and_payment_rows():
    items = [obj(Id=1, Message=MSG), obj(Id=2, Message="Contact updated"),
             obj(Id=3, Message="PayPal Express Checkout subscription (recurring payment) created"),
             obj(Id=4, Message=MSG)]
    details = {
        1: obj(Properties=obj(PROFILEID="I-ONE", AMT="25.00", LASTPAYMENTDATE="10:00:00 Jan 05, 2021 PST"),
               Contact=obj(Id=11), Email="a@b.org", FirstName="A", LastName="B"),
        3: obj(Properties=obj(recurring_payment_id="I-THREE"), Contact=obj(Id=33), Email="c@d.org",
               FirstName="C", LastName="D"),
        4: obj(Properties=None, Contact=obj(Id=44), Email="e@f.org", FirstName="E", LastName="F"),
    }
    client(audit_answers(items, details))
    page = gf.get_profile_links(number=4, skip=0)
    assert page == {"created": {"I-ONE": 11, "I-THREE": 33}, "ended": {}, "items": 4}
    rows = gf.get_contact_and_subscription_ids(number=4)
    assert rows == [{"email": "a@b.org", "firstname": "A", "lastname": "B", "wildapricot_contact_id": 11,
                     "paypal_subscription_id": "I-ONE", "amount": "25.00", "auditlogid": 1,
                     "paymentdate": "2021-01-05T10:00:00-08:00"}]


def test_lazy_connection(monkeypatch):
    gf.use_client(None)
    sentinel = object()
    monkeypatch.setattr(gf.WildApricot, "connect", classmethod(lambda cls: sentinel))
    assert gf.wa() is sentinel
    gf.use_client(None)
