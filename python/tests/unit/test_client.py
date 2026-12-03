from collections.abc import Callable
from decimal import Decimal

import httpx
import pytest

from paynow_zw import (
    HashMismatchError,
    InitResponse,
    InvalidRequestError,
    Method,
    Payment,
    Paynow,
    PaynowApiError,
    Status,
    TransportError,
    UnexpectedResponseError,
    _client,
)
from paynow_zw._core import INITIATE_URL, REMOTE_URL, TRACE_URL
from paynow_zw._hashing import make_hash, verify_hash
from paynow_zw._wire import decode, encode

KEY = "3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977"
POLL_URL = "https://www.paynow.co.zw/Interface/CheckPayment/?guid=3cb27f4b"
STATUS_FIELDS = [
    ("reference", "INV-1001"),
    ("amount", "1.00"),
    ("paynowreference", "1169"),
    ("pollurl", POLL_URL),
    ("status", "Paid"),
]

Handler = Callable[[httpx.Request], httpx.Response]


def signed_body(fields: list[tuple[str, str]]) -> str:
    return encode([*fields, ("hash", make_hash(fields, KEY))])


def reply(fields: list[tuple[str, str]]) -> Handler:
    return lambda request: httpx.Response(200, text=signed_body(fields))


class Recorder:
    """Wraps a handler and keeps every request it saw."""

    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)


def client(handler: Handler, **options: object) -> tuple[Paynow, Recorder]:
    recorder = Recorder(handler)
    http = httpx.Client(transport=httpx.MockTransport(recorder))
    paynow = Paynow(
        "1201",
        KEY,
        result_url="https://shop.example/paynow/result",
        return_url="https://shop.example/return",
        http_client=http,
        **options,  # type: ignore[arg-type]
    )
    return paynow, recorder


# send


def test_send_posts_a_signed_form_and_returns_the_redirect() -> None:
    paynow, recorder = client(
        reply(
            [
                ("status", "Ok"),
                ("browserurl", "https://www.paynow.co.zw/pay/1"),
                ("pollurl", POLL_URL),
            ]
        )
    )
    init = paynow.send(paynow.create_payment("INV-1001").add("Test item", "1.00"))

    assert init.redirect_url == "https://www.paynow.co.zw/pay/1"
    assert init.poll_url == POLL_URL
    (request,) = recorder.requests
    assert request.method == "POST"
    assert str(request.url) == INITIATE_URL
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    assert request.headers["user-agent"].startswith("paynow-zw/")
    fields = decode(request.content)
    assert verify_hash(fields, KEY)
    assert dict(fields)["amount"] == "1.00"


def test_send_raises_paynows_error_message() -> None:
    paynow, _ = client(
        lambda request: httpx.Response(200, text="status=Error&error=Invalid+amount")
    )
    with pytest.raises(PaynowApiError, match="Invalid amount"):
        paynow.send(paynow.create_payment("INV-1").add("Item", "1.00"))


def test_send_refuses_a_forged_reply() -> None:
    forged = encode(
        [
            ("status", "Ok"),
            ("browserurl", "https://evil.example"),
            ("pollurl", POLL_URL),
            ("hash", "0" * 128),
        ]
    )
    paynow, _ = client(lambda request: httpx.Response(200, text=forged))
    with pytest.raises(HashMismatchError):
        paynow.send(paynow.create_payment("INV-1").add("Item", "1.00"))


# send_mobile


def test_send_mobile_generates_and_returns_a_merchant_trace() -> None:
    paynow, recorder = client(
        reply([("status", "Ok"), ("instructions", "Dial *151#"), ("pollurl", POLL_URL)])
    )
    init = paynow.send_mobile(
        paynow.create_payment("INV-1", auth_email="tendai@example.com").add("Item", "1.00"),
        "+263771111111",
        Method.ECOCASH,
    )

    assert init.instructions == "Dial *151#"
    assert init.merchant_trace is not None
    assert len(init.merchant_trace) == 32
    (request,) = recorder.requests
    assert str(request.url) == REMOTE_URL
    fields = dict(decode(request.content))
    assert fields["merchanttrace"] == init.merchant_trace
    assert fields["phone"] == "0771111111"
    assert fields["method"] == "ecocash"


def test_send_mobile_uses_the_callers_merchant_trace() -> None:
    paynow, recorder = client(reply([("status", "Ok"), ("pollurl", POLL_URL)]))
    init = paynow.send_mobile(
        paynow.create_payment("INV-1", auth_email="tendai@example.com").add("Item", "1.00"),
        "0771111111",
        Method.ONEMONEY,
        merchant_trace="my-trace",
    )
    assert init.merchant_trace == "my-trace"
    assert dict(decode(recorder.requests[0].content))["merchanttrace"] == "my-trace"


def test_invalid_requests_send_nothing() -> None:
    paynow, recorder = client(reply([]))
    with pytest.raises(InvalidRequestError):
        paynow.send_mobile(
            paynow.create_payment("INV-1").add("Item", "1.00"), "0771111111", Method.ECOCASH
        )
    assert recorder.requests == []


# Transport failures


def raise_(error: Exception) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    return handler


def test_a_timeout_while_initiating_raises_with_the_trace_and_is_not_resent() -> None:
    paynow, recorder = client(raise_(httpx.ReadTimeout("timed out")))
    with pytest.raises(TransportError, match="timed out starting the payment") as caught:
        paynow.send_mobile(
            paynow.create_payment("INV-1", auth_email="tendai@example.com").add("Item", "1.00"),
            "0771111111",
            Method.ECOCASH,
            merchant_trace="trace-1",
        )
    assert caught.value.merchant_trace == "trace-1"
    assert len(recorder.requests) == 1


def test_a_connection_failure_while_initiating_is_not_retried() -> None:
    paynow, recorder = client(raise_(httpx.ConnectError("refused")))
    with pytest.raises(TransportError, match="couldn't reach Paynow while starting"):
        paynow.send(paynow.create_payment("INV-1").add("Item", "1.00"))
    assert len(recorder.requests) == 1


def test_a_5xx_while_initiating_is_not_retried() -> None:
    paynow, recorder = client(lambda request: httpx.Response(503))
    with pytest.raises(UnexpectedResponseError, match="HTTP 503"):
        paynow.send(paynow.create_payment("INV-1").add("Item", "1.00"))
    assert len(recorder.requests) == 1


def test_an_html_502_page_raises_unexpected_response() -> None:
    paynow, _ = client(lambda request: httpx.Response(502, text="<html>Bad Gateway</html>"))
    with pytest.raises(UnexpectedResponseError, match="HTTP 502"):
        paynow.send(paynow.create_payment("INV-1").add("Item", "1.00"))


def test_an_html_page_with_status_200_raises_unexpected_response() -> None:
    paynow, _ = client(lambda request: httpx.Response(200, text="<html>Maintenance</html>"))
    with pytest.raises(UnexpectedResponseError):
        paynow.poll(POLL_URL)


def test_redirects_are_not_followed_even_by_a_callers_client() -> None:
    recorder = Recorder(
        lambda request: httpx.Response(302, headers={"location": "https://evil.example/poll"})
    )
    http = httpx.Client(transport=httpx.MockTransport(recorder), follow_redirects=True)
    paynow = Paynow("1201", KEY, http_client=http)
    with pytest.raises(UnexpectedResponseError, match="HTTP 302"):
        paynow.poll(POLL_URL)
    assert len(recorder.requests) == 1


# poll and parse_status_update


def test_poll_posts_an_empty_body_and_verifies_the_reply() -> None:
    paynow, recorder = client(reply(STATUS_FIELDS))
    status = paynow.poll(POLL_URL)
    assert status.status is Status.PAID
    assert status.paid
    assert status.amount == Decimal("1.00")
    (request,) = recorder.requests
    assert str(request.url) == POLL_URL
    assert request.content == b""


def test_poll_refuses_urls_off_paynows_host_without_sending() -> None:
    paynow, recorder = client(reply(STATUS_FIELDS))
    for url in ("http://www.paynow.co.zw/poll", "https://evil.example/poll"):
        with pytest.raises(InvalidRequestError):
            paynow.poll(url)
    assert recorder.requests == []


def test_poll_hosts_can_be_changed_for_tests() -> None:
    paynow, _ = client(reply(STATUS_FIELDS), allowed_poll_hosts=["paynow.test"])
    assert paynow.poll("https://paynow.test/poll").paid


def test_parse_status_update_needs_no_network() -> None:
    paynow, recorder = client(reply([]))
    update = paynow.parse_status_update(signed_body(STATUS_FIELDS).encode())
    assert update.reference == "INV-1001"
    assert recorder.requests == []


# Configuration


def test_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAYNOW_INTEGRATION_ID", "1201")
    monkeypatch.setenv("PAYNOW_INTEGRATION_KEY", KEY)
    monkeypatch.setenv("PAYNOW_RESULT_URL", "https://shop.example/result")
    monkeypatch.delenv("PAYNOW_RETURN_URL", raising=False)
    recorder = Recorder(reply([("status", "Ok"), ("browserurl", "x"), ("pollurl", POLL_URL)]))
    paynow = Paynow.from_env(http_client=httpx.Client(transport=httpx.MockTransport(recorder)))
    assert repr(paynow) == "Paynow(integration_id='1201')"
    payment = paynow.create_payment("INV-1", return_url="https://shop.example/return")
    paynow.send(payment.add("Item", "1.00"))
    assert dict(decode(recorder.requests[0].content))["resulturl"] == "https://shop.example/result"


def test_from_env_names_the_missing_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PAYNOW_INTEGRATION_ID", raising=False)
    monkeypatch.delenv("PAYNOW_INTEGRATION_KEY", raising=False)
    with pytest.raises(
        InvalidRequestError, match="PAYNOW_INTEGRATION_ID and PAYNOW_INTEGRATION_KEY"
    ):
        Paynow.from_env()


def test_empty_credentials_are_refused() -> None:
    with pytest.raises(InvalidRequestError):
        Paynow("", KEY)
    with pytest.raises(InvalidRequestError):
        Paynow("1201", "")


def test_the_key_never_appears_in_repr() -> None:
    paynow = Paynow("1201", KEY)
    assert KEY not in repr(paynow)
    assert KEY not in repr(paynow._config)


def test_default_timeouts_are_5s_to_connect_and_30s_otherwise() -> None:
    with Paynow("1201", KEY) as paynow:
        assert paynow._http.timeout == httpx.Timeout(30.0, connect=5.0)


def test_a_callers_client_keeps_its_own_timeout() -> None:
    recorder = Recorder(reply(STATUS_FIELDS))
    http = httpx.Client(transport=httpx.MockTransport(recorder), timeout=7.0)
    Paynow("1201", KEY, http_client=http).poll(POLL_URL)
    assert recorder.requests[0].extensions["timeout"]["read"] == 7.0


def test_an_explicit_timeout_overrides_a_callers_client() -> None:
    recorder = Recorder(reply(STATUS_FIELDS))
    http = httpx.Client(transport=httpx.MockTransport(recorder), timeout=7.0)
    Paynow("1201", KEY, http_client=http, timeout=2.0).poll(POLL_URL)
    assert recorder.requests[0].extensions["timeout"]["read"] == 2.0


def test_closing_leaves_a_callers_client_open() -> None:
    http = httpx.Client()
    with Paynow("1201", KEY, http_client=http):
        pass
    assert not http.is_closed
    http.close()


def test_closing_closes_the_clients_own_connections() -> None:
    with Paynow("1201", KEY) as paynow:
        pass
    assert paynow._http.is_closed


# Retries for poll and trace


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []
    monkeypatch.setattr(_client, "_sleep", slept.append)
    return slept


def flaky(failures: list[Exception | int], then: Handler) -> Handler:
    """Fail with each exception or HTTP status in turn, then answer with `then`."""
    remaining = list(failures)

    def handler(request: httpx.Request) -> httpx.Response:
        if remaining:
            failure = remaining.pop(0)
            if isinstance(failure, Exception):
                raise failure
            return httpx.Response(failure, text="<html>error</html>")
        return then(request)

    return handler


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("refused"),
        httpx.ConnectTimeout("slow to connect"),
        httpx.ReadError("connection reset"),
        httpx.RemoteProtocolError("server disconnected"),
        502,
        503,
    ],
    ids=["connect-error", "connect-timeout", "read-error", "disconnected", "502", "503"],
)
def test_poll_retries_connection_errors_and_5xx(
    failure: Exception | int, sleeps: list[float]
) -> None:
    paynow, recorder = client(flaky([failure, failure], reply(STATUS_FIELDS)))
    assert paynow.poll(POLL_URL).paid
    assert len(recorder.requests) == 3
    assert sleeps == [0.5, 1.0]


def test_poll_gives_up_after_three_retries(sleeps: list[float]) -> None:
    paynow, recorder = client(raise_(httpx.ConnectError("refused")))
    with pytest.raises(TransportError, match="couldn't reach Paynow while polling"):
        paynow.poll(POLL_URL)
    assert len(recorder.requests) == 4
    assert sleeps == [0.5, 1.0, 2.0]


def test_poll_reports_the_last_5xx_after_retries(sleeps: list[float]) -> None:
    paynow, recorder = client(lambda request: httpx.Response(503))
    with pytest.raises(UnexpectedResponseError, match="HTTP 503 while polling"):
        paynow.poll(POLL_URL)
    assert len(recorder.requests) == 4


@pytest.mark.parametrize("status", [400, 404, 302])
def test_poll_does_not_retry_other_http_errors(status: int, sleeps: list[float]) -> None:
    paynow, recorder = client(lambda request: httpx.Response(status))
    with pytest.raises(UnexpectedResponseError, match=f"HTTP {status}"):
        paynow.poll(POLL_URL)
    assert len(recorder.requests) == 1
    assert sleeps == []


def test_poll_does_not_retry_a_read_timeout(sleeps: list[float]) -> None:
    paynow, recorder = client(raise_(httpx.ReadTimeout("slow reply")))
    with pytest.raises(TransportError, match="timed out polling"):
        paynow.poll(POLL_URL)
    assert len(recorder.requests) == 1


# trace


def test_trace_posts_a_signed_request_and_returns_the_status() -> None:
    paynow, recorder = client(reply(STATUS_FIELDS))
    status = paynow.trace("0f8fad5bd9cb469fa16570867728950e")
    assert status is not None
    assert status.reference == "INV-1001"
    assert status.paid
    (request,) = recorder.requests
    assert str(request.url) == TRACE_URL
    fields = decode(request.content)
    assert [key for key, _ in fields] == ["id", "merchanttrace", "status", "hash"]
    assert dict(fields)["merchanttrace"] == "0f8fad5bd9cb469fa16570867728950e"
    assert verify_hash(fields, KEY)


def test_trace_returns_none_when_paynow_has_no_such_payment() -> None:
    paynow, _ = client(reply([("status", "NotFound")]))
    assert paynow.trace("unknown") is None


def test_trace_refuses_an_unsigned_not_found() -> None:
    paynow, _ = client(lambda request: httpx.Response(200, text="status=NotFound"))
    with pytest.raises(HashMismatchError):
        paynow.trace("unknown")


@pytest.mark.parametrize("trace", ["", "t" * 33])
def test_trace_refuses_a_bad_merchant_trace_without_sending(trace: str) -> None:
    paynow, recorder = client(reply(STATUS_FIELDS))
    with pytest.raises(InvalidRequestError, match="merchant_trace"):
        paynow.trace(trace)
    assert recorder.requests == []


def test_trace_retries_and_carries_the_trace_when_it_gives_up(sleeps: list[float]) -> None:
    paynow, recorder = client(raise_(httpx.ConnectError("refused")))
    with pytest.raises(TransportError, match="tracing the payment") as caught:
        paynow.trace("trace-1")
    assert caught.value.merchant_trace == "trace-1"
    assert len(recorder.requests) == 4


def test_a_timed_out_express_checkout_can_be_traced(sleeps: list[float]) -> None:
    traced: list[str] = []

    def paynow_side(request: httpx.Request) -> httpx.Response:
        if str(request.url) == REMOTE_URL:
            raise httpx.ReadTimeout("slow reply")
        traced.append(dict(decode(request.content))["merchanttrace"])
        return httpx.Response(200, text=signed_body([*STATUS_FIELDS[:4], ("status", "Sent")]))

    paynow, _ = client(paynow_side)
    payment = paynow.create_payment("INV-1", auth_email="tendai@example.com").add("Item", "1.00")
    with pytest.raises(TransportError) as caught:
        paynow.send_mobile(payment, "0771111111", Method.ECOCASH)
    trace = caught.value.merchant_trace
    assert trace is not None
    status = paynow.trace(trace)
    assert status is not None
    assert status.status is Status.SENT
    assert traced == [trace]


def test_send_mobile_for_innbucks_returns_the_code() -> None:
    paynow, recorder = client(
        reply(
            [
                ("status", "Ok"),
                ("authorizationcode", "123456789"),
                ("authorizationexpires", "3-Dec-2026 14:05"),
                ("pollurl", POLL_URL),
            ]
        )
    )
    payment = paynow.create_payment("INV-1", auth_email="tendai@example.com").add("Item", "1.00")
    init = paynow.send_mobile(payment, "0771234567", Method.INNBUCKS)
    assert init.innbucks is not None
    assert init.innbucks.authorization_code == "123456789"
    assert init.innbucks.expires_at is not None
    assert init.innbucks.expires_at.isoformat() == "2026-12-03T14:05:00+02:00"
    assert dict(decode(recorder.requests[0].content))["method"] == "innbucks"


# O'mari

OTP_URL = "https://www.paynow.co.zw/interface/remoteotp?guid=3cb27f4b"


def omari_paynow() -> tuple[Paynow, Recorder]:
    def paynow_side(request: httpx.Request) -> httpx.Response:
        if str(request.url) == REMOTE_URL:
            fields = [
                ("status", "Ok"),
                ("otpreference", "PN-4821"),
                ("remoteotpurl", OTP_URL),
                ("pollurl", POLL_URL),
            ]
            return httpx.Response(200, text=signed_body(fields))
        if dict(decode(request.content))["otp"] == "123456":
            return httpx.Response(200, text=signed_body(STATUS_FIELDS))
        return httpx.Response(200, text="status=Error&error=Invalid+OTP")

    return client(paynow_side)


def omari_payment(paynow: Paynow) -> Payment:
    return paynow.create_payment("INV-1", auth_email="tendai@example.com").add("Item", "1.00")


def test_omari_payment_finishes_with_the_customers_code() -> None:
    paynow, recorder = omari_paynow()
    init = paynow.send_mobile(omari_payment(paynow), "0781234567", Method.OMARI)
    assert init.omari is not None
    assert init.omari.otp_reference == "PN-4821"

    status = paynow.submit_otp(init, "123456")

    assert status.paid
    otp_request = recorder.requests[1]
    assert str(otp_request.url) == OTP_URL
    assert verify_hash(decode(otp_request.content), KEY)


def test_submit_otp_accepts_a_stored_otp_url() -> None:
    paynow, _ = omari_paynow()
    assert paynow.submit_otp(OTP_URL, "123456").paid


def test_a_wrong_code_raises_paynows_error() -> None:
    paynow, _ = omari_paynow()
    with pytest.raises(PaynowApiError, match="Invalid OTP"):
        paynow.submit_otp(OTP_URL, "000000")


def test_submit_otp_needs_an_omari_payment() -> None:
    paynow, recorder = client(reply([]))
    init = InitResponse(poll_url=POLL_URL)
    with pytest.raises(InvalidRequestError, match="O'mari"):
        paynow.submit_otp(init, "123456")
    with pytest.raises(InvalidRequestError, match="OTP URLs"):
        paynow.submit_otp("https://evil.example/otp", "123456")
    assert recorder.requests == []


def test_submit_otp_is_never_retried(sleeps: list[float]) -> None:
    paynow, recorder = client(raise_(httpx.ConnectError("refused")))
    with pytest.raises(TransportError, match="sending the O'mari code"):
        paynow.submit_otp(OTP_URL, "123456")
    assert len(recorder.requests) == 1
    assert sleeps == []


# Card tokens


def test_send_with_tokenize_asks_for_a_token() -> None:
    paynow, recorder = client(
        reply(
            [
                ("status", "Ok"),
                ("browserurl", "https://www.paynow.co.zw/pay/1"),
                ("pollurl", POLL_URL),
            ]
        )
    )
    paynow.send(paynow.create_payment("INV-1").add("Item", "1.00"), tokenize=True)
    assert dict(decode(recorder.requests[0].content))["tokenize"] == "true"


def test_send_token_charges_a_saved_card() -> None:
    paynow, recorder = client(reply([("status", "Ok"), ("pollurl", POLL_URL)]))
    payment = paynow.create_payment("INV-1", auth_email="tendai@example.com").add("Item", "1.00")
    init = paynow.send_token(payment, "1" * 32, Method.ZIMSWITCH, merchant_trace="trace-1")
    assert init.poll_url == POLL_URL
    assert init.merchant_trace == "trace-1"
    fields = dict(decode(recorder.requests[0].content))
    assert (fields["method"], fields["token"]) == ("zimswitch", "1" * 32)
    assert "phone" not in fields


def test_a_timed_out_token_payment_is_not_resent(sleeps: list[float]) -> None:
    paynow, recorder = client(raise_(httpx.ReadTimeout("slow")))
    payment = paynow.create_payment("INV-1", auth_email="tendai@example.com").add("Item", "1.00")
    with pytest.raises(TransportError) as caught:
        paynow.send_token(payment, "1" * 32, Method.ZIMSWITCH)
    assert caught.value.merchant_trace is not None
    assert len(recorder.requests) == 1
