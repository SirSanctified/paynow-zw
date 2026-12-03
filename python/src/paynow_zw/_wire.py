"""Ordered application/x-www-form-urlencoded encoding and decoding.

Paynow messages are form-encoded in both directions, and their hash depends on field order,
so fields stay an ordered list of (key, value) pairs, never a dict. Values are encoded
exactly once on the way out and decoded exactly once on the way in, and the hash is always
taken over the decoded values.
"""

from collections.abc import Iterable
from urllib.parse import parse_qsl, urlencode


def encode(fields: Iterable[tuple[str, str]]) -> str:
    """Form-encode fields, keeping their order.

    Spaces become ``+`` and every other character outside ``A-Z a-z 0-9 _ . - ~`` is
    percent-encoded as UTF-8, so ``BK 1042 & co/5`` goes out as ``BK+1042+%26+co%2F5``.

    Args:
        fields: (key, value) pairs in the order they must be sent.

    Returns:
        The request body, which is plain ASCII.
    """
    return urlencode(list(fields))


def decode(body: bytes | str) -> list[tuple[str, str]]:
    """Decode a form-encoded body into ordered fields.

    Order and repeated keys are kept, and keys keep their letter case. Fields with an empty
    value are kept, because they still belong to the message.

    Args:
        body: The raw body, as bytes (read as UTF-8) or text.

    Returns:
        The (key, value) pairs in the order received; an empty body gives an empty list.

    Raises:
        ValueError: The body isn't UTF-8, or isn't form-encoded: for example an HTML error
            page, a segment with no ``=``, or a trailing ``&``.
    """
    text = body.decode("utf-8") if isinstance(body, bytes) else body
    if not text:
        return []
    return parse_qsl(
        text, keep_blank_values=True, strict_parsing=True, encoding="utf-8", errors="strict"
    )
