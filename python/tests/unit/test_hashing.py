from hypothesis import given
from hypothesis import strategies as st

from paynow_zw._hashing import make_hash, verify_hash

EXAMPLE_KEY = "3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977"
WORKED_EXAMPLE = [
    ("id", "1201"),
    ("reference", "TEST REF"),
    ("amount", "99.99"),
    ("additionalinfo", "A test ticket transaction"),
    ("returnurl", "http://www.google.com/search?q=returnurl"),
    ("resulturl", "http://www.google.com/search?q=resulturl"),
    ("status", "Message"),
]
WORKED_EXAMPLE_HASH = (
    "2A033FC38798D913D42ECB786B9B19645ADEDBDE788862032F1BD82CF3B92DEF"
    "84F316385D5B40DBB35F1A4FD7D5BFE73835174136463CDD48C9366B0749C689"
)


def signed(fields: list[tuple[str, str]], key: str = EXAMPLE_KEY) -> list[tuple[str, str]]:
    return [*fields, ("hash", make_hash(fields, key))]


# make_hash


def test_paynow_worked_example() -> None:
    assert make_hash(WORKED_EXAMPLE, EXAMPLE_KEY) == WORKED_EXAMPLE_HASH


def test_uppercase_integration_key_gives_the_same_hash() -> None:
    assert make_hash(WORKED_EXAMPLE, EXAMPLE_KEY.upper()) == WORKED_EXAMPLE_HASH


def test_hash_field_is_skipped_in_any_case() -> None:
    for key in ("hash", "Hash", "HASH"):
        with_hash = [*WORKED_EXAMPLE, (key, "anything")]
        assert make_hash(with_hash, EXAMPLE_KEY) == WORKED_EXAMPLE_HASH


def test_field_order_changes_the_hash() -> None:
    swapped = [WORKED_EXAMPLE[1], WORKED_EXAMPLE[0], *WORKED_EXAMPLE[2:]]
    assert make_hash(swapped, EXAMPLE_KEY) != WORKED_EXAMPLE_HASH


def test_keys_are_not_hashed() -> None:
    renamed = [(key.upper(), value) for key, value in WORKED_EXAMPLE]
    assert make_hash(renamed, EXAMPLE_KEY) == WORKED_EXAMPLE_HASH


def test_hash_does_not_bind_field_boundaries() -> None:
    # Documents a limit of Paynow's scheme, not a feature: values are joined with no
    # separator, so the caller must validate each field after verifying the hash.
    original = [("reference", "BK-1"), ("amount", "10.00")]
    shifted = [("reference", "BK-11"), ("amount", "0.00")]
    assert make_hash(original, EXAMPLE_KEY) == make_hash(shifted, EXAMPLE_KEY)


def test_hash_is_128_uppercase_hex_characters() -> None:
    digest = make_hash([("status", "Ok")], EXAMPLE_KEY)
    assert len(digest) == 128
    assert digest == digest.upper()
    int(digest, 16)


# verify_hash


def test_verifies_a_reply_with_mixed_case_keys() -> None:
    reply = [
        ("Status", "Ok"),
        ("BrowserUrl", "https://www.paynow.co.zw/Payment/ConfirmPayment/1169"),
        ("PollUrl", "https://www.paynow.co.zw/Interface/CheckPayment/?guid=0000"),
    ]
    assert verify_hash([*reply, ("Hash", make_hash(reply, EXAMPLE_KEY))], EXAMPLE_KEY)


def test_verifies_a_lowercase_hex_hash() -> None:
    fields = [("status", "Ok")]
    assert verify_hash([*fields, ("hash", make_hash(fields, EXAMPLE_KEY).lower())], EXAMPLE_KEY)


def test_rejects_one_changed_character() -> None:
    message = signed([("reference", "BK-1042"), ("amount", "150.00"), ("status", "Paid")])
    tampered = [("reference", "BK-1042"), ("amount", "151.00"), *message[2:]]
    assert not verify_hash(tampered, EXAMPLE_KEY)


def test_rejects_the_wrong_integration_key() -> None:
    message = signed([("status", "Paid")])
    assert not verify_hash(message, "00000000-0000-0000-0000-000000000000")


def test_rejects_a_message_without_a_hash() -> None:
    assert not verify_hash([("status", "Error"), ("error", "Invalid id.")], EXAMPLE_KEY)


def test_rejects_a_message_with_two_hashes() -> None:
    message = signed([("status", "Paid")])
    assert not verify_hash([*message, message[-1]], EXAMPLE_KEY)


def test_rejects_a_junk_hash_without_raising() -> None:
    for junk in ("", "not hex", "ÿ" * 128, "0" * 129):
        assert not verify_hash([("status", "Paid"), ("hash", junk)], EXAMPLE_KEY)


# Properties

field_keys = st.text().filter(lambda key: key.lower() != "hash")
messages = st.lists(st.tuples(field_keys, st.text()))


@given(fields=messages, key=st.text())
def test_a_message_signed_with_make_hash_always_verifies(
    fields: list[tuple[str, str]], key: str
) -> None:
    assert verify_hash(signed(fields, key), key)


@given(fields=messages.filter(bool), data=st.data())
def test_changing_any_one_value_fails_verification(
    fields: list[tuple[str, str]], data: st.DataObject
) -> None:
    message = signed(fields)
    index = data.draw(st.integers(min_value=0, max_value=len(fields) - 1))
    key, value = message[index]
    new_value = data.draw(st.text().filter(lambda text: text != value))
    message[index] = (key, new_value)
    assert not verify_hash(message, EXAMPLE_KEY)
