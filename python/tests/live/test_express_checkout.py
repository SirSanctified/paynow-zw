"""EcoCash and OneMoney in Paynow test mode, with every documented test number.

The three numbers that settle later are sent together and waited on in parallel, so the module
takes about 45 seconds. A wallet the test integration hasn't enabled is skipped, with the reason.
"""

import time
import uuid
from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import urlsplit

import pytest
from live_helpers import unique, wait_for_outcome

from paynow_zw import InitResponse, Method, Payment, Paynow, PaynowApiError, Status

pytestmark = pytest.mark.live

SUCCESS = "0771111111"
SLOW_SUCCESS = "0772222222"
CANCELLED = "0773333333"
INSUFFICIENT_BALANCE = "0774444444"
WALLETS = [Method.ECOCASH, Method.ONEMONEY]


@dataclass(frozen=True)
class Started:
    payment: Payment
    init: InitResponse
    started_at: float


def send_or_skip(paynow: Paynow, payment: Payment, phone: str, method: Method) -> InitResponse:
    try:
        return paynow.send_mobile(payment, phone, method)
    except PaynowApiError as exc:
        if "does not have any ACTIVE" in exc.message:
            pytest.skip(f"{method} isn't enabled on the test integration: {exc.message}")
        raise


def new_payment(paynow: Paynow, auth_email: str) -> Payment:
    return paynow.create_payment(unique("LIVE"), auth_email=auth_email).add("Live test", "1.00")


@pytest.fixture(scope="module", params=WALLETS, ids=str)
def started(request: pytest.FixtureRequest, paynow: Paynow, auth_email: str) -> dict[str, Started]:
    method: Method = request.param
    payments: dict[str, Started] = {}
    for phone in (SUCCESS, SLOW_SUCCESS, CANCELLED):
        payment = new_payment(paynow, auth_email)
        init = send_or_skip(paynow, payment, phone, method)
        payments[phone] = Started(payment, init, time.monotonic())
    return payments


def test_express_replies_carry_instructions_and_a_trace(started: dict[str, Started]) -> None:
    for each in started.values():
        assert each.init.instructions
        assert each.init.merchant_trace is not None
        assert len(each.init.merchant_trace) == 32
        assert urlsplit(each.init.poll_url).hostname == "www.paynow.co.zw"


def test_success_number_is_paid(paynow: Paynow, started: dict[str, Started]) -> None:
    each = started[SUCCESS]
    status = wait_for_outcome(
        paynow, each.init.poll_url, started_at=each.started_at, after=5, deadline=30
    )
    assert status.status is Status.PAID
    assert status.paid
    assert status.reference == each.payment.reference
    assert status.amount == Decimal("1.00")


def test_slow_success_number_is_paid(paynow: Paynow, started: dict[str, Started]) -> None:
    each = started[SLOW_SUCCESS]
    status = wait_for_outcome(
        paynow, each.init.poll_url, started_at=each.started_at, after=30, deadline=75
    )
    assert status.status is Status.PAID


def test_cancelled_number_is_cancelled(paynow: Paynow, started: dict[str, Started]) -> None:
    each = started[CANCELLED]
    status = wait_for_outcome(
        paynow, each.init.poll_url, started_at=each.started_at, after=30, deadline=75
    )
    assert status.status is Status.CANCELLED
    assert not status.paid


@pytest.mark.parametrize("method", WALLETS, ids=str)
def test_insufficient_balance_is_refused_at_once(
    paynow: Paynow, auth_email: str, method: Method
) -> None:
    payment = new_payment(paynow, auth_email)
    with pytest.raises(PaynowApiError, match=r"(?i)insufficient balance"):
        send_or_skip(paynow, payment, INSUFFICIENT_BALANCE, method)


def test_trace_finds_an_express_checkout(paynow: Paynow, started: dict[str, Started]) -> None:
    each = started[SUCCESS]
    assert each.init.merchant_trace is not None
    status = paynow.trace(each.init.merchant_trace)
    assert status is not None
    assert status.reference == each.payment.reference
    assert status.poll_url == each.init.poll_url
    assert status.status in {Status.SENT, Status.PAID}


def test_trace_of_an_unknown_trace_is_none(paynow: Paynow) -> None:
    assert paynow.trace(uuid.uuid4().hex) is None


def test_test_mode_refuses_innbucks(paynow: Paynow, auth_email: str) -> None:
    # Paynow doesn't allow InnBucks for integrations in test mode, so this pins that refusal;
    # the InnBucks reply itself is covered by fixtures built from Paynow's docs.
    payment = new_payment(paynow, auth_email)
    with pytest.raises(PaynowApiError, match="test mode"):
        paynow.send_mobile(payment, "0771234567", Method.INNBUCKS)


def test_omari_sends_an_otp_and_refuses_a_wrong_code(paynow: Paynow, auth_email: str) -> None:
    # Skips until O'mari is enabled on the test integration; Paynow publishes no O'mari test
    # numbers, so this checks the OTP step's shape and that a wrong code is refused.
    payment = new_payment(paynow, auth_email)
    init = send_or_skip(paynow, payment, "0781234567", Method.OMARI)
    assert init.omari is not None
    assert init.omari.otp_reference
    assert urlsplit(init.omari.otp_url).hostname == "www.paynow.co.zw"
    with pytest.raises(PaynowApiError):
        paynow.submit_otp(init, "000000")
