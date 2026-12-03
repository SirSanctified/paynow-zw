"""AsyncPaynow against Paynow test mode: web checkout, then an EcoCash payment to Paid."""

import anyio
import pytest
from live_helpers import PENDING, unique

from paynow_zw import AsyncPaynow, Method, Status

pytestmark = [pytest.mark.live, pytest.mark.anyio]


async def test_async_web_checkout(async_paynow: AsyncPaynow) -> None:
    reference = unique("ASYNC WEB")
    init = await async_paynow.send(async_paynow.create_payment(reference).add("Item", "1.00"))
    status = await async_paynow.poll(init.poll_url)
    assert status.status is Status.CREATED
    assert status.reference == reference


async def test_async_ecocash_is_traced_then_paid(
    async_paynow: AsyncPaynow, auth_email: str
) -> None:
    payment = async_paynow.create_payment(unique("ASYNC"), auth_email=auth_email).add(
        "Item", "1.00"
    )
    init = await async_paynow.send_mobile(payment, "0771111111", Method.ECOCASH)

    assert init.merchant_trace is not None
    traced = await async_paynow.trace(init.merchant_trace)
    assert traced is not None
    assert traced.reference == payment.reference

    with anyio.fail_after(30):
        await anyio.sleep(5)
        status = await async_paynow.poll(init.poll_url)
        while status.status in PENDING:
            await anyio.sleep(5)
            status = await async_paynow.poll(init.poll_url)
    assert status.status is Status.PAID
