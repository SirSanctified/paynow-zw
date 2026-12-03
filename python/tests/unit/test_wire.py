import pytest
from hypothesis import given
from hypothesis import strategies as st

from paynow_zw._wire import decode, encode

# encode


def test_encode_keeps_field_order() -> None:
    fields = [("resulturl", "x"), ("id", "1201"), ("amount", "99.99")]
    assert encode(fields) == "resulturl=x&id=1201&amount=99.99"


def test_encode_turns_spaces_into_plus_once() -> None:
    assert encode([("reference", "TEST REF")]) == "reference=TEST+REF"


def test_encode_percent_encodes_reserved_characters() -> None:
    assert encode([("reference", "BK 1042 & co/5")]) == "reference=BK+1042+%26+co%2F5"


def test_encode_percent_encodes_urls() -> None:
    body = encode([("returnurl", "https://shop.example/return?order=1&x=2")])
    assert body == "returnurl=https%3A%2F%2Fshop.example%2Freturn%3Forder%3D1%26x%3D2"


def test_encode_uses_utf8() -> None:
    assert encode([("additionalinfo", "Café")]) == "additionalinfo=Caf%C3%A9"


def test_encode_of_nothing_is_empty() -> None:
    assert encode([]) == ""


# decode


def test_decode_keeps_order_and_key_case() -> None:
    body = "Status=Ok&BrowserUrl=https%3a%2f%2fwww.paynow.co.zw%2fPayment&Hash=ABC"
    assert decode(body) == [
        ("Status", "Ok"),
        ("BrowserUrl", "https://www.paynow.co.zw/Payment"),
        ("Hash", "ABC"),
    ]


def test_decode_reads_bytes_as_utf8() -> None:
    assert decode(b"additionalinfo=Caf%C3%A9&status=Ok") == [
        ("additionalinfo", "Café"),
        ("status", "Ok"),
    ]


def test_decode_turns_plus_into_space() -> None:
    assert decode("reference=TEST+REF") == [("reference", "TEST REF")]


def test_decode_keeps_empty_values_and_repeated_keys() -> None:
    assert decode("a=&b=1&a=2") == [("a", ""), ("b", "1"), ("a", "2")]


@pytest.mark.parametrize("body", ["", b""])
def test_decode_of_an_empty_body_is_empty(body: str | bytes) -> None:
    assert decode(body) == []


@pytest.mark.parametrize(
    "body",
    [
        "<html><body>502 Bad Gateway</body></html>",
        "status=Ok&hash",
        "status=Ok&",
        b"status=\xff",
        "status=%FF",
    ],
)
def test_decode_rejects_bodies_that_are_not_form_encoded_utf8(body: str | bytes) -> None:
    with pytest.raises(ValueError, match=r"."):
        decode(body)


# Properties


@given(st.lists(st.tuples(st.text(), st.text())))
def test_any_fields_survive_encode_then_decode(fields: list[tuple[str, str]]) -> None:
    assert decode(encode(fields)) == fields


@given(st.lists(st.tuples(st.text(), st.text())))
def test_encoded_bodies_are_ascii(fields: list[tuple[str, str]]) -> None:
    assert encode(fields).isascii()
