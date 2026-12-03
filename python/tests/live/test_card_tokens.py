"""Card tokens in Paynow test mode, with Paynow's published test tokens.

Skipped, with Paynow's reason, until Paynow approves tokenising for the merchant and enables
the vmc method on the test integration.
"""

import time

import pytest
from live_helpers import unique, wait_for_outcome

from paynow_zw import Method, Paynow, PaynowApiError, Status

pytestmark = pytest.mark.live

SUCCESS_TOKENS = {
    Method.VISA_MASTERCARD: "{11111111-1111-1111-1111-111111111111}",
    Method.ZIMSWITCH: "1" * 32,
}
NOT_ENABLED = ("does not have any ACTIVE", "not permitted")


def skip_if_not_enabled(error: PaynowApiError) -> None:
    if any(phrase in error.message for phrase in NOT_ENABLED):
        pytest.skip(f"not enabled for the test merchant: {error.message}")


@pytest.mark.parametrize("method", list(SUCCESS_TOKENS), ids=str)
def test_success_token_is_paid(paynow: Paynow, auth_email: str, method: Method) -> None:
    payment = paynow.create_payment(unique("LIVE TOKEN"), auth_email=auth_email).add("Item", "1.00")
    started_at = time.monotonic()
    try:
        init = paynow.send_token(payment, SUCCESS_TOKENS[method], method)
    except PaynowApiError as exc:
        skip_if_not_enabled(exc)
        raise
    status = wait_for_outcome(paynow, init.poll_url, started_at=started_at, after=5, deadline=60)
    assert status.status is Status.PAID


def test_web_checkout_can_ask_for_a_token(paynow: Paynow) -> None:
    payment = paynow.create_payment(unique("LIVE TOKENIZE")).add("Item", "1.00")
    try:
        init = paynow.send(payment, tokenize=True)
    except PaynowApiError as exc:
        skip_if_not_enabled(exc)
        raise
    assert init.redirect_url
