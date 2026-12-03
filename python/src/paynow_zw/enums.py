"""The Method and Status enumerations."""

from enum import StrEnum

__all__ = ["Method", "Status"]


class Method(StrEnum):
    """An express checkout payment method, valued as Paynow names it on the wire.

    Example:
        ```python
        init = paynow.send_mobile(payment, "0771111111", Method.ECOCASH)
        ```
    """

    ECOCASH = "ecocash"
    ONEMONEY = "onemoney"
    INNBUCKS = "innbucks"
    OMARI = "omari"
    VISA_MASTERCARD = "vmc"
    ZIMSWITCH = "zimswitch"


class Status(StrEnum):
    """A Paynow payment status.

    Values compare as Paynow spells them, and lookups ignore letter case, so
    ``Status("awaiting delivery")`` is ``Status.AWAITING_DELIVERY``.

    Example:
        ```python
        update = paynow.parse_status_update(request.body)
        if update.status is Status.CANCELLED:
            release_room(update.reference)
        ```
    """

    PAID = "Paid"
    AWAITING_DELIVERY = "Awaiting Delivery"
    DELIVERED = "Delivered"
    CREATED = "Created"
    SENT = "Sent"
    CANCELLED = "Cancelled"
    DISPUTED = "Disputed"
    REFUNDED = "Refunded"

    @property
    def is_paid(self) -> bool:
        """Whether the customer has paid: Paid, Awaiting Delivery or Delivered."""
        return self in (Status.PAID, Status.AWAITING_DELIVERY, Status.DELIVERED)

    @classmethod
    def _missing_(cls, value: object) -> "Status | None":
        if isinstance(value, str):
            folded = value.casefold()
            for member in cls:
                if member.value.casefold() == folded:
                    return member
        return None
