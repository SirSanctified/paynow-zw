# paynow-zw

Typed, tested Python client for [Paynow Zimbabwe](https://www.paynow.co.zw): web checkout,
EcoCash, OneMoney, InnBucks, O'mari and saved card tokens, with every message hash-checked.

[![PyPI](https://img.shields.io/pypi/v/paynow-zw)](https://pypi.org/project/paynow-zw/)
[![Python](https://img.shields.io/pypi/pyversions/paynow-zw)](https://pypi.org/project/paynow-zw/)
[![CI](https://github.com/SirSanctified/paynow-zw/actions/workflows/ci.yml/badge.svg)](https://github.com/SirSanctified/paynow-zw/actions/workflows/ci.yml)
[![Coverage](https://codecov.io/gh/SirSanctified/paynow-zw/graph/badge.svg)](https://codecov.io/gh/SirSanctified/paynow-zw)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/SirSanctified/paynow-zw/badge)](https://scorecard.dev/viewer/?uri=github.com/SirSanctified/paynow-zw)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue)](https://github.com/SirSanctified/paynow-zw/blob/main/LICENSE)

> **Unofficial.** paynow-zw is an independent, community-maintained library. It is not
> affiliated with or endorsed by Paynow Zimbabwe or its owners.

## Install

```bash
pip install paynow-zw        # or: uv add paynow-zw
```

## Quickstart (test mode)

```python
from decimal import Decimal

from paynow_zw import Method, Paynow

# Reads PAYNOW_INTEGRATION_ID, PAYNOW_INTEGRATION_KEY, PAYNOW_RESULT_URL, PAYNOW_RETURN_URL
paynow = Paynow.from_env()

payment = paynow.create_payment("INV-1001", auth_email="[your Paynow login email]")
payment.add("Test item", Decimal("1.00"))

# 0771111111 is Paynow's test number that succeeds after 5 seconds
init = paynow.send_mobile(payment, "0771111111", Method.ECOCASH)
print(init.instructions, init.poll_url)

# In your result-URL handler: raises HashMismatchError if the post is forged
update = paynow.parse_status_update(request_body)
print(update.status, update.paid)
```

## What it supports

| Feature | Status |
| --- | --- |
| Web checkout (redirect) | Yes |
| EcoCash | Yes |
| OneMoney | Not yet tested |
| InnBucks: code, expiry and app deep link | Not yet tested |
| O'mari, including the OTP step | Not yet tested |
| Card tokenising on web checkout | Not yet tested |
| Visa/Mastercard and Zimswitch tokens | Not yet tested |
| Result-URL verification and polling | Yes |
| `trace()` to find an express checkout after a timeout | Yes |
| Sync and async clients (`Paynow`, `AsyncPaynow`) | Yes |
| Full type hints | Yes |
| `paynow_zw.compat`, a one-import switch from the official `paynow` package | Yes |

**Not yet tested** means built from Paynow's docs and covered by unit tests, but not yet run
against Paynow. Test mode refuses InnBucks, and OneMoney, O'mari and card tokens must first be
enabled for the merchant; tokenising also needs Paynow's approval.

## Why paynow-zw

- It checks the hash on every message from Paynow, including result-URL posts and poll replies.
- Money is `Decimal`, sent with exactly two decimal places.
- It never resends a payment after a timeout; `trace()` tells you what happened.
- Moving from the official `paynow` package is one import:
  `from paynow_zw.compat import Paynow`.

## Documentation

Full docs: https://sirsanctified.github.io/paynow-zw

- [Getting started](https://sirsanctified.github.io/paynow-zw/getting-started/)
- [Express checkout](https://sirsanctified.github.io/paynow-zw/express-checkout/)
- [Result URL and polling](https://sirsanctified.github.io/paynow-zw/result-url/)
- [Testing your integration](https://sirsanctified.github.io/paynow-zw/testing/)
- [Django, FastAPI and Flask guides](https://sirsanctified.github.io/paynow-zw/guides/)
- [Migrating from paynow](https://sirsanctified.github.io/paynow-zw/migrating/)

## Contributing

Issues and pull requests are welcome; read [CONTRIBUTING.md](https://github.com/SirSanctified/paynow-zw/blob/main/CONTRIBUTING.md) first.
Found a security problem? Follow [SECURITY.md](https://github.com/SirSanctified/paynow-zw/blob/main/SECURITY.md) and don't open a public issue.

## Licence

MIT, copyright 2026 Pritchard Mambambo.
