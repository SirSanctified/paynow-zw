"""Paynow message hashing: make_hash() and verify_hash().

Every Paynow message, in either direction, carries a SHA-512 hash of its values. The rules,
from Paynow's hashing guide and both official SDKs:

1. Take the values, not the keys, in the order they appear in the message, URL-decoded,
   skipping the ``hash`` field itself.
2. Append the integration key, lowercased.
3. UTF-8 encode, SHA-512, uppercase hex.

The values are joined with no separator, so the hash doesn't bind where one field ends and
the next begins: moving characters between neighbouring fields keeps it valid. Callers must
check each field's format after verifying, and never trust the hash alone for that.
"""

import hashlib
import hmac
from collections.abc import Iterable, Sequence

_HASH_KEY = "hash"


def make_hash(fields: Iterable[tuple[str, str]], integration_key: str) -> str:
    """Return Paynow's hash of a message.

    Args:
        fields: The message's (key, value) pairs in message order, with values URL-decoded.
            A ``hash`` field, in any letter case, is skipped.
        integration_key: The merchant's integration key, in any letter case.

    Returns:
        The SHA-512 digest as 128 uppercase hex characters.
    """
    values = "".join(value for key, value in fields if key.lower() != _HASH_KEY)
    payload = values + integration_key.lower()
    return hashlib.sha512(payload.encode("utf-8")).hexdigest().upper()


def verify_hash(fields: Sequence[tuple[str, str]], integration_key: str) -> bool:
    """Return whether a received message carries a valid hash.

    Args:
        fields: The received message's (key, value) pairs in the order received, with values
            URL-decoded, including its ``hash`` field (any letter case).
        integration_key: The merchant's integration key, in any letter case.

    Returns:
        True only when the message has exactly one hash field and it matches. A message with
        no hash field, or more than one, is never valid.
    """
    received = [value for key, value in fields if key.lower() == _HASH_KEY]
    if len(received) != 1:
        return False
    expected = make_hash(fields, integration_key)
    return hmac.compare_digest(received[0].upper().encode("utf-8"), expected.encode("ascii"))
