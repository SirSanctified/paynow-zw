# Migrating from paynow

Switch from the official `paynow` package by changing one import. Your code keeps working, and
the official package's bugs are fixed underneath it.

```python
# before
from paynow import Paynow

# after
from paynow_zw.compat import Paynow
```

`paynow_zw.compat` keeps the official names, argument order and return values, and stays
supported for the whole 1.x line. New code should use `paynow_zw.Paynow`, which returns typed
results and raises on errors.

## How the APIs line up

| Official `paynow` | `paynow_zw.compat` | Native `paynow_zw` |
| --- | --- | --- |
| `Paynow(id, key, return_url, result_url)` | Same order | Keyword arguments, or `Paynow.from_env()` |
| `payment.add(title, 1.10)` | Floats accepted, with a `DeprecationWarning` | `Decimal` or `str`; floats raise `TypeError` |
| `send(payment)` returns `.success` | Same, with `.error` and `.instructions` now filled | Returns `InitResponse`; raises `PaynowApiError` |
| `send_mobile(payment, phone, method)` | Same | `send_mobile()` |
| `check_transaction_status(poll_url)` | Same, hash verified and host checked | `poll(poll_url)` |
| `process_status_update(data)` | Implemented; raises `HashMismatchException` on a bad hash | `parse_status_update(body)` |
| `HashMismatchException` | Same name, a subclass of `HashMismatchError` | `HashMismatchError` |

## Behaviour changes

- `process_status_update()` now verifies the hash and rejects forged or changed posts. The
  official package didn't implement it and reported every post as paid.
- `paid` is true for Paid, Awaiting Delivery and Delivered, not only Paid.
- Poll replies are hash-checked, and `check_transaction_status()` only polls `https` URLs on
  `www.paynow.co.zw`.
- Amounts go out with exactly two decimals: three items at 1.10 are sent as `3.30`, not
  `3.3000000000000003`.
- Values are encoded once, so a reference with spaces reaches Paynow as typed. Check any code
  that matched the old `TEST+REF` form.
- Phone numbers are checked and sent in local form, `07XXXXXXXX`.
- Requests time out after 5 seconds to connect and 30 seconds to read, instead of hanging.
  A timeout raises `paynow_zw.TransportError`; a payment is never resent automatically.
- A reply that isn't a Paynow message, such as an HTML error page, raises
  `paynow_zw.UnexpectedResponseError` instead of `KeyError`.
- Python 3.11 or newer is required.
