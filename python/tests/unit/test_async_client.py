"""AsyncPaynow behaves like Paynow: the same requests, checks, retries and errors."""

from collections.abc import Callable
from decimal import Decimal

import httpx
import pytest

from paynow_zw import (
    AsyncPaynow,
    HashMismatchError,
    InvalidRequestError,
    Method,
    PaynowApiError,
    Status,
    TransportError,
    UnexpectedResponseError,
    _async_client,
)
from paynow_zw._core import INITIATE_URL, REMOTE_URL, TRACE_URL
from paynow_zw._hashing import make_hash, verify_hash
from paynow_zw._wire import decode, encode

pytestmark = pytest.mark.anyio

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


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []

    async def record(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(_async_client, "_sleep", record)
    return slept


def signed_body(fields: list[tuple[str, str]]) -> str:
    return encode([*fields, ("hash", make_hash(fields, KEY))])


def reply(fields: list[tuple[str, str]]) -> Handler:
    return lambda request: httpx.Response(200, text=signed_body(fields))


def raise_(error: Exception) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    return handler


class Recorder:
    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)


def client(handler: Handler, **options: object) -> tuple[AsyncPaynow, Recorder]:
    recorder = Recorder(handler)
    http = httpx.AsyncClient(transport=httpx.MockTransport(recorder))
    paynow = AsyncPaynow(
        "1201",
        KEY,
        result_url="https://shop.example/paynow/result",
        return_url="https://shop.example/return",
        http_client=http,
        **options,  # type: ignore[arg-type]
    )
    return paynow, recorder


async def test_send_posts_a_signed_form_and_returns_the_redirect() -> None:
    paynow, recorder = client(
        reply(
            [
                ("status", "Ok"),
                ("browserurl", "https://www.paynow.co.zw/pay/1"),
                ("pollurl", POLL_URL),
            ]
        )
    )
    init = await paynow.send(paynow.create_payment("INV-1001").add("Item", "1.00"))
    assert init.redirect_url == "https://www.paynow.co.zw/pay/1"
    (request,) = recorder.requests
    assert str(request.url) == INITIATE_URL
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    assert verify_hash(decode(request.content), KEY)


async def test_send_mobile_generates_a_merchant_trace() -> None:
    paynow, recorder = client(
        reply([("status", "Ok"), ("instructions", "Dial"), ("pollurl", POLL_URL)])
    )
    payment = paynow.create_payment("INV-1", auth_email="tendai@example.com").add("Item", "1.00")
    init = await paynow.send_mobile(payment, "0771111111", Method.ECOCASH)
    assert init.merchant_trace is not None
    assert len(init.merchant_trace) == 32
    (request,) = recorder.requests
    assert str(request.url) == REMOTE_URL
    assert dict(decode(request.content))["merchanttrace"] == init.merchant_trace


async def test_errors_are_the_same_as_the_sync_clients() -> None:
    paynow, _ = client(
        lambda request: httpx.Response(200, text="status=Error&error=Invalid+amount")
    )
    with pytest.raises(PaynowApiError, match="Invalid amount"):
        await paynow.send(paynow.create_payment("INV-1").add("Item", "1.00"))

    forged = encode(
        [("status", "Ok"), ("browserurl", "x"), ("pollurl", POLL_URL), ("hash", "0" * 128)]
    )
    paynow, _ = client(lambda request: httpx.Response(200, text=forged))
    with pytest.raises(HashMismatchError):
        await paynow.send(paynow.create_payment("INV-1").add("Item", "1.00"))


async def test_a_timeout_while_initiating_carries_the_trace_and_is_not_resent(
    sleeps: list[float],
) -> None:
    paynow, recorder = client(raise_(httpx.ReadTimeout("timed out")))
    payment = paynow.create_payment("INV-1", auth_email="tendai@example.com").add("Item", "1.00")
    with pytest.raises(TransportError, match="timed out starting the payment") as caught:
        await paynow.send_mobile(payment, "0771111111", Method.ECOCASH, merchant_trace="trace-1")
    assert caught.value.merchant_trace == "trace-1"
    assert len(recorder.requests) == 1
    assert sleeps == []


async def test_a_5xx_while_initiating_is_not_retried(sleeps: list[float]) -> None:
    paynow, recorder = client(lambda request: httpx.Response(503))
    with pytest.raises(UnexpectedResponseError, match="HTTP 503"):
        await paynow.send(paynow.create_payment("INV-1").add("Item", "1.00"))
    assert len(recorder.requests) == 1


async def test_poll_verifies_the_reply_and_posts_an_empty_body() -> None:
    paynow, recorder = client(reply(STATUS_FIELDS))
    status = await paynow.poll(POLL_URL)
    assert status.status is Status.PAID
    assert status.amount == Decimal("1.00")
    assert recorder.requests[0].content == b""


async def test_poll_refuses_urls_off_paynows_host_without_sending() -> None:
    paynow, recorder = client(reply(STATUS_FIELDS))
    with pytest.raises(InvalidRequestError):
        await paynow.poll("https://evil.example/poll")
    assert recorder.requests == []


async def test_poll_retries_connection_errors_then_succeeds(sleeps: list[float]) -> None:
    failures: list[Exception] = [httpx.ConnectError("refused"), httpx.ReadError("reset")]

    def handler(request: httpx.Request) -> httpx.Response:
        if failures:
            raise failures.pop(0)
        return httpx.Response(200, text=signed_body(STATUS_FIELDS))

    paynow, recorder = client(handler)
    assert (await paynow.poll(POLL_URL)).paid
    assert len(recorder.requests) == 3
    assert sleeps == [0.5, 1.0]


async def test_poll_gives_up_after_three_retries(sleeps: list[float]) -> None:
    paynow, recorder = client(lambda request: httpx.Response(502))
    with pytest.raises(UnexpectedResponseError, match="HTTP 502 while polling"):
        await paynow.poll(POLL_URL)
    assert len(recorder.requests) == 4
    assert sleeps == [0.5, 1.0, 2.0]


async def test_poll_reports_a_connection_failure_after_retries(sleeps: list[float]) -> None:
    paynow, recorder = client(raise_(httpx.ConnectError("refused")))
    with pytest.raises(TransportError, match="couldn't reach Paynow while polling"):
        await paynow.poll(POLL_URL)
    assert len(recorder.requests) == 4


async def test_trace_returns_the_status_or_none() -> None:
    paynow, recorder = client(reply(STATUS_FIELDS))
    status = await paynow.trace("trace-1")
    assert status is not None
    assert status.reference == "INV-1001"
    assert str(recorder.requests[0].url) == TRACE_URL

    paynow, _ = client(reply([("status", "NotFound")]))
    assert await paynow.trace("unknown") is None


async def test_redirects_are_not_followed_even_by_a_callers_client() -> None:
    recorder = Recorder(
        lambda request: httpx.Response(302, headers={"location": "https://evil.example"})
    )
    http = httpx.AsyncClient(transport=httpx.MockTransport(recorder), follow_redirects=True)
    paynow = AsyncPaynow("1201", KEY, http_client=http)
    with pytest.raises(UnexpectedResponseError, match="HTTP 302"):
        await paynow.poll(POLL_URL)
    assert len(recorder.requests) == 1


async def test_parse_status_update_is_not_awaited() -> None:
    paynow, recorder = client(reply([]))
    update = paynow.parse_status_update(signed_body(STATUS_FIELDS))
    assert update.paid
    assert recorder.requests == []


async def test_from_env_and_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAYNOW_INTEGRATION_ID", "1201")
    monkeypatch.setenv("PAYNOW_INTEGRATION_KEY", KEY)
    async with AsyncPaynow.from_env() as paynow:
        assert repr(paynow) == "AsyncPaynow(integration_id='1201')"
        assert KEY not in repr(paynow)


async def test_the_clients_own_connections_close_and_a_callers_stay_open() -> None:
    async with AsyncPaynow("1201", KEY) as paynow:
        assert paynow._http.timeout == httpx.Timeout(30.0, connect=5.0)
    assert paynow._http.is_closed

    http = httpx.AsyncClient()
    async with AsyncPaynow("1201", KEY, http_client=http):
        pass
    assert not http.is_closed
    await http.aclose()


async def test_a_callers_client_keeps_its_timeout_unless_one_is_passed() -> None:
    recorder = Recorder(reply(STATUS_FIELDS))
    http = httpx.AsyncClient(transport=httpx.MockTransport(recorder), timeout=7.0)
    await AsyncPaynow("1201", KEY, http_client=http).poll(POLL_URL)
    await AsyncPaynow("1201", KEY, http_client=http, timeout=2.0).poll(POLL_URL)
    assert [r.extensions["timeout"]["read"] for r in recorder.requests] == [7.0, 2.0]


async def test_send_mobile_for_innbucks_returns_the_code() -> None:
    paynow, _ = client(
        reply([("status", "Ok"), ("authorizationcode", "987654"), ("pollurl", POLL_URL)])
    )
    payment = paynow.create_payment("INV-1", auth_email="tendai@example.com").add("Item", "1.00")
    init = await paynow.send_mobile(payment, "0771234567", Method.INNBUCKS)
    assert init.innbucks is not None
    assert init.innbucks.deep_link.endswith("paymentToken=987654")


async def test_omari_payment_finishes_with_the_customers_code(sleeps: list[float]) -> None:
    otp_url = "https://www.paynow.co.zw/interface/remoteotp?guid=3cb27f4b"

    def paynow_side(request: httpx.Request) -> httpx.Response:
        if str(request.url) == REMOTE_URL:
            fields = [
                ("status", "Ok"),
                ("otpreference", "PN-1"),
                ("remoteotpurl", otp_url),
                ("pollurl", POLL_URL),
            ]
            return httpx.Response(200, text=signed_body(fields))
        return httpx.Response(200, text=signed_body(STATUS_FIELDS))

    paynow, recorder = client(paynow_side)
    payment = paynow.create_payment("INV-1", auth_email="tendai@example.com").add("Item", "1.00")
    init = await paynow.send_mobile(payment, "0781234567", Method.OMARI)
    assert (await paynow.submit_otp(init, "123456")).paid
    assert str(recorder.requests[1].url) == otp_url

    paynow, recorder = client(raise_(httpx.ConnectError("refused")))
    with pytest.raises(TransportError):
        await paynow.submit_otp(otp_url, "123456")
    assert len(recorder.requests) == 1
    assert sleeps == []


async def test_send_token_and_tokenize() -> None:
    paynow, recorder = client(
        reply(
            [
                ("status", "Ok"),
                ("browserurl", "https://www.paynow.co.zw/pay/1"),
                ("pollurl", POLL_URL),
            ]
        )
    )
    await paynow.send(paynow.create_payment("INV-1").add("Item", "1.00"), tokenize=True)
    payment = paynow.create_payment("INV-2", auth_email="tendai@example.com").add("Item", "1.00")
    init = await paynow.send_token(payment, "{token}", Method.VISA_MASTERCARD)
    assert init.merchant_trace is not None
    assert dict(decode(recorder.requests[0].content))["tokenize"] == "true"
    assert dict(decode(recorder.requests[1].content))["token"] == "{token}"
