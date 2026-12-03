# Django, DRF and Celery example

A booking whose deposit is paid with EcoCash, in Django with Django REST Framework and Celery:
start the payment, handle Paynow's status updates at the result URL, confirm paid ones in a
task, and find payments whose updates went missing with a Celery beat job.

## Run it

```bash
cd examples/django_drf_celery
export PAYNOW_INTEGRATION_ID=...        # a test-mode integration
export PAYNOW_INTEGRATION_KEY=...
export PAYNOW_RESULT_URL=https://your-tunnel.example/payments/paynow/result
export PAYNOW_RETURN_URL=https://your-tunnel.example/return
uv run python manage.py migrate
uv run python manage.py shell -c \
  "from payments.models import Booking; print(Booking.objects.create(title='Room 4B', deposit='1.00').pk)"
uv run python manage.py runserver
```

Pay the booking's deposit with Paynow's test number that ends in Paid. In test mode, `email`
must be a login email of your Paynow account:

```bash
curl -X POST localhost:8000/bookings/1/pay/ecocash -H 'content-type: application/json' \
  -d '{"phone": "0771111111", "email": "you@example.com"}'
```

Paynow can only reach your result URL if it's public, for example through a tunnel. Without
one, check the status page, which polls Paynow once while the payment is pending:

```bash
curl localhost:8000/payments/BK-1-xxxxxx
```

Celery tasks run inline here, so you don't need a broker. In production, run a worker and beat
with a real broker:

```bash
export CELERY_TASK_ALWAYS_EAGER=0 CELERY_BROKER_URL=redis://localhost:6379/0
uv run celery -A config worker --beat
```

## What to look at

| File | What it shows |
| --- | --- |
| `payments/paynow.py` | One client per process, from the environment |
| `payments/views.py` | Starting a payment and keeping its merchant trace after a timeout; the result-URL view with a row lock; a return page |
| `payments/tasks.py` | Confirming a paid update by polling once and checking the reference and amount; `trace()` for timed-out payments; the reconciliation job |
| `config/settings.py` | The Celery beat schedule |

A payment is marked paid only if Paynow's poll says paid and the reference and amount match the
stored record, and nothing moves a paid payment backwards.

## Test it

```bash
uv run python manage.py test
```
