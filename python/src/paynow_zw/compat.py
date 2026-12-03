"""Drop-in replacement for the official paynow package's API.

Change one import and keep your code:

```python
# before
from paynow import Paynow

# after
from paynow_zw.compat import Paynow
```

The names, argument order and return values match paynow 1.0.8, with its bugs fixed: status
updates and poll replies are hash-checked, ``process_status_update()`` works, amounts are sent
with exactly two decimals, values are encoded once, poll URLs must be Paynow's, and requests
time out. Supported for the whole 1.x line; new code should use ``paynow_zw.Paynow``.
"""

import warnings
from collections.abc import Callable, Iterable, Mapping
from decimal import Decimal

import httpx

from paynow_zw import _core
from paynow_zw._client import Paynow as _Paynow
from paynow_zw.enums import Method
from paynow_zw.errors import HashMismatchError, InvalidRequestError, PaynowApiError
from paynow_zw.models import InitResponse as _InitResponse
from paynow_zw.models import InnBucksCode, OmariOtp
from paynow_zw.models import Payment as _Payment
from paynow_zw.models import StatusResponse as _StatusResponse

__all__ = ["HashMismatchException", "InitResponse", "Payment", "Paynow", "StatusResponse"]


class HashMismatchException(HashMismatchError):
    """A message from Paynow failed hash verification: treat it as forged.

    The official package's name for ``paynow_zw.HashMismatchError``, of which it's a subclass.

    Example:
        ```python
        def paynow_result(request):
            try:
                update = paynow.process_status_update(request.POST)
            except HashMismatchException:
                return HttpResponseBadRequest()
            record_update(update)
            return HttpResponse("OK")
        ```
    """


class Payment:
    """A payment being built, as in the official package.

    Attributes:
        reference: Your unique reference for the payment.
        auth_email: The customer's email; express checkout requires it.

    Example:
        ```python
        payment = paynow.create_payment("Order 1", "customer@example.com")
        payment.add("Bananas", "2.50")
        ```
    """

    def __init__(self, reference: str, auth_email: str = "") -> None:
        """Start a payment with no items.

        Raises:
            InvalidRequestError: The reference is empty. It's also a ValueError.
        """
        self.reference: str = reference
        self.auth_email: str = auth_email
        self._payment = _Payment(reference, auth_email=auth_email or None)

    def add(self, title: str, amount: Decimal | str | int | float) -> "Payment":
        """Add a line item, and return the payment so calls can be chained.

        A float still works, converted through its shortest repr (1.1 becomes Decimal("1.1")),
        but warns: pass a Decimal or str instead.

        Raises:
            InvalidRequestError: The amount isn't positive or has more than two decimal places.
        """
        if isinstance(amount, float):
            warnings.warn(
                "float amounts are deprecated: pass a Decimal or str, such as '1.10'",
                DeprecationWarning,
                stacklevel=2,
            )
            amount = Decimal(str(amount))
        self._payment.add(title, amount)
        return self

    @property
    def items(self) -> list[tuple[str, Decimal]]:
        """The line items as (title, amount) pairs, in the order they were added."""
        return [(item.title, item.amount) for item in self._payment.items]

    def total(self) -> float:
        """The sum of the line items, as a float like the official package's."""
        return float(self._payment.total)

    def info(self) -> str:
        """The item titles joined with commas; Paynow shows this as additionalinfo."""
        return self._payment.description


class InitResponse:
    """Paynow's answer to starting a payment, as in the official package.

    Unlike the official package, ``error`` holds Paynow's message when ``success`` is False,
    and ``instructions`` holds the USSD instructions (``instruction`` is kept as an alias).

    Attributes:
        success: Whether Paynow accepted the payment.
        status: ``Ok`` or ``Error``, as Paynow sent it.
        error: Paynow's error message, when ``success`` is False.
        has_redirect: Whether there's a page to send the customer to.
        redirect_url: That page, for web checkout.
        poll_url: Where to poll for the payment's status.
        instructions: For EcoCash and OneMoney, text to show the customer.
        instruction: The same text, under the official package's misspelt name.
        merchant_trace: For express checkout, the trace sent with the request.
        innbucks: For InnBucks, the code, expiry and deep link to show the customer.
        omari: For O'mari, the OTP reference to show and where the customer's code goes.
        hash: Whether Paynow's reply carried a hash. Replies with a bad hash raise instead.
        data: Paynow's reply fields by key, as the official package kept them.
    """

    def __init__(self, response: _InitResponse | None = None, *, error: str | None = None) -> None:
        """Wrap a native response, or describe a refused payment with Paynow's message."""
        self.success: bool = response is not None
        self.status: str = "Ok" if response is not None else "Error"
        self.error: str | None = error
        self.redirect_url: str | None = None
        self.poll_url: str | None = None
        self.instructions: str | None = None
        self.merchant_trace: str | None = None
        self.innbucks: InnBucksCode | None = None
        self.omari: OmariOtp | None = None
        self.data: dict[str, str] = {"status": "Error", "error": error or ""}
        if response is not None:
            self.data = dict(response.raw)
            self.redirect_url = response.redirect_url
            self.poll_url = response.poll_url
            self.instructions = response.instructions
            self.merchant_trace = response.merchant_trace
            self.innbucks = response.innbucks
            self.omari = response.omari
        self.has_redirect: bool = self.redirect_url is not None
        self.instruction: str | None = self.instructions
        self.hash: bool = response is not None


class StatusResponse:
    """A verified payment status, as in the official package.

    When Paynow answers with an error instead of a status, ``status`` is ``error``, ``paid``
    is False and ``error`` holds Paynow's message, as the official package returned it.

    Attributes:
        paid: Whether the customer has paid: Paid, Awaiting Delivery or Delivered. (The
            official package counted only Paid.)
        status: The status in lowercase, such as ``paid`` or ``awaiting delivery``.
        amount: The amount, as a float like the official package's.
        reference: Your reference for the payment.
        paynow_reference: Paynow's reference for the payment.
        poll_url: Where to poll for the payment's status.
        hash: The message's hash, which has been verified.
        error: Paynow's error message, when Paynow answered with an error.
    """

    def __init__(
        self, response: _StatusResponse | None = None, *, error: str | None = None
    ) -> None:
        """Wrap a native, verified status, or describe Paynow's error reply."""
        self.error: str | None = error
        self.paid: bool = False
        self.status: str = "error"
        self.amount: float = 0.0
        self.reference: str = ""
        self.paynow_reference: str = ""
        self.poll_url: str = ""
        self.hash: str = ""
        if response is not None:
            self.paid = response.paid
            self.status = response.status.value.lower()
            self.amount = float(response.amount)
            self.reference = response.reference
            self.paynow_reference = response.paynow_reference
            self.poll_url = response.poll_url
            self.hash = next((value for key, value in response.raw if key.lower() == "hash"), "")


class Paynow:
    """The official package's Paynow class, built on paynow-zw.

    Args:
        integration_id: Your Paynow integration ID.
        integration_key: Your Paynow integration key. It never appears in repr().
        return_url: Where Paynow sends the customer after a web checkout.
        result_url: Where Paynow posts status updates.
        timeout: Request timeouts; 5 seconds to connect and 30 for each read by default.
        http_client: An httpx.Client to send requests with.
        allowed_poll_hosts: The hosts ``check_transaction_status()`` accepts.

    Example:
        ```python
        paynow = Paynow(
            "12345",
            "your-integration-key",
            "https://shop.example/return",
            "https://shop.example/paynow/result",
        )
        ```
    """

    def __init__(
        self,
        integration_id: str,
        integration_key: str,
        return_url: str,
        result_url: str,
        *,
        timeout: httpx.Timeout | float | None = None,
        http_client: httpx.Client | None = None,
        allowed_poll_hosts: Iterable[str] = (_core.PAYNOW_HOST,),
    ) -> None:
        """Create a client, with the official package's argument order."""
        self._paynow = _Paynow(
            integration_id,
            integration_key,
            timeout=timeout,
            http_client=http_client,
            allowed_poll_hosts=allowed_poll_hosts,
        )
        self.integration_id: str = integration_id
        self.return_url: str = return_url
        self.result_url: str = result_url

    def __repr__(self) -> str:
        """Show the integration ID, never the key."""
        return f"Paynow(integration_id={self.integration_id!r})"

    def set_result_url(self, url: str) -> None:
        """Set where Paynow posts status updates."""
        self.result_url = url

    def set_return_url(self, url: str) -> None:
        """Set where Paynow sends the customer after a web checkout."""
        self.return_url = url

    def create_payment(self, reference: str, auth_email: str = "") -> Payment:
        """Start a payment.

        Raises:
            InvalidRequestError: The reference is empty. It's also a ValueError.
        """
        return Payment(reference, auth_email)

    def send(self, payment: Payment) -> InitResponse:
        """Start a web checkout.

        Returns:
            The response; when Paynow refuses the payment, ``success`` is False and ``error``
            holds Paynow's message.

        Raises:
            InvalidRequestError: The payment has no items. It's also a ValueError.
            HashMismatchException: Paynow's reply failed verification.
            UnexpectedResponseError: Paynow's reply wasn't a Paynow message.
            TransportError: The request timed out or failed. Don't resend the payment.
        """
        return self._initiate(lambda native: self._paynow.send(native), payment)

    def send_mobile(self, payment: Payment, phone: str, method: str) -> InitResponse:
        """Start an EcoCash, OneMoney, InnBucks or O'mari express checkout.

        Returns:
            The response; when Paynow refuses the payment, ``success`` is False and ``error``
            holds Paynow's message.

        Raises:
            InvalidRequestError: No auth email, or the phone or method is invalid. It's also
                a ValueError.
            HashMismatchException: Paynow's reply failed verification.
            UnexpectedResponseError: Paynow's reply wasn't a Paynow message.
            TransportError: The request timed out or failed; it carries the merchant trace.
        """
        try:
            wallet = Method(method)
        except ValueError:
            raise InvalidRequestError(f"unknown payment method {method!r}") from None
        return self._initiate(
            lambda native: self._paynow.send_mobile(native, phone, wallet), payment
        )

    def submit_otp(self, init: InitResponse | str, otp: str) -> StatusResponse:
        """Finish an O'mari payment with the code Paynow texted the customer.

        Not in the official package, which can't complete O'mari payments. Sent once and
        never retried: five wrong codes cancel the payment.

        Args:
            init: The response from ``send_mobile()``, or its ``omari.otp_url``.
            otp: The code the customer received by SMS.

        Returns:
            The status; when Paynow refuses the code, ``status`` is ``error`` and ``error``
            holds Paynow's message.

        Raises:
            InvalidRequestError: Not an O'mari payment, the OTP URL isn't Paynow's, or the
                code is empty. It's also a ValueError.
            HashMismatchException: Paynow's reply failed verification.
            TransportError: The request timed out or failed.
        """
        if isinstance(init, InitResponse):
            if init.omari is None:
                raise InvalidRequestError(
                    "submit_otp() is for O'mari payments; this one has no OTP"
                )
            target: str = init.omari.otp_url
        else:
            target = init
        return self._status(lambda: self._paynow.submit_otp(target, otp))

    def check_transaction_status(self, poll_url: str) -> StatusResponse:
        """Poll Paynow once for a payment's status, verifying the reply.

        Returns:
            The status; when Paynow answers with an error, ``status`` is ``error`` and
            ``error`` holds Paynow's message.

        Raises:
            InvalidRequestError: The URL isn't an https URL on Paynow's host. It's also a
                ValueError.
            HashMismatchException: Paynow's reply failed verification.
            UnexpectedResponseError: Paynow's reply wasn't a Paynow status message.
            TransportError: The request timed out or failed after retries.
        """
        return self._status(lambda: self._paynow.poll(poll_url))

    def process_status_update(self, data: bytes | str | Mapping[str, str]) -> StatusResponse:
        """Verify and parse a status update Paynow posted to your result URL.

        Implemented, unlike in the official package, which reported every post as paid.
        Pass the raw request body where you can; a framework's form (such as Django's
        request.POST) works if it keeps field order.

        Returns:
            The verified status; a posted error gives ``status`` ``error`` and ``paid`` False.

        Raises:
            HashMismatchException: The update failed verification: treat it as forged.
            UnexpectedResponseError: The message isn't a Paynow status update.
        """
        return self._status(lambda: self._paynow.parse_status_update(data))

    def _status(self, get: Callable[[], _StatusResponse]) -> StatusResponse:
        try:
            return StatusResponse(get())
        except PaynowApiError as exc:
            return StatusResponse(error=exc.message)
        except HashMismatchError as exc:
            raise HashMismatchException(str(exc)) from None

    def _initiate(
        self, start: Callable[[_Payment], _InitResponse], payment: Payment
    ) -> InitResponse:
        native = payment._payment
        native.return_url = self.return_url
        native.result_url = self.result_url
        try:
            return InitResponse(start(native))
        except PaynowApiError as exc:
            return InitResponse(error=exc.message)
        except HashMismatchError as exc:
            raise HashMismatchException(str(exc)) from None
