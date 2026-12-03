"""Sans-I/O core: build every Paynow request, and parse and verify every reply.

Nothing here touches the network, so the sync and async clients share it, and the TypeScript
port copies it. Every function is checked against the cases in the repository's fixtures/.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import quote, urlsplit

from paynow_zw._hashing import make_hash, verify_hash
from paynow_zw._wire import decode, encode
from paynow_zw.enums import Method, Status
from paynow_zw.errors import (
    HashMismatchError,
    InvalidRequestError,
    PaynowApiError,
    UnexpectedResponseError,
)
from paynow_zw.models import InitResponse, InnBucksCode, OmariOtp, Payment, StatusResponse

PAYNOW_HOST = "www.paynow.co.zw"
INITIATE_URL = f"https://{PAYNOW_HOST}/interface/initiatetransaction"
REMOTE_URL = f"https://{PAYNOW_HOST}/interface/remotetransaction"
TRACE_URL = f"https://{PAYNOW_HOST}/interface/trace"

MAX_MERCHANT_TRACE = 32
CARD_METHODS = frozenset({Method.VISA_MASTERCARD, Method.ZIMSWITCH})
# Zimbabwe has kept UTC+2 with no daylight saving; a fixed offset avoids needing tzdata.
HARARE = timezone(timedelta(hours=2), "CAT")
INNBUCKS_DEEP_LINK = "com.innbucks.customer://purchase?paymentToken="

_PHONE = re.compile(r"(?:\+?263|0)(7\d{8})")
_PHONE_SEPARATORS = re.compile(r"[\s\-()]")
_AMOUNT = re.compile(r"\d+(?:\.\d+)?")
# Paynow's InnBucks expiry, d-MMM-yyyy HH:mm, such as 3-Dec-2026 14:05.
_INNBUCKS_EXPIRY = re.compile(r"(\d{1,2})-([A-Za-z]{3})-(\d{4}) (\d{1,2}):(\d{2})")
_MONTHS = {
    name: number
    for number, name in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
        start=1,
    )
}

Fields = tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class Config:
    """A merchant's integration details. The key never appears in repr()."""

    integration_id: str
    integration_key: str = field(repr=False)
    result_url: str | None = None
    return_url: str | None = None


@dataclass(frozen=True, slots=True)
class Request:
    """A request ready to POST: its URL and its signed, ordered fields."""

    url: str
    fields: Fields

    @property
    def body(self) -> str:
        """The form-encoded request body."""
        return encode(self.fields)


# Requests


def format_amount(amount: Decimal) -> str:
    """Return an amount as Paynow wants it: plain digits with exactly two decimals."""
    return f"{amount.quantize(Decimal('0.01')):f}"


def normalise_phone(phone: str) -> str:
    """Return a Zimbabwean mobile number in local form, 07XXXXXXXX.

    Accepts 07XXXXXXXX, 2637XXXXXXXX and +2637XXXXXXXX, with optional spaces, hyphens or
    brackets.

    Raises:
        InvalidRequestError: The number isn't a Zimbabwean mobile number.
    """
    match = _PHONE.fullmatch(_PHONE_SEPARATORS.sub("", phone))
    if match is None:
        raise InvalidRequestError("phone must be a Zimbabwean mobile number, such as 0771234567")
    return "0" + match.group(1)


def _initiation_fields(payment: Payment, config: Config) -> list[tuple[str, str]]:
    if not payment.items:
        raise InvalidRequestError("a payment needs at least one item")
    result_url = payment.result_url or config.result_url
    return_url = payment.return_url or config.return_url
    if not result_url or not return_url:
        raise InvalidRequestError("set result_url and return_url on the client or the payment")
    return [
        ("id", config.integration_id),
        ("reference", payment.reference),
        ("amount", format_amount(payment.total)),
        ("additionalinfo", payment.description),
        ("returnurl", return_url),
        ("resulturl", result_url),
    ]


def _signed(fields: list[tuple[str, str]], config: Config) -> Fields:
    fields.append(("status", "Message"))
    fields.append(("hash", make_hash(fields, config.integration_key)))
    return tuple(fields)


def build_web_request(payment: Payment, config: Config, *, tokenize: bool = False) -> Request:
    """Build the request that starts a web checkout.

    With ``tokenize``, Paynow returns a card token in the status update, if Paynow has
    approved tokenising for the merchant.

    Raises:
        InvalidRequestError: The payment has no items, or no result or return URL is set.
    """
    fields = _initiation_fields(payment, config)
    if payment.auth_email:
        fields.append(("authemail", payment.auth_email))
    if tokenize:
        fields.append(("tokenize", "true"))
    return Request(INITIATE_URL, _signed(fields, config))


def build_express_request(
    payment: Payment, phone: str, method: Method, config: Config, *, merchant_trace: str
) -> Request:
    """Build the request that starts an EcoCash, OneMoney, InnBucks or O'mari payment.

    Raises:
        InvalidRequestError: The payment has no items or auth email, no result or return URL
            is set, the phone number can't be read, the method isn't a mobile method, or the
            merchant trace is empty or longer than 32 characters.
    """
    method = _method(method)
    if method in CARD_METHODS:
        raise InvalidRequestError(f"{method} pays with a card token: use send_token()")
    return _express(payment, method, ("phone", normalise_phone(phone)), config, merchant_trace)


def build_token_request(
    payment: Payment, token: str, method: Method, config: Config, *, merchant_trace: str
) -> Request:
    """Build the request that charges a saved Visa/Mastercard or Zimswitch card token.

    Raises:
        InvalidRequestError: The payment has no items or auth email, no result or return URL
            is set, the token is empty, the method isn't a card method, or the merchant trace
            is empty or longer than 32 characters.
    """
    method = _method(method)
    if method not in CARD_METHODS:
        raise InvalidRequestError(f"send_token() supports vmc and zimswitch, not {method}")
    if not token.strip():
        raise InvalidRequestError("token is empty")
    return _express(payment, method, ("token", token.strip()), config, merchant_trace)


def _method(method: Method | str) -> Method:
    try:
        return Method(method)
    except ValueError:
        raise InvalidRequestError(f"unknown payment method {method!r}") from None


def _express(
    payment: Payment,
    method: Method,
    payer: tuple[str, str],
    config: Config,
    merchant_trace: str,
) -> Request:
    if not payment.auth_email:
        raise InvalidRequestError("express checkout needs the payment's auth_email")
    _check_merchant_trace(merchant_trace)
    fields = _initiation_fields(payment, config)
    fields += [
        ("authemail", payment.auth_email),
        ("method", method.value),
        payer,
        ("merchanttrace", merchant_trace),
    ]
    return Request(REMOTE_URL, _signed(fields, config))


def build_trace_request(merchant_trace: str, config: Config) -> Request:
    """Build the request that asks Paynow for an express checkout by its merchant trace.

    Raises:
        InvalidRequestError: The merchant trace is empty or longer than 32 characters.
    """
    _check_merchant_trace(merchant_trace)
    fields = [("id", config.integration_id), ("merchanttrace", merchant_trace)]
    return Request(TRACE_URL, _signed(fields, config))


def _check_merchant_trace(merchant_trace: str) -> None:
    if not 0 < len(merchant_trace) <= MAX_MERCHANT_TRACE:
        raise InvalidRequestError("merchant_trace must be 1 to 32 characters")


def check_poll_url(
    url: str, allowed_hosts: Iterable[str] = (PAYNOW_HOST,), *, kind: str = "poll"
) -> str:
    """Return url if it's safe to post to: https, on an allowed host, no credentials or port.

    Used for poll URLs and O'mari OTP URLs, which callers may store and pass back later.

    Raises:
        InvalidRequestError: The URL isn't https or isn't on an allowed host.
    """
    allowed = {host.lower() for host in allowed_hosts}
    try:
        parts = urlsplit(url)
        safe = (
            parts.scheme == "https"
            and parts.hostname in allowed
            and parts.username is None
            and parts.password is None
            and parts.port in (None, 443)
        )
    except ValueError:  # an unreadable port or IPv6 host
        safe = False
    if not safe:
        raise InvalidRequestError(f"{kind} URLs must be https URLs on Paynow's host")
    return url


def build_otp_request(
    otp_url: str, otp: str, config: Config, allowed_hosts: Iterable[str] = (PAYNOW_HOST,)
) -> Request:
    """Build the request that sends an O'mari customer's one-time code to Paynow.

    Raises:
        InvalidRequestError: The OTP URL isn't Paynow's, or the code is empty.
    """
    check_poll_url(otp_url, allowed_hosts, kind="OTP")
    code = otp.strip()
    if not code:
        raise InvalidRequestError("otp is empty")
    return Request(otp_url, _signed([("id", config.integration_id), ("otp", code)], config))


# Replies


def _as_fields(message: bytes | str | Mapping[str, str]) -> Fields:
    if isinstance(message, Mapping):
        return tuple((str(key), str(value)) for key, value in message.items())
    try:
        return tuple(decode(message))
    except ValueError:
        raise UnexpectedResponseError("the message isn't a form-encoded Paynow message") from None


def _lookup(fields: Fields) -> dict[str, str]:
    """Index fields by lowercased key, refusing repeated keys."""
    index: dict[str, str] = {}
    for key, value in fields:
        folded = key.lower()
        if folded in index:
            raise UnexpectedResponseError(f"the message repeats the {key!r} field")
        index[folded] = value
    return index


def _require(index: dict[str, str], *names: str) -> list[str]:
    missing = [name for name in names if not index.get(name)]
    if missing:
        raise UnexpectedResponseError(f"the message has no {', '.join(missing)}")
    return [index[name] for name in names]


def _verified(
    message: bytes | str | Mapping[str, str], integration_key: str
) -> tuple[Fields, dict[str, str]]:
    """Decode a message, raise for an error reply, then verify its hash before any other use."""
    fields = _as_fields(message)
    if not fields:
        raise UnexpectedResponseError("the message is empty")
    index = _lookup(fields)
    if index.get("status", "").lower() == "error":
        raise PaynowApiError(index.get("error") or "Paynow returned an error without a message")
    if not verify_hash(fields, integration_key):
        raise HashMismatchError("the message's hash doesn't match: treat it as forged")
    return fields, index


def parse_web_reply(body: bytes | str, integration_key: str) -> InitResponse:
    """Parse Paynow's reply to a web checkout request.

    Raises:
        PaynowApiError: Paynow answered status=Error.
        HashMismatchError: The reply's hash doesn't match.
        UnexpectedResponseError: The reply isn't a Paynow message or lacks a field.
    """
    fields, index = _verified(body, integration_key)
    _expect_ok(index)
    redirect_url, poll_url = _require(index, "browserurl", "pollurl")
    return InitResponse(poll_url=poll_url, redirect_url=redirect_url, raw=fields)


def parse_express_reply(
    body: bytes | str, integration_key: str, *, merchant_trace: str, method: Method
) -> InitResponse:
    """Parse Paynow's reply to an express checkout request.

    Raises:
        PaynowApiError: Paynow answered status=Error.
        HashMismatchError: The reply's hash doesn't match.
        UnexpectedResponseError: The reply isn't a Paynow message or lacks a field, such as
            an InnBucks reply without its authorization code or an O'mari reply without its
            OTP reference and URL.
    """
    fields, index = _verified(body, integration_key)
    _expect_ok(index)
    (poll_url,) = _require(index, "pollurl")
    innbucks = None
    if Method(method) is Method.INNBUCKS:
        (code,) = _require(index, "authorizationcode")
        innbucks = InnBucksCode(
            authorization_code=code,
            expires_at=parse_innbucks_expiry(index.get("authorizationexpires", "")),
            deep_link=INNBUCKS_DEEP_LINK + quote(code, safe=""),
        )
    omari = None
    if Method(method) is Method.OMARI:
        otp_reference, otp_url = _require(index, "otpreference", "remoteotpurl")
        omari = OmariOtp(otp_reference=otp_reference, otp_url=otp_url)
    return InitResponse(
        poll_url=poll_url,
        instructions=index.get("instructions") or None,
        merchant_trace=merchant_trace,
        innbucks=innbucks,
        omari=omari,
        raw=fields,
    )


def parse_innbucks_expiry(text: str) -> datetime | None:
    """Read Paynow's InnBucks expiry, such as ``3-Dec-2026 14:05``, as Harare time.

    Month names are read in English whatever the system locale. Returns None for text in any
    other form, so a payment Paynow created is never lost to an unreadable expiry.
    """
    match = _INNBUCKS_EXPIRY.fullmatch(text.strip())
    if match is None:
        return None
    day, month_name, year, hour, minute = match.groups()
    month = _MONTHS.get(month_name.lower())
    if month is None:
        return None
    try:
        return datetime(int(year), month, int(day), int(hour), int(minute), tzinfo=HARARE)
    except ValueError:  # such as 31-Feb or 25:00
        return None


def _expect_ok(index: dict[str, str]) -> None:
    if index.get("status", "").lower() != "ok":
        raise UnexpectedResponseError("the reply's status isn't Ok or Error")


def parse_status(message: bytes | str | Mapping[str, str], integration_key: str) -> StatusResponse:
    """Parse a status update posted to the result URL, or a poll reply.

    The hash is verified before any field is read. Pass the raw body where possible: the hash
    depends on field order, which a framework's parsed form may not keep.

    Raises:
        PaynowApiError: Paynow answered status=Error.
        HashMismatchError: The message's hash doesn't match: treat it as forged.
        UnexpectedResponseError: The message isn't a Paynow status message, or a field is
            missing or malformed.
    """
    fields, index = _verified(message, integration_key)
    return _status_from(fields, index)


def parse_trace_reply(body: bytes | str, integration_key: str) -> StatusResponse | None:
    """Parse Paynow's reply to a trace request.

    Returns:
        The payment's verified status, or None when Paynow answers NotFound. NotFound replies
        are signed too, and are verified like any other.

    Raises:
        PaynowApiError: Paynow answered status=Error.
        HashMismatchError: The reply's hash doesn't match.
        UnexpectedResponseError: The reply isn't a Paynow message, or a field is missing or
            malformed.
    """
    fields, index = _verified(body, integration_key)
    if index.get("status", "").lower() == "notfound":
        return None
    return _status_from(fields, index)


def _status_from(fields: Fields, index: dict[str, str]) -> StatusResponse:
    reference, amount, paynow_reference, poll_url, status = _require(
        index, "reference", "amount", "paynowreference", "pollurl", "status"
    )
    if not _AMOUNT.fullmatch(amount):
        raise UnexpectedResponseError("the message's amount isn't a number")
    try:
        parsed_status = Status(status)
    except ValueError:
        raise UnexpectedResponseError(f"unknown payment status {status!r}") from None
    return StatusResponse(
        reference=reference,
        paynow_reference=paynow_reference,
        amount=Decimal(amount),
        status=parsed_status,
        poll_url=poll_url,
        token=index.get("token") or None,
        token_expiry=index.get("tokenexpiry") or None,
        raw=fields,
    )
