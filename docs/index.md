# paynow-zw

Take payments through [Paynow Zimbabwe](https://www.paynow.co.zw) from Python: web checkout,
EcoCash, OneMoney, InnBucks, O'mari and saved cards, with every message from Paynow hash-checked.

!!! warning "Unofficial"
    paynow-zw is an independent, community-maintained library. It is not affiliated with or
    endorsed by Paynow Zimbabwe or its owners. The name Paynow is used only to say which service
    it talks to.

## Install

```bash
pip install paynow-zw        # or: uv add paynow-zw
```

It needs Python 3.11 or newer, and its only dependency is [httpx](https://www.python-httpx.org).

## Quickstart (test mode)

```python
from decimal import Decimal

from paynow_zw import Method, Paynow

# Reads PAYNOW_INTEGRATION_ID, PAYNOW_INTEGRATION_KEY, PAYNOW_RESULT_URL, PAYNOW_RETURN_URL
paynow = Paynow.from_env()

payment = paynow.create_payment("INV-1001", auth_email="you@example.com")
payment.add("Test item", Decimal("1.00"))

# 0771111111 is Paynow's test number that ends in Paid
init = paynow.send_mobile(payment, "0771111111", Method.ECOCASH)
print(init.instructions, init.poll_url)

# In your result-URL handler: raises HashMismatchError if the post is forged
update = paynow.parse_status_update(request_body)
print(update.status, update.paid)
```

In test mode, `auth_email` must be a login email of your Paynow account.
[Getting started](getting-started.md) walks through it step by step.

## What it supports

| Feature | Status |
| --- | --- |
| [Web checkout](web-checkout.md) (redirect) | Yes |
| [EcoCash](express-checkout.md#ecocash-and-onemoney) | Yes |
| [OneMoney](express-checkout.md#ecocash-and-onemoney) | Not yet tested |
| [InnBucks](express-checkout.md#innbucks): code, expiry and app deep link | Not yet tested |
| [O'mari](express-checkout.md#omari), including the OTP step | Not yet tested |
| [Card tokenising](web-checkout.md#saving-the-customers-card) on web checkout | Not yet tested |
| [Visa/Mastercard and Zimswitch tokens](express-checkout.md#saved-cards) | Not yet tested |
| [Result-URL verification and polling](result-url.md) | Yes |
| [`trace()`](errors.md#after-a-timeout) to find an express checkout after a timeout | Yes |
| Sync and async clients (`Paynow`, `AsyncPaynow`) | Yes |
| Full type hints | Yes |
| [`paynow_zw.compat`](migrating.md), a one-import switch from the official `paynow` package | Yes |

**Not yet tested** means built from Paynow's docs and covered by unit tests, but not yet run
against Paynow. Test mode refuses InnBucks, and OneMoney, O'mari and card tokens must first be
enabled for the merchant; tokenising also needs Paynow's approval.

## Why paynow-zw

- It checks the hash on every message from Paynow, including result-URL posts and poll replies.
- Money is `Decimal`, sent with exactly two decimal places.
- It never resends a payment after a timeout; `trace()` tells you what happened.
- Moving from the official `paynow` package is one import. [Why another SDK?](why.md) has the
  details.
