from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

from paynow_zw import (
    InitResponse,
    InvalidRequestError,
    LineItem,
    Payment,
    Status,
    StatusResponse,
)


def test_three_items_at_1_10_total_3_30() -> None:
    payment = Payment("INV-1")
    for _ in range(3):
        payment.add("Item", Decimal("1.10"))
    assert payment.total == Decimal("3.30")
    assert str(payment.total) == "3.30"


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        (Decimal("1.10"), Decimal("1.10")),
        ("10.00", Decimal("10.00")),
        ("10", Decimal("10")),
        (10, Decimal("10")),
        (Decimal("1.000"), Decimal("1")),
        (" 2.50 ", Decimal("2.50")),
    ],
)
def test_accepted_amounts(amount: Decimal | str | int, expected: Decimal) -> None:
    assert Payment("INV-1").add("Item", amount).items[0].amount == expected


@pytest.mark.parametrize("amount", [1.10, 0.0, True, None, [1]])
def test_floats_and_other_types_raise_type_error(amount: object) -> None:
    with pytest.raises(TypeError):
        Payment("INV-1").add("Item", amount)  # type: ignore[arg-type]


def test_float_error_suggests_decimal() -> None:
    with pytest.raises(TypeError, match=r"Decimal\('1\.10'\)"):
        Payment("INV-1").add("Item", 1.10)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "amount",
    [0, "0", "0.00", "-1.00", -5, Decimal("1.005"), "1.005", "abc", "", "NaN", "Infinity", "1e30"],
)
def test_invalid_amounts_raise_invalid_request_error(amount: Decimal | str | int) -> None:
    with pytest.raises(InvalidRequestError):
        Payment("INV-1").add("Item", amount)


def test_rejected_amount_adds_nothing() -> None:
    payment = Payment("INV-1").add("Item", "1.00")
    with pytest.raises(InvalidRequestError):
        payment.add("Bad", "1.005")
    assert payment.total == Decimal("1.00")


def test_add_chains_and_keeps_order() -> None:
    payment = Payment("INV-1").add("Deposit", "150.00").add("Cleaning", "10.00")
    assert payment.items == (
        LineItem("Deposit", Decimal("150.00")),
        LineItem("Cleaning", Decimal("10.00")),
    )
    assert payment.description == "Deposit, Cleaning"
    assert payment.total == Decimal("160.00")


def test_empty_payment_totals_zero() -> None:
    assert Payment("INV-1").total == Decimal("0.00")


def test_empty_reference_or_title_is_rejected() -> None:
    with pytest.raises(InvalidRequestError):
        Payment("")
    with pytest.raises(InvalidRequestError):
        Payment("INV-1").add("", "1.00")


def test_repr_hides_the_customer_email() -> None:
    payment = Payment("INV-1", auth_email="tendai@example.com").add("Item", "1.00")
    assert repr(payment) == "Payment(reference='INV-1', total=1.00)"


def test_items_cannot_be_changed_from_outside() -> None:
    payment = Payment("INV-1").add("Item", "1.00")
    with pytest.raises(FrozenInstanceError):
        payment.items[0].amount = Decimal("0.01")  # type: ignore[misc]


def test_results_are_frozen() -> None:
    init = InitResponse(poll_url="https://www.paynow.co.zw/poll")
    with pytest.raises(FrozenInstanceError):
        init.poll_url = "https://evil.example"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("status", "paid"),
    [(Status.PAID, True), (Status.DELIVERED, True), (Status.CANCELLED, False)],
)
def test_status_response_paid_follows_status(status: Status, paid: bool) -> None:
    response = StatusResponse(
        reference="INV-1",
        paynow_reference="1169",
        amount=Decimal("1.00"),
        status=status,
        poll_url="https://www.paynow.co.zw/poll",
    )
    assert response.paid is paid
