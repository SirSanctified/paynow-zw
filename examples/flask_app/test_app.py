"""The whole payment flow against a fake Paynow: start, signed update, confirm, and forgeries."""

import hashlib
from typing import Any
from urllib.parse import parse_qsl, urlencode

import httpx
import pytest
from app import create_app
from flask.testing import FlaskClient
from paynow_zw import Paynow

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
    def __init__(self) -> None:
        self.reference = ""
        self.poll_status = "Paid"
        self.poll_amount = "10.00"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in ("/interface/initiatetransaction", "/interface/remotetransaction"):
            self.reference = dict(parse_qsl(request.content.decode()))["reference"]
            if path.endswith("initiatetransaction"):
                reply = [
                    ("status", "Ok"),
                    ("browserurl", "https://www.paynow.co.zw/pay/1"),
                    ("pollurl", POLL_URL),
                ]
            else:
                reply = [("status", "Ok"), ("instructions", "Dial *151#"), ("pollurl", POLL_URL)]
            return httpx.Response(200, text=signed(reply))
        return httpx.Response(
            200, text=status_message(self.reference, self.poll_status, self.poll_amount)
        )


@pytest.fixture
def paynow() -> FakePaynow:
    return FakePaynow()


@pytest.fixture
def web(paynow: FakePaynow) -> FlaskClient:
    client = Paynow(
        "1201",
        KEY,
        result_url="https://shop.example/payments/paynow/result",
        return_url="https://shop.example/return",
        http_client=httpx.Client(transport=httpx.MockTransport(paynow)),
    )

    def run_now(job: Any, *args: Any) -> None:
        job(*args)

    return create_app(client, background=run_now).test_client()


def post_update(web: FlaskClient, body: str) -> Any:
    """Post to the result URL the way Paynow does: a form-encoded body."""
    return web.post(
        "/payments/paynow/result", data=body, content_type="application/x-www-form-urlencoded"
    )


def payments(web: FlaskClient) -> Any:
    return web.application.extensions["payments"]


def start_ecocash(web: FlaskClient) -> str:
    response = web.post(
        "/payments/ecocash",
        data={"phone": "0771111111", "email": "you@example.com", "amount": "10.00"},
    )
    assert response.status_code == 200
    assert response.json is not None
    assert response.json["instructions"] == "Dial *151#"
    reference: str = response.json["reference"]
    return reference


def test_web_checkout_redirects_to_paynow(web: FlaskClient) -> None:
    response = web.post("/payments/web", data={"amount": "10.00"})
    assert response.status_code == 302
    assert response.headers["Location"] == "https://www.paynow.co.zw/pay/1"


def test_a_paid_update_is_confirmed_by_polling(web: FlaskClient) -> None:
    reference = start_ecocash(web)
    response = post_update(web, status_message(reference))
    assert response.status_code == 200
    state = web.get(f"/payments/{reference}").json
    assert state is not None
    assert state["paid"] is True
    assert state["amount"] == "10.00"


def test_a_forged_update_is_refused_and_changes_nothing(web: FlaskClient) -> None:
    reference = start_ecocash(web)
    forged = status_message(reference).replace("hash=", "hash=0")
    assert post_update(web, forged).status_code == 400
    assert post_update(web, f"reference={reference}&status=Paid").status_code == 400
    assert payments(web)[reference].paid is False


def test_a_different_amount_from_paynow_is_not_marked_paid(
    web: FlaskClient, paynow: FakePaynow
) -> None:
    paynow.poll_amount = "0.01"
    reference = start_ecocash(web)
    post_update(web, status_message(reference))
    assert payments(web)[reference].paid is False


def test_a_paid_payment_never_moves_backwards(web: FlaskClient) -> None:
    reference = start_ecocash(web)
    post_update(web, status_message(reference))
    post_update(web, status_message(reference, "Cancelled"))
    assert payments(web)[reference].paid is True
    assert payments(web)[reference].status == "Paid"


def test_a_bad_amount_is_refused(web: FlaskClient) -> None:
    assert web.post("/payments/web", data={"amount": "ten"}).status_code == 400
    assert web.post("/payments/web", data={"amount": "1.005"}).status_code == 400
