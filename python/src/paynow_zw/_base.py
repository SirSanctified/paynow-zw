"""What Paynow and AsyncPaynow share: configuration, payments, status updates, retry policy.

The two clients differ only in how they send a request; everything here runs the same way
for both.
"""

import os
import uuid
from collections.abc import Iterable, Mapping
from importlib.metadata import version

import httpx

from paynow_zw import _core
from paynow_zw.errors import InvalidRequestError, TransportError, UnexpectedResponseError
from paynow_zw.models import InitResponse, Payment, StatusResponse

DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
READ_RETRIES = 3
BACKOFF_SECONDS = 0.5
# Errors where the request can't have reached Paynow, or the connection broke: safe to retry
# for reads. A read timeout isn't retried, because each attempt can take 30 seconds.
RETRYABLE = (httpx.NetworkError, httpx.ConnectTimeout, httpx.RemoteProtocolError)
HEADERS = {
    "Content-Type": "application/x-www-form-urlencoded",
    "User-Agent": f"paynow-zw/{version('paynow-zw')}",
}
ENV_ID = "PAYNOW_INTEGRATION_ID"
ENV_KEY = "PAYNOW_INTEGRATION_KEY"


class ClientBase:
    """The parts of a client that never touch the network."""

    def __init__(
        self,
        integration_id: str,
        integration_key: str,
        *,
        result_url: str | None,
        return_url: str | None,
        allowed_poll_hosts: Iterable[str],
    ) -> None:
        """Check and keep the integration details.

        Raises:
            InvalidRequestError: The integration ID or key is empty.
        """
        if not integration_id or not integration_key:
            raise InvalidRequestError("integration_id and integration_key are required")
        self._config = _core.Config(integration_id, integration_key, result_url, return_url)
        self._allowed_poll_hosts = tuple(allowed_poll_hosts)

    def __repr__(self) -> str:
        """Show the integration ID, never the key."""
        return f"{type(self).__name__}(integration_id={self._config.integration_id!r})"

    def create_payment(
        self,
        reference: str,
        *,
        auth_email: str | None = None,
        return_url: str | None = None,
        result_url: str | None = None,
    ) -> Payment:
        """Start a payment.

        Args:
            reference: Your unique reference for the payment, such as an invoice number.
            auth_email: The customer's email. Express checkout requires it; in test mode it
                must be a login email of your Paynow account.
            return_url: Overrides the client's return URL for this payment.
            result_url: Overrides the client's result URL for this payment.

        Returns:
            A payment with no items yet.

        Raises:
            InvalidRequestError: The reference is empty.

        Example:
            ```python
            payment = paynow.create_payment("BK-1042", auth_email="tendai@example.com")
            payment.add("Room 4B deposit", Decimal("150.00"))
            ```
        """
        return Payment(
            reference, auth_email=auth_email, return_url=return_url, result_url=result_url
        )

    def parse_status_update(self, message: bytes | str | Mapping[str, str]) -> StatusResponse:
        """Verify and parse a status update Paynow posted to your result URL.

        It needs no network, so it isn't awaited, even on AsyncPaynow. Pass the raw request
        body where you can: the hash depends on field order, which a framework's parsed form
        may not keep. Paynow resends an update up to ten times while your handler fails, so
        handle it idempotently.

        Args:
            message: The raw body as bytes or str, or an ordered mapping of its fields.

        Returns:
            The verified status.

        Raises:
            HashMismatchError: The update failed verification: treat it as forged.
            PaynowApiError: The message is an error, not a status update.
            UnexpectedResponseError: The message isn't a Paynow status update.

        Example:
            ```python
            update = paynow.parse_status_update(request.body)
            if update.paid:
                confirm_payment.delay(update.reference)
            ```
        """
        return _core.parse_status(message, self._config.integration_key)


def env_settings() -> tuple[str, str, str | None, str | None]:
    """Read the integration ID, key, result URL and return URL from the environment.

    Raises:
        InvalidRequestError: The ID or key isn't set.
    """
    missing = [name for name in (ENV_ID, ENV_KEY) if not os.environ.get(name)]
    if missing:
        raise InvalidRequestError(f"set {' and '.join(missing)} in the environment")
    return (
        os.environ[ENV_ID],
        os.environ[ENV_KEY],
        os.environ.get("PAYNOW_RESULT_URL") or None,
        os.environ.get("PAYNOW_RETURN_URL") or None,
    )


def own_timeout(timeout: httpx.Timeout | float | None) -> httpx.Timeout:
    """The timeout for an HTTP client the Paynow client creates itself."""
    return httpx.Timeout(DEFAULT_TIMEOUT if timeout is None else timeout)


def callers_timeout(
    timeout: httpx.Timeout | float | None, client_timeout: httpx.Timeout
) -> httpx.Timeout:
    """The timeout for a caller's HTTP client: theirs, unless one was passed explicitly."""
    return client_timeout if timeout is None else httpx.Timeout(timeout)


def merchant_trace_or_new(merchant_trace: str | None) -> str:
    """The caller's merchant trace, or a new one of exactly 32 characters."""
    return merchant_trace if merchant_trace is not None else uuid.uuid4().hex


def retry_delay(attempt: int) -> float:
    """Seconds to wait before retry number `attempt` (1, 2, 3): 0.5, 1 and 2."""
    return float(BACKOFF_SECONDS * 2 ** (attempt - 1))


def transport_error(
    error: httpx.TransportError, action: str, merchant_trace: str | None
) -> TransportError:
    """Turn an httpx failure into paynow-zw's TransportError."""
    problem = (
        "timed out" if isinstance(error, httpx.TimeoutException) else "couldn't reach Paynow while"
    )
    return TransportError(f"{problem} {action}", merchant_trace=merchant_trace)


def reply_body(response: httpx.Response, action: str) -> bytes:
    """Return the body of a 200 reply.

    Raises:
        UnexpectedResponseError: Paynow answered with any other HTTP status.
    """
    if response.status_code != httpx.codes.OK:
        raise UnexpectedResponseError(f"Paynow answered HTTP {response.status_code} while {action}")
    return response.content


def otp_url_of(init: InitResponse | str) -> str:
    """The O'mari OTP URL from an InitResponse, or the URL itself if one was passed.

    Raises:
        InvalidRequestError: The InitResponse isn't from an O'mari payment.
    """
    if isinstance(init, str):
        return init
    if init.omari is None:
        raise InvalidRequestError("submit_otp() is for O'mari payments; this one has no OTP")
    return init.omari.otp_url
