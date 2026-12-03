from decimal import Decimal
from urllib.parse import urlsplit

import pytest
from live_helpers import unique

from paynow_zw import Paynow, Status

pytestmark = pytest.mark.live


def test_web_checkout_round_trip(paynow: Paynow) -> None:
    reference = unique("BK 1042 & co/5")
    payment = paynow.create_payment(reference).add("Live item", "1.10").add("Second", "2.20")

    init = paynow.send(payment)

    assert urlsplit(init.redirect_url or "").hostname == "www.paynow.co.zw"
    assert urlsplit(init.poll_url).hostname == "www.paynow.co.zw"

    status = paynow.poll(init.poll_url)
    assert status.status is Status.CREATED
    assert not status.paid
    assert status.reference == reference  # spaces, & and / survive the round trip
    assert status.amount == Decimal("3.30")
    assert status.poll_url == init.poll_url
