"""Every Python code block in the README, the docs and the docstrings is linted and formatted.

The blocks are snippets, not programs: they use names such as `paynow`, `order` and `request`
defined elsewhere, and most would call Paynow. So they're checked for syntax, lint and
formatting here, and the runnable apps in examples/ are what CI runs end to end.
"""

from pathlib import Path

import pytest
from pytest_examples import CodeExample, EvalExample, find_examples

ROOT = Path(__file__).resolve().parents[3]
SOURCES = [
    ROOT / "README.md",
    ROOT / "python" / "README.md",
    ROOT / "docs",
    ROOT / "python" / "src",
]
# Snippets keep the package's general rules (errors, pyflakes, import order, bugbear, pyupgrade,
# simplify, ruff's own), but not the ones meant for library code or that misread examples.
SNIPPET_EXCEPTIONS = [
    "D",  # docstrings
    "ANN",  # type annotations
    "S",  # security lints: snippets show example keys and URLs
    "PT",  # pytest style
    "DTZ",  # naive datetimes
    "F821",  # undefined name: snippets use names defined elsewhere
    "F704",  # await outside a function: async snippets show the body of a coroutine
    "F401",  # unused import: a snippet may import what the next one uses
    "F811",  # redefinition: before-and-after snippets import the same name twice
]


@pytest.mark.parametrize("example", list(find_examples(*SOURCES)), ids=str)
def test_code_block(example: CodeExample, eval_example: EvalExample) -> None:
    if example.prefix_settings().get("lang") not in (None, "python", "py"):
        pytest.skip("not Python")
    eval_example.set_config(
        line_length=100,
        target_version="py310",
        quotes="double",
        ruff_ignore=SNIPPET_EXCEPTIONS,
    )
    eval_example.lint_ruff(example)
    eval_example.lint_black(example)
