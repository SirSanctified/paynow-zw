# FastAPI example

EcoCash payments in FastAPI with `AsyncPaynow`: start a payment, handle Paynow's status updates
at the result URL, and confirm paid ones before trusting them.

Payments are kept in memory to keep the example short; in your app, they belong in your
database, with a row lock where this example uses `asyncio.Lock`.

## Run it

```bash
cd examples/fastapi_app
export PAYNOW_INTEGRATION_ID=...        # a test-mode integration
export PAYNOW_INTEGRATION_KEY=...
export PAYNOW_RESULT_URL=https://your-tunnel.example/payments/paynow/result
export PAYNOW_RETURN_URL=https://your-tunnel.example/return
uv run uvicorn app:app --reload
```

Start a payment with Paynow's test number that ends in Paid. In test mode, `email` must be a
login email of your Paynow account:

```bash
curl -X POST localhost:8000/payments -H 'content-type: application/json' \
  -d '{"phone": "0771111111", "email": "you@example.com", "amount": "1.00"}'
```

Paynow can only reach your result URL if it's public, for example through a tunnel. Without
one, check the status page, which polls Paynow once while the payment is pending:

```bash
curl localhost:8000/payments/ORDER-xxxxxxxx
```

## What to look at

| Route | What it shows |
| --- | --- |
| `POST /payments` | Starting an EcoCash payment; storing the poll URL and merchant trace; keeping the trace after a timeout |
| `POST /payments/paynow/result` | Verifying an update, answering fast, and doing the rest in a background task |
| `GET /payments/{reference}` | A return page: your own record, confirmed by one poll if still pending |

`confirm()` marks a payment paid only if Paynow's poll says paid and the reference and amount
match the stored record, and nothing moves a paid payment backwards.

## Test it

```bash
uv run pytest
```

The tests run the whole flow against a fake Paynow, including forged updates and a polled
amount that doesn't match.
