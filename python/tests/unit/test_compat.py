"""paynow_zw.compat keeps the official paynow package's API, with its bugs fixed."""

from collections.abc import Callable
from decimal import Decimal

import httpx
import pytest

from paynow_zw import HashMismatchError, InvalidRequestError, TransportError, compat
from paynow_zw._hashing import make_hash
from paynow_zw._wire import decode, encode
from paynow_zw.compat import HashMismatchException, Paynow

KEY = "3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977"
POLL_URL = "https://www.paynow.co.zw/Interface/CheckPayment/?guid=3cb27f4b"
STATUS_FIELDS = [
    ("reference", "Order 1"),
    ("paynowreference", "1169"),
    ("amount", "3.30"),
    ("status", "Paid"),
    ("pollurl", POLL_URL),
]

Handler = Callable[[httpx.Request], httpx.Response]


def signed_body(fields: list[tuple[str, str]]) -> str:
    return encode([*fields, ("hash", make_hash(fields, KEY))])


def reply(fields: list[tuple[str, str]]) -> Handler:
    return lambda request: httpx.Response(200, text=signed_body(fields))


def client(handler: Handler) -> tuple[Paynow, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    http = httpx.Client(transport=httpx.MockTransport(record))
    paynow = Paynow(
        "1201", KEY, "https://shop.example/return", "https://shop.example/result", http_client=http
    )
    return paynow, requests


WEB_OK = [("status", "Ok"), ("browserurl", "https://www.paynow.co.zw/pay/1"), ("pollurl", POLL_URL)]


def test_the_official_names_are_all_there() -> None:
    assert set(compat.__all__) == {
        "HashMismatchException",
        "InitResponse",
        "Payment",
        "Paynow",
        "StatusResponse",
    }
    assert issubclass(HashMismatchException, HashMismatchError)


def test_constructor_keeps_the_official_argument_order() -> None:
    paynow, requests = client(reply(WEB_OK))
    paynow.send(paynow.create_payment("Order 1").add("Bananas", "2.50"))
    fields = dict(decode(requests[0].content))
    assert fields["returnurl"] == "https://shop.example/return"
    assert fields["resulturl"] == "https://shop.example/result"


def test_set_result_and_return_urls() -> None:
    paynow, requests = client(reply(WEB_OK))
    paynow.set_return_url("https://other.example/return")
    paynow.set_result_url("https://other.example/result")
    paynow.send(paynow.create_payment("Order 1").add("Bananas", "2.50"))
    fields = dict(decode(requests[0].content))
    assert (fields["returnurl"], fields["resulturl"]) == (
        "https://other.example/return",
        "https://other.example/result",
    )


def test_float_amounts_still_work_but_warn_and_are_exact() -> None:
    paynow, requests = client(reply(WEB_OK))
    payment = paynow.create_payment("Order 1")
    with pytest.warns(DeprecationWarning, match="float amounts are deprecated"):
        payment.add("Item", 1.10).add("Item", 1.10).add("Item", 1.10)
    assert payment.total() == 3.3
    assert payment.items == [("Item", Decimal("1.1"))] * 3
    assert payment.info() == "Item, Item, Item"
    paynow.send(payment)
    assert dict(decode(requests[0].content))["amount"] == "3.30"


def test_decimal_and_str_amounts_do_not_warn(recwarn: pytest.WarningsRecorder) -> None:
    Paynow("1201", KEY, "https://a.example/r", "https://a.example/p").create_payment("Order 1").add(
        "A", Decimal("1.00")
    ).add("B", "2.00")
    assert not [w for w in recwarn if issubclass(w.category, DeprecationWarning)]


def test_send_returns_success_and_the_redirect() -> None:
    paynow, _ = client(reply(WEB_OK))
    response = paynow.send(paynow.create_payment("Order 1").add("Bananas", "2.50"))
    assert response.success
    assert response.status == "Ok"
    assert response.has_redirect
    assert response.redirect_url == "https://www.paynow.co.zw/pay/1"
    assert response.poll_url == POLL_URL
    assert response.hash is True
    assert response.error is None
    assert response.data["browserurl"] == "https://www.paynow.co.zw/pay/1"
    assert len(response.data["hash"]) == 128


def test_a_refused_payment_returns_success_false_with_paynows_message() -> None:
    paynow, _ = client(lambda request: httpx.Response(200, text="status=Error&error=Invalid+id."))
    response = paynow.send(paynow.create_payment("Order 1").add("Bananas", "2.50"))
    assert not response.success
    assert response.status == "Error"
    assert response.error == "Invalid id."
    assert response.poll_url is None
    assert not response.has_redirect
    assert response.data == {"status": "Error", "error": "Invalid id."}


def test_a_forged_reply_raises_hash_mismatch_exception() -> None:
    forged = encode([*WEB_OK, ("hash", "0" * 128)])
    paynow, _ = client(lambda request: httpx.Response(200, text=forged))
    with pytest.raises(HashMismatchException):
        paynow.send(paynow.create_payment("Order 1").add("Bananas", "2.50"))


def test_send_mobile_with_a_method_string_fills_instructions() -> None:
    paynow, requests = client(
        reply([("status", "Ok"), ("instructions", "Dial *151#"), ("pollurl", POLL_URL)])
    )
    payment = paynow.create_payment("Order 1", "customer@example.com").add("Bananas", "2.50")
    response = paynow.send_mobile(payment, "0771111111", "ecocash")
    assert response.success
    assert response.instructions == "Dial *151#"
    assert response.instruction == "Dial *151#"
    assert response.merchant_trace is not None
    assert not response.has_redirect
    assert dict(decode(requests[0].content))["method"] == "ecocash"


def test_send_mobile_errors_are_value_errors() -> None:
    paynow, requests = client(reply([]))
    no_email = paynow.create_payment("Order 1").add("Bananas", "2.50")
    with pytest.raises(ValueError, match="auth_email"):
        paynow.send_mobile(no_email, "0771111111", "ecocash")
    with_email = paynow.create_payment("Order 1", "customer@example.com").add("Bananas", "2.50")
    with pytest.raises(InvalidRequestError, match="unknown payment method 'bitcoin'"):
        paynow.send_mobile(with_email, "0771111111", "bitcoin")
    assert requests == []


def test_an_empty_payment_is_a_value_error() -> None:
    paynow, _ = client(reply(WEB_OK))
    with pytest.raises(ValueError, match="at least one item"):
        paynow.send(paynow.create_payment("Order 1"))


def test_timeouts_still_raise_transport_error() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    paynow, _ = client(timeout)
    payment = paynow.create_payment("Order 1", "customer@example.com").add("Bananas", "2.50")
    with pytest.raises(TransportError) as caught:
        paynow.send_mobile(payment, "0771111111", "ecocash")
    assert caught.value.merchant_trace is not None


def test_check_transaction_status_is_verified() -> None:
    paynow, requests = client(reply(STATUS_FIELDS))
    status = paynow.check_transaction_status(POLL_URL)
    assert status.paid
    assert status.status == "paid"
    assert status.amount == 3.3
    assert status.reference == "Order 1"
    assert status.paynow_reference == "1169"
    assert status.poll_url == POLL_URL
    assert len(status.hash) == 128
    assert status.error is None
    assert requests[0].content == b""


def test_check_transaction_status_refuses_other_hosts() -> None:
    paynow, requests = client(reply(STATUS_FIELDS))
    with pytest.raises(ValueError, match="poll URLs"):
        paynow.check_transaction_status("https://evil.example/poll")
    assert requests == []


def test_check_transaction_status_returns_paynows_error() -> None:
    paynow, _ = client(lambda request: httpx.Response(200, text="status=Error&error=Not+found"))
    status = paynow.check_transaction_status(POLL_URL)
    assert status.status == "error"
    assert not status.paid
    assert status.error == "Not found"


def test_check_transaction_status_raises_on_a_forged_reply() -> None:
    paynow, _ = client(lambda request: httpx.Response(200, text=encode(STATUS_FIELDS)))
    with pytest.raises(HashMismatchException):
        paynow.check_transaction_status(POLL_URL)


def test_process_status_update_works_for_bodies_and_mappings() -> None:
    paynow, requests = client(reply([]))
    body = signed_body(STATUS_FIELDS)
    for data in (body, body.encode(), dict(decode(body))):
        update = paynow.process_status_update(data)
        assert update.paid
        assert update.reference == "Order 1"
    assert requests == []


def test_process_status_update_rejects_a_forged_post() -> None:
    paynow, _ = client(reply([]))
    tampered = signed_body(STATUS_FIELDS).replace("amount=3.30", "amount=0.01")
    with pytest.raises(HashMismatchException):
        paynow.process_status_update(tampered)
    with pytest.raises(HashMismatchException):
        paynow.process_status_update({"reference": "Order 1", "status": "Paid"})


def test_awaiting_delivery_counts_as_paid() -> None:
    paynow, _ = client(reply([]))
    fields = [*STATUS_FIELDS[:3], ("status", "Awaiting Delivery"), STATUS_FIELDS[4]]
    update = paynow.process_status_update(signed_body(fields))
    assert update.paid
    assert update.status == "awaiting delivery"


def test_a_posted_error_is_not_paid() -> None:
    paynow, _ = client(reply([]))
    update = paynow.process_status_update("status=Error&error=Oops")
    assert update.status == "error"
    assert not update.paid


def test_urls_are_required_as_in_the_official_package() -> None:
    with pytest.raises(TypeError):
        Paynow("1201", KEY)  # type: ignore[call-arg]


def test_the_key_never_appears_in_repr() -> None:
    paynow = Paynow("1201", KEY, "https://a.example/r", "https://a.example/p")
    assert repr(paynow) == "Paynow(integration_id='1201')"
    assert KEY not in repr(paynow)


def test_send_mobile_for_innbucks_exposes_the_code() -> None:
    paynow, _ = client(
        reply([("status", "Ok"), ("authorizationcode", "123456789"), ("pollurl", POLL_URL)])
    )
    payment = paynow.create_payment("Order 1", "customer@example.com").add("Bananas", "2.50")
    response = paynow.send_mobile(payment, "0771234567", "innbucks")
    assert response.success
    assert response.innbucks is not None
    assert response.innbucks.authorization_code == "123456789"


def test_omari_can_be_finished_through_compat() -> None:
    otp_url = "https://www.paynow.co.zw/interface/remoteotp?guid=1"

    def paynow_side(request: httpx.Request) -> httpx.Response:
        if "remotetransaction" in str(request.url):
            fields = [
                ("status", "Ok"),
                ("otpreference", "PN-1"),
                ("remoteotpurl", otp_url),
                ("pollurl", POLL_URL),
            ]
            return httpx.Response(200, text=signed_body(fields))
        if dict(decode(request.content))["otp"] == "123456":
            return httpx.Response(200, text=signed_body(STATUS_FIELDS))
        return httpx.Response(200, text="status=Error&error=Invalid+OTP")

    paynow, _ = client(paynow_side)
    payment = paynow.create_payment("Order 1", "customer@example.com").add("Bananas", "2.50")
    response = paynow.send_mobile(payment, "0781234567", "omari")
    assert response.omari is not None
    assert response.omari.otp_reference == "PN-1"
    assert paynow.submit_otp(response, "123456").paid
    refused = paynow.submit_otp(otp_url, "000000")
    assert refused.status == "error"
    assert refused.error == "Invalid OTP"


def test_compat_submit_otp_needs_an_omari_payment() -> None:
    paynow, requests = client(reply(WEB_OK))
    response = paynow.send(paynow.create_payment("Order 1").add("Bananas", "2.50"))
    with pytest.raises(ValueError, match="O'mari"):
        paynow.submit_otp(response, "123456")
    assert len(requests) == 1
