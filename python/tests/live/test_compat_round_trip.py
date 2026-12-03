"""paynow_zw.compat against Paynow test mode, used the way the official package is."""

import pytest
from live_helpers import required_env, unique

from paynow_zw.compat import Paynow

pytestmark = pytest.mark.live


@pytest.fixture
def paynow() -> Paynow:
    return Paynow(
        required_env("PAYNOW_TEST_INTEGRATION_ID"),
        required_env("PAYNOW_TEST_INTEGRATION_KEY"),
        "https://example.com/return",
        "https://example.com/paynow/result",
    )


def test_compat_web_checkout_and_status(paynow: Paynow) -> None:
    payment = paynow.create_payment(unique("COMPAT")).add("Bananas", "2.50")
    response = paynow.send(payment)
    assert response.success
    assert response.has_redirect
    assert response.poll_url is not None
    status = paynow.check_transaction_status(response.poll_url)
    assert status.status == "created"
    assert not status.paid
    assert status.amount == 2.5


def test_compat_express_checkout(paynow: Paynow, auth_email: str) -> None:
    payment = paynow.create_payment(unique("COMPAT"), auth_email).add("Bananas", "2.50")
    response = paynow.send_mobile(payment, "0771111111", "ecocash")
    assert response.success
    assert response.instructions
    assert response.instruction == response.instructions


def test_compat_refused_payment_returns_paynows_error(paynow: Paynow, auth_email: str) -> None:
    payment = paynow.create_payment(unique("COMPAT"), auth_email).add("Bananas", "2.50")
    response = paynow.send_mobile(payment, "0774444444", "ecocash")
    assert not response.success
    assert response.error == "Insufficient balance"
