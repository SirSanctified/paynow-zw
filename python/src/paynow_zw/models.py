"""Payment, LineItem and the typed results, InitResponse and StatusResponse."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation

from paynow_zw.enums import Status
from paynow_zw.errors import InvalidRequestError

__all__ = ["InitResponse", "InnBucksCode", "LineItem", "OmariOtp", "Payment", "StatusResponse"]

_CENTS = Decimal("0.01")


def _to_amount(value: Decimal | str | int) -> Decimal:
    """Return value as a positive Decimal with at most two decimal places."""
    if isinstance(value, float):
        raise TypeError("amounts must be Decimal, str or int, never float: use Decimal('1.10')")
    if isinstance(value, bool) or not isinstance(value, Decimal | str | int):
        raise TypeError(f"amounts must be Decimal, str or int, not {type(value).__name__}")
    try:
        amount = Decimal(value)
        exact = amount.is_finite() and amount == amount.quantize(_CENTS)
    except InvalidOperation:
        raise InvalidRequestError(f"{value!r} is not an amount") from None
    if not exact:
        raise InvalidRequestError(f"{value!r} is not an amount with at most two decimal places")
    if amount <= 0:
        raise InvalidRequestError(f"amounts must be more than zero, not {value!r}")
    return amount


@dataclass(frozen=True, slots=True)
class LineItem:
    """One line of a payment.

    Attributes:
        title: What the customer is paying for. Paynow shows it to them, so never put
            confidential data here.
        amount: The line's price, positive, with at most two decimal places.

    Example:
        ```python
        item = LineItem("Room 4B deposit", Decimal("150.00"))
        ```
    """

    title: str
    amount: Decimal


class Payment:
    """A payment being built: a reference, its line items and who is paying.

    Create one with ``Paynow.create_payment()``, add items, then send it.

    Attributes:
        reference: Your unique reference for the payment, such as an invoice number.
        auth_email: The customer's email. Express checkout requires it; in test mode it must
            be a login email of your Paynow account.
        return_url: Overrides the client's return URL for this payment.
        result_url: Overrides the client's result URL for this payment.

    Example:
        ```python
        payment = paynow.create_payment("BK-1042", auth_email="tendai@example.com")
        payment.add("Room 4B deposit", Decimal("150.00"))
        payment.add("Cleaning fee", "10.00")
        assert payment.total == Decimal("160.00")
        ```
    """

    def __init__(
        self,
        reference: str,
        *,
        auth_email: str | None = None,
        return_url: str | None = None,
        result_url: str | None = None,
    ) -> None:
        """Start a payment with no items.

        Raises:
            InvalidRequestError: The reference is empty.
        """
        if not reference:
            raise InvalidRequestError("a payment needs a reference")
        self.reference = reference
        self.auth_email = auth_email
        self.return_url = return_url
        self.result_url = result_url
        self._items: list[LineItem] = []

    def __repr__(self) -> str:
        """Show the reference and total, never the customer's email."""
        return f"Payment(reference={self.reference!r}, total={self.total})"

    def add(self, title: str, amount: Decimal | str | int) -> "Payment":
        """Add a line item, and return the payment so calls can be chained.

        Args:
            title: What the customer is paying for; Paynow shows it to them.
            amount: A Decimal, or a str or int that converts exactly, such as ``"10.00"``.

        Returns:
            This payment.

        Raises:
            TypeError: The amount is a float or another non-numeric type.
            InvalidRequestError: The title is empty, or the amount isn't positive or has more
                than two decimal places.
        """
        if not title:
            raise InvalidRequestError("a line item needs a title")
        self._items.append(LineItem(title, _to_amount(amount)))
        return self

    @property
    def items(self) -> tuple[LineItem, ...]:
        """The line items, in the order they were added."""
        return tuple(self._items)

    @property
    def total(self) -> Decimal:
        """The sum of the line items, with two decimal places."""
        return sum((item.amount for item in self._items), Decimal(0)).quantize(_CENTS)

    @property
    def description(self) -> str:
        """The item titles joined with commas; Paynow shows this as additionalinfo."""
        return ", ".join(item.title for item in self._items)


@dataclass(frozen=True, slots=True, kw_only=True)
class InnBucksCode:
    """What an InnBucks customer needs to approve a payment in the InnBucks app.

    Not yet tested against Paynow: built from Paynow's docs. Paynow refuses InnBucks while
    an integration is in test mode.

    Show the code, a QR code of it, or a button that opens the deep link on the customer's
    phone. paynow-zw doesn't draw QR codes; any QR library can, from ``authorization_code``.

    Attributes:
        authorization_code: The code the customer enters or scans in the InnBucks app.
        expires_at: When the code stops working, in Harare time (UTC+2). None if Paynow's
            expiry text couldn't be read; the text is still in ``InitResponse.raw``.
        deep_link: A link that opens the payment in the InnBucks app.

    Example:
        ```python
        init = paynow.send_mobile(payment, "0771234567", Method.INNBUCKS)
        code = init.innbucks
        show_customer(code.authorization_code, code.deep_link, code.expires_at)
        ```
    """

    authorization_code: str
    expires_at: datetime | None
    deep_link: str


@dataclass(frozen=True, slots=True, kw_only=True)
class OmariOtp:
    """What an O'mari payment needs to finish: Paynow texts the customer a one-time code.

    Not yet tested against Paynow: built from Paynow's docs.

    Show the customer ``otp_reference`` so they can match it to the SMS, ask them for the
    code, then pass it to ``submit_otp()``. If the code arrives in a later request, store
    ``otp_url`` with the payment and pass that instead. Five wrong codes cancel the payment.

    Attributes:
        otp_reference: The reference in the customer's SMS.
        otp_url: Where the code is sent. paynow-zw only sends it to Paynow's host.

    Example:
        ```python
        init = paynow.send_mobile(payment, "0781234567", Method.OMARI)
        ask_customer_for_code(init.omari.otp_reference)
        status = paynow.submit_otp(init, otp="123456")
        ```
    """

    otp_reference: str
    otp_url: str


@dataclass(frozen=True, slots=True, kw_only=True)
class InitResponse:
    """Paynow's answer to starting a payment.

    Attributes:
        poll_url: Where to poll for the payment's status. Store it with the payment.
        redirect_url: For web checkout, where to send the customer to pay.
        instructions: For EcoCash and OneMoney, text to show the customer.
        merchant_trace: For express checkout, the trace sent with the request. Store it with
            the payment.
        innbucks: For InnBucks, the code the customer approves the payment with.
        omari: For O'mari, the OTP reference to show and where to send the customer's code.
        raw: Every field of Paynow's reply, in order, for anything not modelled here.

    Example:
        ```python
        def checkout(payment):
            init = paynow.send(payment)
            save_poll_url(payment.reference, init.poll_url)
            return redirect(init.redirect_url)
        ```
    """

    poll_url: str
    redirect_url: str | None = None
    instructions: str | None = None
    merchant_trace: str | None = None
    innbucks: InnBucksCode | None = None
    omari: OmariOtp | None = None
    raw: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class StatusResponse:
    """A verified payment status, from a status update or a poll.

    Attributes:
        reference: Your reference for the payment.
        paynow_reference: Paynow's reference for the payment.
        amount: The amount Paynow has for the payment. Check it matches your order.
        status: The payment's status.
        poll_url: Where to poll for the payment's status.
        token: For a web checkout sent with ``tokenize=True``, the card token to charge later
            with ``send_token()``. Store it like a password; it never appears in repr().
            Not yet tested against Paynow: built from Paynow's docs.
        token_expiry: When the token stops working, as Paynow wrote it. Tokens last up to six
            months.
        raw: Every field of the message, in order, for anything not modelled here, such as
            the card's details when Paynow sends them. It never appears in repr().

    Example:
        ```python
        status = paynow.poll(stored.poll_url)
        if status.paid and status.amount == order.total:
            fulfil(order)
        ```
    """

    reference: str
    paynow_reference: str
    amount: Decimal
    status: Status
    poll_url: str
    token: str | None = field(default=None, repr=False)
    token_expiry: str | None = None
    raw: tuple[tuple[str, str], ...] = field(default=(), repr=False)

    @property
    def paid(self) -> bool:
        """Whether the customer has paid: Paid, Awaiting Delivery or Delivered."""
        return self.status.is_paid
