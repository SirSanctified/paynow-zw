"""Helpers for live tests: unique references, and waiting for a payment's outcome."""

import time
import uuid

from paynow_zw import Paynow, Status, StatusResponse

PENDING = {Status.CREATED, Status.SENT}


def unique(reference: str) -> str:
    return f"{reference} {uuid.uuid4().hex[:8]}"


def wait_for_outcome(
    paynow: Paynow, poll_url: str, *, after: float, deadline: float
) -> StatusResponse:
    """Poll once after Paynow's stated delay, then every 5 s while pending, up to the deadline."""
    started = time.monotonic()
    time.sleep(after)
    status = paynow.poll(poll_url)
    while status.status in PENDING and time.monotonic() - started < deadline:
        time.sleep(5)
        status = paynow.poll(poll_url)
    return status
