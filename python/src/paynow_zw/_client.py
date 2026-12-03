"""Paynow, the synchronous client, on httpx.Client."""

import os
import time
import uuid
from collections.abc import Iterable, Mapping
from importlib.metadata import version
from types import TracebackType
from typing import Self

import httpx

from paynow_zw import _core
from paynow_zw.enums import Method
from paynow_zw.errors import InvalidRequestError, TransportError, UnexpectedResponseError
from paynow_zw.models import InitResponse, Payment, StatusResponse

DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
READ_RETRIES = 3
_BACKOFF_SECONDS = 0.5
# Errors where the request can't have reached Paynow, or the connection broke: safe to retry
# for reads. A read timeout isn't retried, because each attempt can take 30 seconds.
_RETRYABLE = (httpx.NetworkError, httpx.ConnectTimeout, httpx.RemoteProtocolError)
_sleep = time.sleep
_HEADERS = {
    "Content-Type": "application/x-www-form-urlencoded",
    "User-Agent": f"paynow-zw/{version('paynow-zw')}",
}


class Paynow:
    """The Paynow client.

    It never resends a payment and never polls in a loop. Use it as a context manager, or
    call ``close()``, to release the HTTP connections it opened.

    Args:
        integration_id: Your Paynow integration ID.
        integration_key: Your Paynow integration key. It never appears in repr(), logs or
            exceptions.
        result_url: Where Paynow posts status updates. Can be set per payment instead.
        return_url: Where Paynow sends the customer after a web checkout. Can be set per
            payment instead.
        timeout: Request timeouts. Defaults to 5 seconds to connect and 30 seconds for each
            read or write. With ``http_client`` and no ``timeout``, that client's own
            timeouts apply.
        http_client: An httpx.Client to send requests with, for proxies or custom CA bundles.
            You own it: closing the Paynow client leaves it open.
        allowed_poll_hosts: The hosts ``poll()`` accepts. Change it only in tests.

    Example:
        ```python
        paynow = Paynow(
            "12345",
            "your-integration-key",
            result_url="https://roomio.example/payments/paynow/result",
            return_url="https://roomio.example/bookings/return",
        )
        ```
    """

    def __init__(
        self,
        integration_id: str,
        integration_key: str,
        *,
        result_url: str | None = None,
        return_url: str | None = None,
        timeout: httpx.Timeout | float | None = None,
        http_client: httpx.Client | None = None,
        allowed_poll_hosts: Iterable[str] = (_core.PAYNOW_HOST,),
    ) -> None:
        """Create a client.

        Raises:
            InvalidRequestError: The integration ID or key is empty.
        """
        if not integration_id or not integration_key:
            raise InvalidRequestError("integration_id and integration_key are required")
        self._config = _core.Config(integration_id, integration_key, result_url, return_url)
        self._allowed_poll_hosts = tuple(allowed_poll_hosts)
        self._owns_http = http_client is None
        if http_client is None:
            self._timeout = httpx.Timeout(DEFAULT_TIMEOUT if timeout is None else timeout)
            http_client = httpx.Client(timeout=self._timeout)
        else:
            self._timeout = http_client.timeout if timeout is None else httpx.Timeout(timeout)
        self._http = http_client

    @classmethod
    def from_env(
        cls,
        *,
        timeout: httpx.Timeout | float | None = None,
        http_client: httpx.Client | None = None,
        allowed_poll_hosts: Iterable[str] = (_core.PAYNOW_HOST,),
    ) -> Self:
        """Create a client from environment variables.

        Reads ``PAYNOW_INTEGRATION_ID`` and ``PAYNOW_INTEGRATION_KEY``, which are required, and
        ``PAYNOW_RESULT_URL`` and ``PAYNOW_RETURN_URL``, which are optional.

        Args:
            timeout: As for the constructor.
            http_client: As for the constructor.
            allowed_poll_hosts: As for the constructor.

        Returns:
            A configured client.

        Raises:
            InvalidRequestError: A required variable isn't set.

        Example:
            ```python
            paynow = Paynow.from_env()
            ```
        """
        missing = [
            name
            for name in ("PAYNOW_INTEGRATION_ID", "PAYNOW_INTEGRATION_KEY")
            if not os.environ.get(name)
        ]
        if missing:
            raise InvalidRequestError(f"set {' and '.join(missing)} in the environment")
        return cls(
            os.environ["PAYNOW_INTEGRATION_ID"],
            os.environ["PAYNOW_INTEGRATION_KEY"],
            result_url=os.environ.get("PAYNOW_RESULT_URL") or None,
            return_url=os.environ.get("PAYNOW_RETURN_URL") or None,
            timeout=timeout,
            http_client=http_client,
            allowed_poll_hosts=allowed_poll_hosts,
        )

    def __repr__(self) -> str:
        """Show the integration ID, never the key."""
        return f"Paynow(integration_id={self._config.integration_id!r})"

    def __enter__(self) -> Self:
        """Return the client, to close it on leaving the block."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the client."""
        self.close()

    def close(self) -> None:
        """Close the HTTP connections this client opened; a client you passed in stays open."""
        if self._owns_http:
            self._http.close()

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

    def send(self, payment: Payment) -> InitResponse:
        """Start a web checkout: Paynow returns a page to send the customer to.

        Args:
            payment: The payment to start.

        Returns:
            The redirect URL to send the customer to, and the poll URL to store.

        Raises:
            InvalidRequestError: The payment has no items, or no result or return URL is set.
            PaynowApiError: Paynow refused the payment.
            HashMismatchError: Paynow's reply failed verification.
            UnexpectedResponseError: Paynow's reply wasn't a Paynow message.
            TransportError: The request timed out or failed. Don't resend the payment until
                you know whether Paynow created it.

        Example:
            ```python
            init = paynow.send(payment)
            save_poll_url(payment.reference, init.poll_url)
            return redirect(init.redirect_url)
            ```
        """
        request = _core.build_web_request(payment, self._config)
        body = self._post(request.url, request.body, action="starting the payment")
        return _core.parse_web_reply(body, self._config.integration_key)

    def send_mobile(
        self,
        payment: Payment,
        phone: str,
        method: Method,
        *,
        merchant_trace: str | None = None,
    ) -> InitResponse:
        """Start an express checkout: the customer approves the payment on their phone.

        Supports EcoCash and OneMoney. A merchant trace is generated unless you pass one;
        store it with the payment.

        Args:
            payment: The payment to start. It must have an auth email.
            phone: The customer's mobile number: 07XXXXXXXX, 2637XXXXXXXX or +2637XXXXXXXX.
            method: ``Method.ECOCASH`` or ``Method.ONEMONEY``.
            merchant_trace: Your unique ID for this attempt, up to 32 characters.

        Returns:
            The instructions to show the customer, the poll URL and the merchant trace.

        Raises:
            InvalidRequestError: The payment, phone number, method or merchant trace is invalid.
            PaynowApiError: Paynow refused the payment.
            HashMismatchError: Paynow's reply failed verification.
            UnexpectedResponseError: Paynow's reply wasn't a Paynow message.
            TransportError: The request timed out or failed; it carries the merchant trace.
                Don't resend the payment: call ``trace()`` with that trace to find out whether
                Paynow created it.

        Example:
            ```python
            init = paynow.send_mobile(payment, "0771111111", Method.ECOCASH)
            show_customer(init.instructions)
            ```
        """
        trace = merchant_trace if merchant_trace is not None else uuid.uuid4().hex
        request = _core.build_express_request(
            payment, phone, method, self._config, merchant_trace=trace
        )
        body = self._post(
            request.url, request.body, action="starting the payment", merchant_trace=trace
        )
        return _core.parse_express_reply(body, self._config.integration_key, merchant_trace=trace)

    def poll(self, poll_url: str) -> StatusResponse:
        """Ask Paynow for a payment's current status, once.

        Paynow asks merchants to poll only to confirm an important status update, such as a
        paid one, or before deleting an old transaction.

        Args:
            poll_url: The poll URL Paynow gave when the payment started or in a status update.

        Returns:
            The verified status.

        Raises:
            InvalidRequestError: The URL isn't an https URL on Paynow's host. Nothing is sent.
            PaynowApiError: Paynow answered with an error.
            HashMismatchError: Paynow's reply failed verification.
            UnexpectedResponseError: Paynow's reply wasn't a Paynow status message.
            TransportError: The request timed out or failed.

        Example:
            ```python
            status = paynow.poll(stored.poll_url)
            if status.paid and status.amount == order.total:
                fulfil(order)
            ```
        """
        url = _core.check_poll_url(poll_url, self._allowed_poll_hosts)
        body = self._post(url, "", action="polling the payment", retries=READ_RETRIES)
        return _core.parse_status(body, self._config.integration_key)

    def trace(self, merchant_trace: str) -> StatusResponse | None:
        """Find an express checkout by its merchant trace, once.

        Use it after ``send_mobile()`` raised TransportError, to learn whether Paynow created
        the payment before deciding to send it again. Paynow finds express checkouts only: a
        web checkout isn't found by its trace.

        Args:
            merchant_trace: The trace sent with the payment, from ``InitResponse.merchant_trace``
                or ``TransportError.merchant_trace``.

        Returns:
            The payment's verified status, or None if Paynow has no payment with that trace.

        Raises:
            InvalidRequestError: The trace is empty or longer than 32 characters.
            PaynowApiError: Paynow answered with an error.
            HashMismatchError: Paynow's reply failed verification.
            UnexpectedResponseError: Paynow's reply wasn't a Paynow message.
            TransportError: The request timed out or failed after retries.

        Example:
            ```python
            try:
                init = paynow.send_mobile(payment, phone, Method.ECOCASH)
            except TransportError as exc:
                status = paynow.trace(exc.merchant_trace)
                if status is None:
                    ...  # Paynow never created it: safe to send again
            ```
        """
        request = _core.build_trace_request(merchant_trace, self._config)
        body = self._post(
            request.url,
            request.body,
            action="tracing the payment",
            merchant_trace=merchant_trace,
            retries=READ_RETRIES,
        )
        return _core.parse_trace_reply(body, self._config.integration_key)

    def parse_status_update(self, message: bytes | str | Mapping[str, str]) -> StatusResponse:
        """Verify and parse a status update Paynow posted to your result URL.

        Pass the raw request body where you can: the hash depends on field order, which a
        framework's parsed form may not keep. Paynow resends an update up to ten times while
        your handler fails, so handle it idempotently.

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

    def _post(
        self,
        url: str,
        body: str,
        *,
        action: str,
        merchant_trace: str | None = None,
        retries: int = 0,
    ) -> bytes:
        """POST a form body and return the reply body.

        Retries up to ``retries`` times, with backoff, on connection errors and 5xx replies.
        Only reads (poll and trace) pass retries; starting a payment is never retried.
        """
        attempt = 0
        while True:
            try:
                response = self._http.post(
                    url,
                    content=body.encode("ascii"),
                    headers=_HEADERS,
                    timeout=self._timeout,
                    follow_redirects=False,  # a redirect could lead off Paynow's host
                )
            except httpx.TransportError as exc:
                if attempt < retries and isinstance(exc, _RETRYABLE):
                    attempt += 1
                    _sleep(_BACKOFF_SECONDS * 2 ** (attempt - 1))
                    continue
                problem = (
                    "timed out"
                    if isinstance(exc, httpx.TimeoutException)
                    else ("couldn't reach Paynow while")
                )
                raise TransportError(f"{problem} {action}", merchant_trace=merchant_trace) from exc
            if response.is_server_error and attempt < retries:
                attempt += 1
                _sleep(_BACKOFF_SECONDS * 2 ** (attempt - 1))
                continue
            if response.status_code != httpx.codes.OK:
                raise UnexpectedResponseError(
                    f"Paynow answered HTTP {response.status_code} while {action}"
                )
            return response.content
