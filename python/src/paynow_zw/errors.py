"""The exception tree, rooted at PaynowError.

```text
PaynowError
├── InvalidRequestError      caught before sending: bad amount, phone or URL, no auth_email
├── PaynowApiError           Paynow replied status=Error; .message holds Paynow's words
├── HashMismatchError        a message failed verification; treat it as forged
├── UnexpectedResponseError  the reply wasn't a Paynow message (HTML error page, missing fields)
└── TransportError           timeout or connection failure; carries merchant_trace
```

A float amount raises the built-in TypeError instead, because it's a programming error rather
than a bad request.
"""

__all__ = [
    "HashMismatchError",
    "InvalidRequestError",
    "PaynowApiError",
    "PaynowError",
    "TransportError",
    "UnexpectedResponseError",
]


class PaynowError(Exception):
    """Base class for every error paynow-zw raises.

    Example:
        ```python
        try:
            init = paynow.send(payment)
        except PaynowError as exc:
            log.warning("Paynow payment failed: %s", exc)
        ```
    """


class InvalidRequestError(PaynowError, ValueError):
    """The request was refused before anything was sent to Paynow.

    Raised for a zero, negative or over-precise amount, a payment with no items, an express
    checkout without an auth email, a phone number paynow-zw can't read, a missing result or
    return URL, or a poll URL that isn't Paynow's. It's also a ValueError.

    Example:
        ```python
        payment.add("Deposit", "10.005")  # raises InvalidRequestError: at most two decimals
        ```
    """


class PaynowApiError(PaynowError):
    """Paynow answered with status=Error.

    Error replies carry no hash, so they're never treated as success.

    Attributes:
        message: Paynow's error message, as Paynow sent it.

    Example:
        ```python
        try:
            paynow.send_mobile(payment, "0771111111", Method.ECOCASH)
        except PaynowApiError as exc:
            show_customer(exc.message)
        ```
    """

    def __init__(self, message: str) -> None:
        """Create the error from Paynow's message."""
        super().__init__(message)
        self.message = message


class HashMismatchError(PaynowError):
    """A message from Paynow failed hash verification: treat it as forged.

    In a result-URL handler, answer 400 and change nothing.

    Example:
        ```python
        def paynow_result(request):
            try:
                update = paynow.parse_status_update(request.body)
            except HashMismatchError:
                return HttpResponseBadRequest()
            record_update(update)
            return HttpResponse("OK")
        ```
    """


class UnexpectedResponseError(PaynowError):
    """The reply wasn't a Paynow message.

    Raised for an HTTP error status, an HTML error page, a body that isn't form-encoded, or a
    message with missing, repeated or malformed fields.

    Example:
        ```python
        try:
            status = paynow.poll(poll_url)
        except UnexpectedResponseError:
            retry_later()
        ```
    """


class TransportError(PaynowError):
    """The request timed out or the connection failed.

    After a timeout while starting a payment, Paynow may or may not have created it, so it is
    never resent automatically. For an express checkout, call ``Paynow.trace()`` with
    ``merchant_trace`` to find out. ``poll()`` and ``trace()`` retry connection errors and
    5xx replies up to three times before raising this.

    Attributes:
        merchant_trace: The merchant trace sent with the request, if any, for finding the
            payment later.

    Example:
        ```python
        try:
            init = paynow.send_mobile(payment, phone, Method.ECOCASH)
        except TransportError as exc:
            status = paynow.trace(exc.merchant_trace)
        ```
    """

    def __init__(self, message: str, *, merchant_trace: str | None = None) -> None:
        """Create the error, keeping the merchant trace that was sent."""
        super().__init__(message)
        self.merchant_trace = merchant_trace
