"""Typed, tested Python client for Paynow Zimbabwe (unofficial).

Example:
    ```python
    from decimal import Decimal

    from paynow_zw import Method, Paynow

    paynow = Paynow.from_env()
    payment = paynow.create_payment("INV-1001", auth_email="you@example.com")
    payment.add("Test item", Decimal("1.00"))
    init = paynow.send_mobile(payment, "0771111111", Method.ECOCASH)
    ```
"""

from importlib.metadata import version

from paynow_zw._async_client import AsyncPaynow
from paynow_zw._client import Paynow
from paynow_zw.enums import Method, Status
from paynow_zw.errors import (
    HashMismatchError,
    InvalidRequestError,
    PaynowApiError,
    PaynowError,
    TransportError,
    UnexpectedResponseError,
)
from paynow_zw.models import (
    InitResponse,
    InnBucksCode,
    LineItem,
    OmariOtp,
    Payment,
    StatusResponse,
)

__version__: str = version("paynow-zw")

__all__ = [
    "AsyncPaynow",
    "HashMismatchError",
    "InitResponse",
    "InnBucksCode",
    "InvalidRequestError",
    "LineItem",
    "Method",
    "OmariOtp",
    "Payment",
    "Paynow",
    "PaynowApiError",
    "PaynowError",
    "Status",
    "StatusResponse",
    "TransportError",
    "UnexpectedResponseError",
    "__version__",
]
