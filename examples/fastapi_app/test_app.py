"""The whole payment flow against a fake Paynow: start, signed update, confirm, and forgeries."""

import hashlib
from urllib.parse import parse_qsl, urlencode

import httpx
import pytest
from app import create_app
from fastapi.testclient import TestClient
from paynow_zw import AsyncPaynow

KEY = "3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977"  # Paynow's published example key
POLL_URL = "https://www.paynow.co.zw/Interface/CheckPayment/?guid=test"


def signed(fields: list[tuple[str, str]], key: str = KEY) -> str:
    """Sign a message the way Paynow does: values in order, then the key, SHA-512."""
    joined = "".join(value for _, value in fields) + key.lower()
    digest = hashlib.sha512(joined.encode()).hexdigest().upper()
    return urlencode([*fields, ("hash", digest)])


def status_message(reference: str, status: str = "Paid", amount: str = "10.00") -> str:
    return signed(
        [
            ("reference", reference),
            ("amount", amount),
            ("paynowreference", "1169"),
            ("pollurl", POLL_URL),
            ("status", status),
        ]
    )


class FakePaynow:
    """Answers express checkouts and polls; `poll_amount` lets a test change the polled amount."""

    def __init__(self) -> None:
        self.reference = ""
        self.poll_status = "Paid"
        self.poll_amount = "10.00"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/interface/remotetransaction":
            self.reference = dict(parse_qsl(request.content.decode()))["reference"]
            reply = [("status", "Ok"), ("instructions", "Dial *151#"), ("pollurl", POLL_URL)]
            return httpx.Response(200, text=signed(reply))
        return httpx.Response(
            200, text=status_message(self.reference, self.poll_status, self.poll_amount)
        )


@pytest.fixture
def paynow() -> FakePaynow:
    return FakePaynow()


@pytest.fixture
def api(paynow: FakePaynow) -> TestClient:
    client = AsyncPaynow(
        "1201",
        KEY,
        result_url="https://shop.example/payments/paynow/result",
        return_url="https://shop.example/return",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(paynow)),
    )
    return TestClient(create_app(client))


def start(api: TestClient) -> str:
    response = api.post(
        "/payments", json={"phone": "0771111111", "email": "you@example.com", "amount": "10.00"}
    )
    assert response.status_code == 200
    assert response.json()["instructions"] == "Dial *151#"
    reference: str = response.json()["reference"]
    return reference


def test_a_paid_update_is_confirmed_by_polling(api: TestClient) -> None:
    with api:
        reference = start(api)
        response = api.post("/payments/paynow/result", content=status_message(reference))
        assert response.status_code == 200
        assert response.text == "OK"
        state = api.get(f"/payments/{reference}").json()
    assert state["paid"] is True
    assert state["status"] == "Paid"
    assert state["amount"] == "10.00"


def test_a_forged_update_is_refused_and_changes_nothing(api: TestClient) -> None:
    with api:
        reference = start(api)
        forged = status_message(reference).replace("hash=", "hash=0")
        assert api.post("/payments/paynow/result", content=forged).status_code == 400
        assert (
            api.post(
                "/payments/paynow/result", content=f"reference={reference}&status=Paid"
            ).status_code
            == 400
        )
        assert api.app.state.store.payments[reference].paid is False


def test_a_different_amount_from_paynow_is_not_marked_paid(
    api: TestClient, paynow: FakePaynow
) -> None:
    paynow.poll_amount = "0.01"
    with api:
        reference = start(api)
        api.post("/payments/paynow/result", content=status_message(reference))
        assert api.app.state.store.payments[reference].paid is False


def test_a_paid_payment_never_moves_backwards(api: TestClient) -> None:
    with api:
        reference = start(api)
        api.post("/payments/paynow/result", content=status_message(reference))
        api.post("/payments/paynow/result", content=status_message(reference, "Cancelled"))
        record = api.app.state.store.payments[reference]
    assert record.paid is True
    assert record.status == "Paid"


def test_the_status_page_polls_once_while_pending(api: TestClient, paynow: FakePaynow) -> None:
    paynow.poll_status = "Sent"
    with api:
        reference = start(api)
        assert api.get(f"/payments/{reference}").json()["status"] == "Sent"
        paynow.poll_status = "Paid"
        assert api.get(f"/payments/{reference}").json()["paid"] is True


def test_paynows_refusal_is_shown_to_the_customer(paynow: FakePaynow) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="status=Error&error=Insufficient+balance")

    client = AsyncPaynow(
        "1201",
        KEY,
        result_url="https://shop.example/r",
        return_url="https://shop.example/r",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(refuse)),
    )
    with TestClient(create_app(client)) as api:
        response = api.post(
            "/payments", json={"phone": "0774444444", "email": "you@example.com", "amount": "10.00"}
        )
    assert response.status_code == 400
    assert response.json()["detail"] == "Insufficient balance"
