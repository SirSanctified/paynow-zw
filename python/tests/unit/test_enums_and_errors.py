import pytest

from paynow_zw import (
    HashMismatchError,
    InvalidRequestError,
    Method,
    PaynowApiError,
    PaynowError,
    Status,
    TransportError,
    UnexpectedResponseError,
)


def test_paid_is_true_only_for_paid_awaiting_delivery_and_delivered() -> None:
    paid = {status for status in Status if status.is_paid}
    assert paid == {Status.PAID, Status.AWAITING_DELIVERY, Status.DELIVERED}


@pytest.mark.parametrize("text", ["Paid", "paid", "PAID", "pAiD"])
def test_status_lookup_ignores_case(text: str) -> None:
    assert Status(text) is Status.PAID


def test_status_lookup_handles_spaces() -> None:
    assert Status("awaiting delivery") is Status.AWAITING_DELIVERY


@pytest.mark.parametrize("value", ["Unknown", "Ok", "", 1])
def test_unknown_status_raises_value_error(value: object) -> None:
    with pytest.raises(ValueError, match="is not a valid Status"):
        Status(value)  # type: ignore[arg-type]


def test_statuses_compare_as_paynow_spells_them() -> None:
    assert str(Status.AWAITING_DELIVERY) == "Awaiting Delivery"


def test_method_values_are_paynows_wire_names() -> None:
    assert [method.value for method in Method] == [
        "ecocash",
        "onemoney",
        "innbucks",
        "omari",
        "vmc",
        "zimswitch",
    ]


@pytest.mark.parametrize(
    "error",
    [
        InvalidRequestError("x"),
        PaynowApiError("x"),
        HashMismatchError("x"),
        UnexpectedResponseError("x"),
        TransportError("x"),
    ],
)
def test_every_error_is_a_paynow_error(error: PaynowError) -> None:
    assert isinstance(error, PaynowError)


def test_invalid_request_error_is_a_value_error() -> None:
    assert isinstance(InvalidRequestError("x"), ValueError)


def test_api_error_keeps_paynows_message() -> None:
    error = PaynowApiError("Invalid amount")
    assert error.message == "Invalid amount"
    assert str(error) == "Invalid amount"


def test_transport_error_carries_the_merchant_trace() -> None:
    assert TransportError("timed out", merchant_trace="abc").merchant_trace == "abc"
    assert TransportError("timed out").merchant_trace is None
