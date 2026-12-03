from collections.abc import Callable, Mapping
from decimal import Decimal

import pytest

from paynow_zw import (
    HashMismatchError,
    InvalidRequestError,
    Method,
    Payment,
    PaynowApiError,
    Status,
    UnexpectedResponseError,
)
from paynow_zw._core import (
    INITIATE_URL,
    REMOTE_URL,
    Config,
    build_express_request,
    build_web_request,
    check_poll_url,
    normalise_phone,
    parse_express_reply,
    parse_status,
    parse_web_reply,
)
from paynow_zw._hashing import make_hash, verify_hash
from paynow_zw._wire import decode, encode

KEY = "3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977"
CONFIG = Config(
    "1201",
    KEY,
    result_url="https://shop.example/paynow/result",
    return_url="https://shop.example/return",
)
POLL_URL = "https://www.paynow.co.zw/Interface/CheckPayment/?guid=3cb27f4b"
STATUS_FIELDS = [
    ("reference", "INV-1001"),
    ("amount", "160.00"),
    ("paynowreference", "1169"),
    ("pollurl", POLL_URL),
    ("status", "Paid"),
]


def sign(fields: list[tuple[str, str]], hash_key: str = "hash") -> list[tuple[str, str]]:
    return [*fields, (hash_key, make_hash(fields, KEY))]


def body(fields: list[tuple[str, str]]) -> str:
    return encode(sign(fields))


def payment(auth_email: str | None = "tendai@example.com") -> Payment:
    return (
        Payment("INV-1001", auth_email=auth_email)
        .add("Room 4B deposit", Decimal("150.00"))
        .add("Cleaning fee", "10.00")
    )


# Web checkout requests


def test_web_request_fields_in_order() -> None:
    request = build_web_request(payment(), CONFIG)
    assert request.url == INITIATE_URL
    assert request.fields[:-1] == (
        ("id", "1201"),
        ("reference", "INV-1001"),
        ("amount", "160.00"),
        ("additionalinfo", "Room 4B deposit, Cleaning fee"),
        ("returnurl", "https://shop.example/return"),
        ("resulturl", "https://shop.example/paynow/result"),
        ("authemail", "tendai@example.com"),
        ("status", "Message"),
    )
    assert request.fields[-1][0] == "hash"
    assert verify_hash(request.fields, KEY)


def test_web_request_body_decodes_to_its_fields() -> None:
    request = build_web_request(payment(), CONFIG)
    assert tuple(decode(request.body)) == request.fields


def test_web_request_leaves_out_a_missing_auth_email() -> None:
    request = build_web_request(payment(auth_email=None), CONFIG)
    assert "authemail" not in dict(request.fields)


def test_amount_is_sent_with_two_decimals() -> None:
    request = build_web_request(Payment("INV-1").add("Item", 5), CONFIG)
    assert dict(request.fields)["amount"] == "5.00"


def test_payment_urls_override_the_clients() -> None:
    custom = Payment(
        "INV-1", return_url="https://a.example/r", result_url="https://a.example/p"
    ).add("Item", "1.00")
    fields = dict(build_web_request(custom, CONFIG).fields)
    assert (fields["returnurl"], fields["resulturl"]) == (
        "https://a.example/r",
        "https://a.example/p",
    )


def test_a_payment_without_items_is_refused() -> None:
    with pytest.raises(InvalidRequestError, match="at least one item"):
        build_web_request(Payment("INV-1"), CONFIG)


def test_a_payment_without_urls_is_refused() -> None:
    with pytest.raises(InvalidRequestError, match="result_url and return_url"):
        build_web_request(payment(), Config("1201", KEY))


# Express checkout requests


def test_express_request_fields_in_order() -> None:
    request = build_express_request(
        payment(), "+263 77 111 1111", Method.ECOCASH, CONFIG, merchant_trace="t" * 32
    )
    assert request.url == REMOTE_URL
    assert [key for key, _ in request.fields] == [
        "id",
        "reference",
        "amount",
        "additionalinfo",
        "returnurl",
        "resulturl",
        "authemail",
        "method",
        "phone",
        "merchanttrace",
        "status",
        "hash",
    ]
    fields = dict(request.fields)
    assert (fields["method"], fields["phone"], fields["merchanttrace"]) == (
        "ecocash",
        "0771111111",
        "t" * 32,
    )
    assert verify_hash(request.fields, KEY)


def test_express_accepts_a_method_string() -> None:
    request = build_express_request(payment(), "0771111111", "onemoney", CONFIG, merchant_trace="t")  # type: ignore[arg-type]
    assert dict(request.fields)["method"] == "onemoney"


def test_express_needs_an_auth_email() -> None:
    with pytest.raises(InvalidRequestError, match="auth_email"):
        build_express_request(
            payment(auth_email=None), "0771111111", Method.ECOCASH, CONFIG, merchant_trace="t"
        )


@pytest.mark.parametrize(
    "method", [Method.INNBUCKS, Method.OMARI, Method.VISA_MASTERCARD, Method.ZIMSWITCH, "bitcoin"]
)
def test_express_refuses_methods_this_version_cannot_complete(method: Method) -> None:
    with pytest.raises(InvalidRequestError):
        build_express_request(payment(), "0771111111", method, CONFIG, merchant_trace="t")


@pytest.mark.parametrize("trace", ["", "t" * 33])
def test_express_refuses_a_bad_merchant_trace(trace: str) -> None:
    with pytest.raises(InvalidRequestError, match="merchant_trace"):
        build_express_request(payment(), "0771111111", Method.ECOCASH, CONFIG, merchant_trace=trace)


@pytest.mark.parametrize(
    "phone",
    [
        "0771111111",
        "263771111111",
        "+263771111111",
        "+263 77 111 1111",
        "077-111-1111",
        "(077) 111 1111",
    ],
)
def test_phone_numbers_are_sent_in_local_form(phone: str) -> None:
    assert normalise_phone(phone) == "0771111111"


@pytest.mark.parametrize(
    "phone", ["", "077111111", "07711111111", "0671111111", "+27771111111", "phone", "0771111111x"]
)
def test_unreadable_phone_numbers_are_refused(phone: str) -> None:
    with pytest.raises(InvalidRequestError, match="Zimbabwean mobile number"):
        normalise_phone(phone)


# Poll URLs


@pytest.mark.parametrize(
    "url",
    [
        POLL_URL,
        "https://WWW.PAYNOW.CO.ZW/Interface/CheckPayment/?guid=1",
        "https://www.paynow.co.zw:443/x",
    ],
)
def test_paynow_poll_urls_are_accepted(url: str) -> None:
    assert check_poll_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://www.paynow.co.zw/Interface/CheckPayment/?guid=1",
        "https://paynow.co.zw/Interface/CheckPayment/?guid=1",
        "https://www.paynow.co.zw.evil.example/x",
        "https://evil.example/?https://www.paynow.co.zw/",
        "https://www.paynow.co.zw@evil.example/x",
        "https://user:pass@www.paynow.co.zw/x",
        "https://www.paynow.co.zw:8443/x",
        "https://www.paynow.co.zw:abc/x",
        "https://[::1/x",
        "www.paynow.co.zw/x",
        "",
    ],
)
def test_other_poll_urls_are_refused(url: str) -> None:
    with pytest.raises(InvalidRequestError, match="poll URLs"):
        check_poll_url(url)


def test_poll_hosts_can_be_changed_for_tests() -> None:
    assert check_poll_url("https://paynow.test/poll", ["paynow.test"]) == "https://paynow.test/poll"


# Web and express replies


def test_web_reply_with_mixed_case_keys() -> None:
    reply = [
        ("Status", "Ok"),
        ("BrowserUrl", "https://www.paynow.co.zw/Payment/ConfirmPayment/1169"),
        ("PollUrl", POLL_URL),
    ]
    init = parse_web_reply(encode(sign(reply, "Hash")).encode(), KEY)
    assert init.redirect_url == "https://www.paynow.co.zw/Payment/ConfirmPayment/1169"
    assert init.poll_url == POLL_URL
    assert init.instructions is None
    assert init.raw == tuple(sign(reply, "Hash"))


def test_error_reply_raises_with_paynows_message() -> None:
    with pytest.raises(PaynowApiError, match="Invalid amount field") as caught:
        parse_web_reply("status=Error&error=Invalid+amount+field", KEY)
    assert caught.value.message == "Invalid amount field"


def test_error_reply_without_a_message_still_raises() -> None:
    with pytest.raises(PaynowApiError, match="without a message"):
        parse_web_reply("status=Error", KEY)


def test_tampered_reply_raises_hash_mismatch() -> None:
    reply = sign(
        [("status", "Ok"), ("browserurl", "https://www.paynow.co.zw/x"), ("pollurl", POLL_URL)]
    )
    reply[1] = ("browserurl", "https://evil.example/x")
    with pytest.raises(HashMismatchError):
        parse_web_reply(encode(reply), KEY)


@pytest.mark.parametrize(
    "reply",
    [
        "<html><body>502 Bad Gateway</body></html>",
        "",
        body([("status", "Ok"), ("pollurl", POLL_URL)]),
        body([("status", "Ok"), ("browserurl", "https://www.paynow.co.zw/x")]),
        body([("status", "Sent"), ("browserurl", "x"), ("pollurl", POLL_URL)]),
        body([("status", "Ok"), ("Status", "Ok"), ("browserurl", "x"), ("pollurl", POLL_URL)]),
    ],
    ids=["html", "empty", "no-browserurl", "no-pollurl", "not-ok", "repeated-status"],
)
def test_malformed_web_replies_raise_unexpected_response(reply: str) -> None:
    with pytest.raises(UnexpectedResponseError):
        parse_web_reply(reply, KEY)


def test_unsigned_ok_reply_raises_hash_mismatch() -> None:
    with pytest.raises(HashMismatchError):
        parse_web_reply(f"status=Ok&browserurl=x&pollurl={POLL_URL}", KEY)


def test_express_reply_keeps_instructions_and_trace() -> None:
    reply = [("status", "Ok"), ("instructions", "Dial *151*2*4# to approve"), ("pollurl", POLL_URL)]
    init = parse_express_reply(body(reply), KEY, merchant_trace="abc")
    assert init.instructions == "Dial *151*2*4# to approve"
    assert init.merchant_trace == "abc"
    assert init.poll_url == POLL_URL
    assert init.redirect_url is None


def test_express_reply_without_instructions() -> None:
    init = parse_express_reply(
        body([("status", "Ok"), ("pollurl", POLL_URL)]), KEY, merchant_trace="abc"
    )
    assert init.instructions is None


# Status updates and poll replies


@pytest.mark.parametrize(
    "convert",
    [encode, lambda fields: encode(fields).encode(), dict],
    ids=["str", "bytes", "mapping"],
)
def test_status_update_parses(
    convert: Callable[[list[tuple[str, str]]], bytes | str | Mapping[str, str]],
) -> None:
    signed = sign(STATUS_FIELDS)
    update = parse_status(convert(signed), KEY)
    assert update.reference == "INV-1001"
    assert update.amount == Decimal("160.00")
    assert update.paynow_reference == "1169"
    assert update.poll_url == POLL_URL
    assert update.status is Status.PAID
    assert update.paid
    assert update.raw == tuple(signed)


def test_status_comparison_ignores_case() -> None:
    fields = [*STATUS_FIELDS[:4], ("status", "awaiting delivery")]
    update = parse_status(body(fields), KEY)
    assert update.status is Status.AWAITING_DELIVERY
    assert update.paid


def test_status_update_with_one_changed_character_raises() -> None:
    message = body(STATUS_FIELDS).replace("amount=160.00", "amount=160.01")
    with pytest.raises(HashMismatchError):
        parse_status(message, KEY)


def test_status_update_without_a_hash_raises() -> None:
    with pytest.raises(HashMismatchError):
        parse_status(encode(STATUS_FIELDS), KEY)


def test_status_update_signed_with_another_key_raises() -> None:
    forged = encode([*STATUS_FIELDS, ("hash", make_hash(STATUS_FIELDS, "another-key"))])
    with pytest.raises(HashMismatchError):
        parse_status(forged, KEY)


def test_error_poll_reply_raises_api_error() -> None:
    with pytest.raises(PaynowApiError, match="Transaction not found"):
        parse_status("status=Error&error=Transaction+not+found", KEY)


@pytest.mark.parametrize(
    "fields",
    [
        [*STATUS_FIELDS[:4], ("status", "Unknown")],
        [STATUS_FIELDS[0], ("amount", "1,000.00"), *STATUS_FIELDS[2:]],
        [STATUS_FIELDS[0], ("amount", "-1.00"), *STATUS_FIELDS[2:]],
        STATUS_FIELDS[1:],
    ],
    ids=["unknown-status", "amount-with-comma", "negative-amount", "no-reference"],
)
def test_malformed_status_updates_raise_unexpected_response(fields: list[tuple[str, str]]) -> None:
    with pytest.raises(UnexpectedResponseError):
        parse_status(body(fields), KEY)
