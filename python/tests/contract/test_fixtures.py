"""Runs every JSON case in the repository's fixtures/ directory; see fixtures/README.md."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from paynow_zw import (
    HashMismatchError,
    InitResponse,
    InvalidRequestError,
    Method,
    Payment,
    PaynowApiError,
    PaynowError,
    StatusResponse,
    UnexpectedResponseError,
)
from paynow_zw._core import (
    Config,
    Request,
    build_express_request,
    build_otp_request,
    build_token_request,
    build_trace_request,
    build_web_request,
    parse_express_reply,
    parse_status,
    parse_trace_reply,
    parse_web_reply,
)
from paynow_zw._hashing import make_hash, verify_hash

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
EXAMPLE_KEY = "3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977"
ERROR_TYPES: dict[str, type[PaynowError]] = {
    "invalid_request": InvalidRequestError,
    "api_error": PaynowApiError,
    "hash_mismatch": HashMismatchError,
    "unexpected_response": UnexpectedResponseError,
}


def load_cases() -> list[Any]:
    paths = sorted(FIXTURES.rglob("*.json"))
    if not paths:
        raise FileNotFoundError(f"no fixtures under {FIXTURES}")
    return [
        pytest.param(json.loads(path.read_text("utf-8")), id=path.relative_to(FIXTURES).as_posix())
        for path in paths
    ]


def as_fields(pairs: list[list[str]]) -> list[tuple[str, str]]:
    assert all(len(pair) == 2 for pair in pairs), "each field must be a [key, value] pair"
    return [(key, value) for key, value in pairs]


def as_config(raw: dict[str, Any], key: str) -> Config:
    return Config(raw["integration_id"], key, raw.get("result_url"), raw.get("return_url"))


def as_payment(raw: dict[str, Any]) -> Payment:
    payment = Payment(
        raw["reference"],
        auth_email=raw.get("auth_email"),
        return_url=raw.get("return_url"),
        result_url=raw.get("result_url"),
    )
    for title, amount in raw["items"]:
        payment.add(title, amount)
    return payment


def as_json(result: InitResponse | StatusResponse) -> dict[str, Any]:
    if isinstance(result, InitResponse):
        innbucks = result.innbucks
        return {
            "poll_url": result.poll_url,
            "redirect_url": result.redirect_url,
            "instructions": result.instructions,
            "merchant_trace": result.merchant_trace,
            "omari": None
            if result.omari is None
            else {"otp_reference": result.omari.otp_reference, "otp_url": result.omari.otp_url},
            "innbucks": None
            if innbucks is None
            else {
                "authorization_code": innbucks.authorization_code,
                "expires_at": None
                if innbucks.expires_at is None
                else innbucks.expires_at.isoformat(),
                "deep_link": innbucks.deep_link,
            },
        }
    return {
        "reference": result.reference,
        "paynow_reference": result.paynow_reference,
        "amount": str(result.amount),
        "status": str(result.status),
        "paid": result.paid,
        "poll_url": result.poll_url,
        "token": result.token,
        "token_expiry": result.token_expiry,
    }


def check_request(request: Request, expected: dict[str, Any]) -> None:
    assert request.url == expected["url"]
    assert list(request.fields) == as_fields(expected["fields"])
    assert request.body == expected["body"]


def check_request_or_error(build: Callable[[], Request], expected: dict[str, Any]) -> None:
    if "error" in expected:
        with pytest.raises(ERROR_TYPES[expected["error"]["type"]]):
            build()
        return
    check_request(build(), expected)


def check_outcome(
    run: Callable[[], InitResponse | StatusResponse | None], expected: dict[str, Any]
) -> None:
    if "error" in expected:
        error = expected["error"]
        with pytest.raises(ERROR_TYPES[error["type"]]) as caught:
            run()
        if "message" in error:
            assert str(caught.value) == error["message"]
        return
    outcome = run()
    if expected["result"] is None:
        assert outcome is None
        return
    assert outcome is not None
    actual = as_json(outcome)
    for name, value in expected["result"].items():
        assert actual[name] == value, name


@pytest.mark.parametrize("case", load_cases())
def test_fixture(case: dict[str, Any]) -> None:
    key = case["integration_key"]
    assert key.lower() == EXAMPLE_KEY, "fixtures may only use Paynow's published example key"
    given, expected = case["input"], case["expected"]

    match case["operation"]:
        case "make_hash":
            assert make_hash(as_fields(given["fields"]), key) == expected["hash"]
        case "verify_hash":
            assert verify_hash(as_fields(given["fields"]), key) is expected["valid"]
        case "build_web_request":
            request = build_web_request(
                as_payment(given["payment"]),
                as_config(given["config"], key),
                tokenize=given.get("tokenize", False),
            )
            check_request(request, expected)
        case "build_express_request":
            request = build_express_request(
                as_payment(given["payment"]),
                given["phone"],
                given["method"],
                as_config(given["config"], key),
                merchant_trace=given["merchant_trace"],
            )
            check_request(request, expected)
        case "parse_web_reply":
            check_outcome(lambda: parse_web_reply(given["body"], key), expected)
        case "parse_express_reply":
            trace = given["merchant_trace"]
            method = Method(given.get("method", "ecocash"))
            check_outcome(
                lambda: parse_express_reply(
                    given["body"], key, merchant_trace=trace, method=method
                ),
                expected,
            )
        case "parse_status":
            check_outcome(lambda: parse_status(given["body"], key), expected)
        case "build_otp_request":
            check_request_or_error(
                lambda: build_otp_request(
                    given["otp_url"], given["otp"], as_config(given["config"], key)
                ),
                expected,
            )
        case "build_token_request":
            request = build_token_request(
                as_payment(given["payment"]),
                given["token"],
                Method(given["method"]),
                as_config(given["config"], key),
                merchant_trace=given["merchant_trace"],
            )
            check_request(request, expected)
        case "build_trace_request":
            request = build_trace_request(given["merchant_trace"], as_config(given["config"], key))
            check_request(request, expected)
        case "parse_trace_reply":
            check_outcome(lambda: parse_trace_reply(given["body"], key), expected)
        case other:
            pytest.fail(f"unknown fixture operation {other!r}")
