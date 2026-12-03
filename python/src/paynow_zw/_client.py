"""Paynow, the synchronous client, on httpx.Client."""

import time
from collections.abc import Iterable
from types import TracebackType
from typing import Self

import httpx

from paynow_zw import _base, _core
from paynow_zw.enums import Method
from paynow_zw.models import InitResponse, Payment, StatusResponse

_sleep = time.sleep


class Paynow(_base.ClientBase):
    """The Paynow client.

    It never resends a payment and never polls in a loop. Use it as a context manager, or
    call ``close()``, to release the HTTP connections it opened. For asyncio, use
    ``AsyncPaynow``, which has the same methods.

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
        super().__init__(
            integration_id,
            integration_key,
            result_url=result_url,
            return_url=return_url,
            allowed_poll_hosts=allowed_poll_hosts,
        )
        self._owns_http = http_client is None
        if http_client is None:
            self._timeout = _base.own_timeout(timeout)
            http_client = httpx.Client(timeout=self._timeout)
        else:
            self._timeout = _base.callers_timeout(timeout, http_client.timeout)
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
        integration_id, integration_key, result_url, return_url = _base.env_settings()
        return cls(
            integration_id,
            integration_key,
            result_url=result_url,
            return_url=return_url,
            timeout=timeout,
            http_client=http_client,
            allowed_poll_hosts=allowed_poll_hosts,
        )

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

    def send(self, payment: Payment, *, tokenize: bool = False) -> InitResponse:
        """Start a web checkout: Paynow returns a page to send the customer to.

        Args:
            payment: The payment to start.
            tokenize: Ask Paynow for a token of the customer's card, returned in the status
                update, to charge later with ``send_token()``. Paynow must approve
                tokenising for your merchant account first. Not yet tested against Paynow.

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
            def checkout(payment):
                init = paynow.send(payment)
                save_poll_url(payment.reference, init.poll_url)
                return redirect(init.redirect_url)
            ```
        """
        request = _core.build_web_request(payment, self._config, tokenize=tokenize)
        body = self._post(request, action="starting the payment")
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

        Supports EcoCash, OneMoney, InnBucks and O'mari. For InnBucks, show the customer
        ``init.innbucks``: the code, a QR code of it, or its deep link, before it expires.
        Paynow refuses InnBucks while an integration is in test mode. For O'mari, show
        ``init.omari.otp_reference`` and pass the customer's SMS code to ``submit_otp()``.
        A merchant trace is generated unless you pass one; store it with the payment.

        Args:
            payment: The payment to start. It must have an auth email.
            phone: The customer's mobile number: 07XXXXXXXX, 2637XXXXXXXX or +2637XXXXXXXX.
            method: ``Method.ECOCASH``, ``ONEMONEY``, ``INNBUCKS`` or ``OMARI``.
            merchant_trace: Your unique ID for this attempt, up to 32 characters.

        Returns:
            The instructions, InnBucks code or O'mari OTP reference to show the customer,
            the poll URL and the merchant trace.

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
        trace = _base.merchant_trace_or_new(merchant_trace)
        request = _core.build_express_request(
            payment, phone, method, self._config, merchant_trace=trace
        )
        body = self._post(request, action="starting the payment", merchant_trace=trace)
        return _core.parse_express_reply(
            body, self._config.integration_key, merchant_trace=trace, method=method
        )

    def poll(self, poll_url: str) -> StatusResponse:
        """Ask Paynow for a payment's current status, once.

        Paynow asks merchants to poll only to confirm an important status update, such as a
        paid one, or before deleting an old transaction. Connection errors and 5xx replies
        are retried up to three times.

        Args:
            poll_url: The poll URL Paynow gave when the payment started or in a status update.

        Returns:
            The verified status.

        Raises:
            InvalidRequestError: The URL isn't an https URL on Paynow's host. Nothing is sent.
            PaynowApiError: Paynow answered with an error.
            HashMismatchError: Paynow's reply failed verification.
            UnexpectedResponseError: Paynow's reply wasn't a Paynow status message.
            TransportError: The request timed out or failed after retries.

        Example:
            ```python
            status = paynow.poll(stored.poll_url)
            if status.paid and status.amount == order.total:
                fulfil(order)
            ```
        """
        url = _core.check_poll_url(poll_url, self._allowed_poll_hosts)
        body = self._post(
            _core.Request(url, ()), action="polling the payment", retries=_base.READ_RETRIES
        )
        return _core.parse_status(body, self._config.integration_key)

    def send_token(
        self,
        payment: Payment,
        token: str,
        method: Method,
        *,
        merchant_trace: str | None = None,
    ) -> InitResponse:
        """Charge a saved Visa/Mastercard or Zimswitch card token.

        Not yet tested against Paynow: built from Paynow's docs.

        The token comes from a web checkout sent with ``tokenize=True``. Paynow must approve
        tokenising for your merchant account first. A merchant trace is generated unless you
        pass one; store it with the payment.

        Args:
            payment: The payment to charge. It must have an auth email.
            token: The card token from ``StatusResponse.token``.
            method: ``Method.VISA_MASTERCARD`` or ``Method.ZIMSWITCH``.
            merchant_trace: Your unique ID for this attempt, up to 32 characters.

        Returns:
            The poll URL and the merchant trace.

        Raises:
            InvalidRequestError: The payment, token, method or merchant trace is invalid.
            PaynowApiError: Paynow refused the payment.
            HashMismatchError: Paynow's reply failed verification.
            UnexpectedResponseError: Paynow's reply wasn't a Paynow message.
            TransportError: The request timed out or failed; it carries the merchant trace.
                Don't charge the token again: call ``trace()`` with that trace first.

        Example:
            ```python
            init = paynow.send_token(payment, saved_card.token, Method.VISA_MASTERCARD)
            ```
        """
        trace = _base.merchant_trace_or_new(merchant_trace)
        request = _core.build_token_request(
            payment, token, method, self._config, merchant_trace=trace
        )
        body = self._post(request, action="starting the payment", merchant_trace=trace)
        return _core.parse_express_reply(
            body, self._config.integration_key, merchant_trace=trace, method=method
        )

    def submit_otp(self, init: InitResponse | str, otp: str) -> StatusResponse:
        """Finish an O'mari payment with the one-time code Paynow texted the customer.

        Not yet tested against Paynow: built from Paynow's docs.

        Sent once and never retried: Paynow cancels the payment after five wrong codes.

        Args:
            init: The InitResponse from ``send_mobile()``, or its ``omari.otp_url`` if you
                stored that and the code arrived in a later request.
            otp: The code the customer received by SMS.

        Returns:
            The payment's verified status.

        Raises:
            InvalidRequestError: The payment isn't an O'mari payment, the OTP URL isn't
                Paynow's, or the code is empty. Nothing is sent.
            PaynowApiError: Paynow refused the code, for example because it's wrong.
            HashMismatchError: Paynow's reply failed verification.
            UnexpectedResponseError: Paynow's reply wasn't a Paynow status message.
            TransportError: The request timed out or failed. Poll before asking the
                customer for the code again.

        Example:
            ```python
            init = paynow.send_mobile(payment, "0781234567", Method.OMARI)
            status = paynow.submit_otp(init, otp=code_from_customer)
            ```
        """
        request = _core.build_otp_request(
            _base.otp_url_of(init), otp, self._config, self._allowed_poll_hosts
        )
        body = self._post(request, action="sending the O'mari code")
        return _core.parse_status(body, self._config.integration_key)

    def trace(self, merchant_trace: str) -> StatusResponse | None:
        """Find an express checkout by its merchant trace, once.

        Use it after ``send_mobile()`` raised TransportError, to learn whether Paynow created
        the payment before deciding to send it again. Paynow finds express checkouts only: a
        web checkout isn't found by its trace. Connection errors and 5xx replies are retried
        up to three times.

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
            request,
            action="tracing the payment",
            merchant_trace=merchant_trace,
            retries=_base.READ_RETRIES,
        )
        return _core.parse_trace_reply(body, self._config.integration_key)

    def _post(
        self,
        request: _core.Request,
        *,
        action: str,
        merchant_trace: str | None = None,
        retries: int = 0,
    ) -> bytes:
        """POST a request and return the reply body.

        Retries up to ``retries`` times, with backoff, on connection errors and 5xx replies.
        Only reads (poll and trace) pass retries; starting a payment is never retried.
        """
        attempt = 0
        while True:
            try:
                response = self._http.post(
                    request.url,
                    content=request.body.encode("ascii"),
                    headers=_base.HEADERS,
                    timeout=self._timeout,
                    follow_redirects=False,  # a redirect could lead off Paynow's host
                )
            except httpx.TransportError as exc:
                if attempt < retries and isinstance(exc, _base.RETRYABLE):
                    attempt += 1
                    _sleep(_base.retry_delay(attempt))
                    continue
                raise _base.transport_error(exc, action, merchant_trace) from exc
            if response.is_server_error and attempt < retries:
                attempt += 1
                _sleep(_base.retry_delay(attempt))
                continue
            return _base.reply_body(response, action)
