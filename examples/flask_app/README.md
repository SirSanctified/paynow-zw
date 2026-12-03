# Flask example

Web checkout and EcoCash payments in Flask with `Paynow`: start a payment, handle Paynow's
status updates at the result URL, and confirm paid ones before trusting them.

Payments are kept in memory and background jobs run in a thread pool, to keep the example free
of other services. In your app, payments belong in your database, with a row lock where this
example uses `threading.Lock`, and jobs belong in a real queue such as RQ or Celery, so they
survive a restart.

## Run it

```bash
cd examples/flask_app
export PAYNOW_INTEGRATION_ID=...        # a test-mode integration
export PAYNOW_INTEGRATION_KEY=...
export PAYNOW_RESULT_URL=https://your-tunnel.example/payments/paynow/result
export PAYNOW_RETURN_URL=https://your-tunnel.example/return
uv run flask --app app run
```

Start an EcoCash payment with Paynow's test number that ends in Paid. In test mode, `email`
must be a login email of your Paynow account:

```bash
curl -X POST localhost:5000/payments/ecocash \
  -d phone=0771111111 -d email=you@example.com -d amount=1.00
```

Or start a web checkout, which redirects to Paynow's payment page:

```bash
curl -i -X POST localhost:5000/payments/web -d amount=1.00
```

Paynow can only reach your result URL if it's public, for example through a tunnel. Without
one, check the status page, which polls Paynow once while the payment is pending:

```bash
curl localhost:5000/payments/ORDER-xxxxxxxx
```

## What to look at

| Route | What it shows |
| --- | --- |
| `POST /payments/web` | Starting a web checkout, with the status page as the return URL |
| `POST /payments/ecocash` | Starting an EcoCash payment; keeping the merchant trace after a timeout |
| `POST /payments/paynow/result` | Verifying the raw body, answering fast, and queueing the rest |
| `GET /payments/<reference>` | A return page: your own record, confirmed by one poll if still pending |

`confirm()` marks a payment paid only if Paynow's poll says paid and the reference and amount
match the stored record, and nothing moves a paid payment backwards.

## Test it

```bash
uv run pytest
```
