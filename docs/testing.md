# Testing your integration

Paynow's test mode lets you run real requests without moving money. A new integration starts in
test mode; in it, express checkout's `auth_email` must be a login email of your Paynow merchant
account.

## Test phone numbers

These work for EcoCash and OneMoney in test mode:

| Number | Result |
| --- | --- |
| `0771111111` | Paid after about 5 seconds |
| `0772222222` | Paid after about 30 seconds |
| `0773333333` | Cancelled by the customer |
| `0774444444` | Insufficient balance |

Test mode can't post status updates to a result URL on your laptop, so confirm outcomes with one
`poll()` after the delay above.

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
