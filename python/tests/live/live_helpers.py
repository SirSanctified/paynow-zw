"""Helpers for live tests: unique references, and waiting for a payment's outcome."""

import os
import time
import uuid

import pytest

from paynow_zw import Paynow, Status, StatusResponse

PENDING = {Status.CREATED, Status.SENT}


def required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.fail(f"live tests need {name}; see docs/testing.md", pytrace=False)
    return value


def unique(reference: str) -> str:
    return f"{reference} {uuid.uuid4().hex[:8]}"


def wait_for_outcome(
    paynow: Paynow, poll_url: str, *, started_at: float, after: float, deadline: float
) -> StatusResponse:
    """Poll once `after` seconds from the start, then every 5 s while pending, until `deadline`.

    Times are seconds since `started_at`, a time.monotonic() reading taken when the payment
    was sent. Test mode is slower than Paynow's docs say: about 10 s for the "5 s" number and
    about 40 s for the "30 s" ones.
    """
    time.sleep(max(0.0, started_at + after - time.monotonic()))
    status = paynow.poll(poll_url)
    while status.status in PENDING and time.monotonic() - started_at < deadline:
        time.sleep(5)
        status = paynow.poll(poll_url)
    return status
