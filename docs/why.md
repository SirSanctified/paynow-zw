# Why another SDK?

Paynow publishes an official Python package, [`paynow`](https://pypi.org/project/paynow/). This
page explains what paynow-zw does differently, so you can decide which to use.

The points below come from reading the source of `paynow` 1.0.8, the latest release, published
in October 2024. They describe that release, not its authors, and any of them may be fixed in a
later one. The source is on [PyPI](https://pypi.org/project/paynow/1.0.8/#files) and
[GitHub](https://github.com/paynow/Paynow-Python-SDK).

| In `paynow` 1.0.8 | Effect | In paynow-zw |
| --- | --- | --- |
| `process_status_update()`, the result-URL handler, prints "Not implemented" and returns an object whose fields are left unset | Nothing is verified, and `.paid` is the `bool` type itself, which is truthy, so any post looks paid | `parse_status_update()` verifies every update and raises `HashMismatchError` on a bad hash |
| Poll replies aren't hash-checked, and any URL can be polled | A poll URL from untrusted input can answer "Paid" | Poll replies are verified, and only `https` URLs on `www.paynow.co.zw` are polled |
| `InitResponse.error` is set in code that can't be reached | Paynow's error message is lost | `PaynowApiError` carries Paynow's message |
| USSD instructions are stored as `.instruction` | `.instructions` is the `str` type itself | `instructions` holds the text |
| Amounts are floats | Three items at 1.10 are sent as `3.3000000000000003` | `Decimal`, sent with exactly two decimals |
| Values are URL-encoded before hashing, then encoded again when sent | A reference `TEST REF` reaches Paynow as `TEST+REF` | Raw values are hashed and encoded once |
| Requests have no timeout | A slow or unreachable Paynow can hang a worker | 5 s to connect and 30 s to read, by default |
| No InnBucks fields, no O'mari OTP step, no card tokens, no merchant trace or trace | Those payments can't be completed, and a timed-out one can't be found | All six express methods, tokenising, and `trace()` |
| Python 2-era code using `six`, with no type hints and no tests in the package | Nothing for an IDE or type checker to use | Full type hints, `py.typed`, and tests in the repository |

Moving over takes one import: `paynow_zw.compat` keeps the official package's names and return
values with these problems fixed. See [Migrating from paynow](migrating.md).
