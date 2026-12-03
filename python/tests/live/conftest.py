"""Shared set-up for live tests against Paynow test mode.

Run them with `uv run --env-file .env pytest -m live`; docs/testing.md lists the variables. They
read only PAYNOW_TEST_* variables, so a live integration's keys can never be used by accident.
"""

import os
from collections.abc import AsyncIterator, Iterator

import pytest

from paynow_zw import AsyncPaynow, Paynow


def required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.fail(f"live tests need {name}; see docs/testing.md", pytrace=False)
    return value


@pytest.fixture(scope="session")
def paynow() -> Iterator[Paynow]:
    with Paynow(
        required_env("PAYNOW_TEST_INTEGRATION_ID"),
        required_env("PAYNOW_TEST_INTEGRATION_KEY"),
        # Paynow can't reach these, so live tests confirm outcomes by polling.
        result_url="https://example.com/paynow/result",
        return_url="https://example.com/return",
    ) as client:
        yield client


@pytest.fixture(scope="session")
def auth_email() -> str:
    """A login email of the test merchant account, which test mode requires."""
    return required_env("PAYNOW_TEST_AUTH_EMAIL")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def async_paynow() -> AsyncIterator[AsyncPaynow]:
    async with AsyncPaynow(
        required_env("PAYNOW_TEST_INTEGRATION_ID"),
        required_env("PAYNOW_TEST_INTEGRATION_KEY"),
        result_url="https://example.com/paynow/result",
        return_url="https://example.com/return",
    ) as client:
        yield client
