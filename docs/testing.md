# Testing your integration

Paynow's test mode lets you run real requests without moving money. A new integration starts in
test mode; in it, express checkout's `auth_email` must be a login email of your Paynow merchant
account.

## Test phone numbers

These work for EcoCash and OneMoney in test mode. Each payment starts as `Sent`; the timings
are what paynow-zw's live tests see, which is slower than Paynow's docs say.

| Number | Result |
| --- | --- |
| `0771111111` | `Paid` after about 10 seconds (Paynow's docs say 5) |
| `0772222222` | `Paid` after about 40 seconds (Paynow's docs say 30) |
| `0773333333` | `Cancelled` after about 40 seconds |
| `0774444444` | Refused at once: `send_mobile()` raises `PaynowApiError("Insufficient balance")` |

The reply's `instructions` names the test case, for example
`This is a test transaction. Test Case: Success`.

InnBucks can't be tested this way: Paynow refuses it with
`PaynowApiError("The ID specified is currently in test mode. This is not permitted for remote InnBucks transactions")`
until the integration is live.

Paynow publishes no test numbers for O'mari. Once it's enabled on your integration, a test
payment returns an OTP reference, and a wrong code sent with `submit_otp()` is refused.

A wallet must be enabled on your integration. If it isn't, Paynow refuses the payment with
`PaynowApiError("The specified ID does not have any ACTIVE 'onemoney' payment method")`.

Test mode can't post status updates to a result URL on your laptop, so confirm outcomes by
polling after the delays above.

## Test card tokens

Paynow publishes these for `send_token()`:

| Token | Visa/Mastercard (`vmc`) | Zimswitch |
| --- | --- | --- |
| Success | `{11111111-1111-1111-1111-111111111111}` | 32 ones |
| Pending | The same with 2s | 32 twos |
| Cancelled | The same with 3s | 32 threes |
| Insufficient balance | The same with 4s | 32 fours |

Card tokens and tokenising need Paynow's approval for your merchant account first; ask
support@paynow.co.zw. Until then Paynow refuses them with `PaynowApiError("The use of tokenized
transactions is not permitted for your merchant")`, or `"You are not permitted to tokenize
payment instruments"` for `send(payment, tokenize=True)`.

## Running paynow-zw's own live tests

The live tests in `python/tests/live/` call Paynow test mode and are skipped by a plain
`uv run pytest`. They read only these variables, so a live integration's keys can't be used by
accident:

| Variable | What it holds |
| --- | --- |
| `PAYNOW_TEST_INTEGRATION_ID` | A test-mode integration ID |
| `PAYNOW_TEST_INTEGRATION_KEY` | Its integration key |
| `PAYNOW_TEST_AUTH_EMAIL` | A login email of that merchant account |

Put them in `python/.env`, which git ignores, and run:

```bash
cd python
uv run --env-file .env pytest -m live
```

In CI they come from the `paynow-test` environment's secrets.
