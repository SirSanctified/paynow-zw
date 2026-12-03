"""Runs every JSON case in the repository's fixtures/ directory; see fixtures/README.md."""

import json
from pathlib import Path
from typing import Any

import pytest

from paynow_zw._hashing import make_hash, verify_hash

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
EXAMPLE_KEY = "3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977"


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


@pytest.mark.parametrize("case", load_cases())
def test_fixture(case: dict[str, Any]) -> None:
    key = case["integration_key"]
    assert key.lower() == EXAMPLE_KEY, "fixtures may only use Paynow's published example key"
    fields = as_fields(case["input"]["fields"])

    match case["operation"]:
        case "make_hash":
            assert make_hash(fields, key) == case["expected"]["hash"]
        case "verify_hash":
            assert verify_hash(fields, key) is case["expected"]["valid"]
        case other:
            pytest.fail(f"unknown fixture operation {other!r}")
