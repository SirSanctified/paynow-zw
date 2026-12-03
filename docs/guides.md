# Framework guides

Wire paynow-zw into Django with DRF and Celery, FastAPI, or Flask, following the same rules in
each: answer Paynow fast, do slow work in the background, check the amount, and never move a
paid payment backwards.

The code here shows the payment parts; names like `Booking`, `fulfil()` and `get_payment()`
stand for your own models and functions. Complete, runnable apps with tests are in
[`examples/`](https://github.com/SirSanctified/paynow-zw/tree/main/examples) on GitHub.

## Django, DRF and Celery

One client per process, created when Django loads:

```python
# payments/paynow.py
from paynow_zw import Paynow

paynow = Paynow.from_env()
```

A model that records each payment:

```python
# payments/models.py
from django.db import models


class PaynowPayment(models.Model):
    reference = models.CharField(max_length=64, unique=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=32, default="Created")
    paid = models.BooleanField(default=False)
    poll_url = models.URLField(blank=True)
    merchant_trace = models.CharField(max_length=32, blank=True)
    paynow_reference = models.CharField(max_length=64, blank=True)
    last_message = models.TextField(blank=True)  # the raw, verified message
    updated_at = models.DateTimeField(auto_now=True)
```

Start an EcoCash payment from a DRF view:

```python
# payments/views.py
import uuid

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.response import Response

from paynow_zw import InvalidRequestError, Method, PaynowApiError, TransportError

from .models import PaynowPayment
from .paynow import paynow


@api_view(["POST"])
def start_ecocash(request, booking_id):
    booking = get_object_or_404(Booking, pk=booking_id, user=request.user)
    record = PaynowPayment.objects.create(
        reference=f"BK-{booking.pk}-{uuid.uuid4().hex[:6]}", amount=booking.deposit
    )
    payment = paynow.create_payment(record.reference, auth_email=request.user.email)
    payment.add(f"Booking {booking.pk} deposit", record.amount)
    try:
        init = paynow.send_mobile(payment, request.data["phone"], Method.ECOCASH)
    except (InvalidRequestError, PaynowApiError) as exc:
        record.status = "Error"
        record.save(update_fields=["status"])
        return Response({"error": str(exc)}, status=400)
    except TransportError as exc:
        # Paynow may have created it: keep the trace for the reconciliation job
        record.merchant_trace = exc.merchant_trace or ""
        record.save(update_fields=["merchant_trace"])
        return Response({"status": "checking"}, status=202)
    record.poll_url = init.poll_url
    record.merchant_trace = init.merchant_trace or ""
    record.save(update_fields=["poll_url", "merchant_trace"])
    return Response({"instructions": init.instructions})
```

The result URL, verified and idempotent:

```python
# payments/views.py
from django.db import transaction
from django.http import HttpResponse, HttpResponseBadRequest
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from paynow_zw import HashMismatchError, UnexpectedResponseError

from .tasks import confirm_payment


@csrf_exempt
@require_POST
def paynow_result(request):
    try:
        update = paynow.parse_status_update(request.body)
    except (HashMismatchError, UnexpectedResponseError):
        return HttpResponseBadRequest()
    with transaction.atomic():
        record = get_object_or_404(
            PaynowPayment.objects.select_for_update(), reference=update.reference
        )
        if not record.paid:  # never move a paid payment backwards
            record.status = update.status
            record.paynow_reference = update.paynow_reference
            record.last_message = request.body.decode()
            record.save()
            if update.paid:
                transaction.on_commit(lambda: confirm_payment.delay(record.pk))
    return HttpResponse("OK")
```

Confirm paid updates in Celery, checking the reference and amount against your own record:

```python
# payments/tasks.py
from celery import shared_task
from django.db import transaction

from paynow_zw import TransportError

from .models import PaynowPayment
from .paynow import paynow


@shared_task(autoretry_for=(TransportError,), retry_backoff=True, max_retries=5)
def confirm_payment(payment_id):
    record = PaynowPayment.objects.get(pk=payment_id)
    status = paynow.poll(record.poll_url)
    with transaction.atomic():
        record = PaynowPayment.objects.select_for_update().get(pk=payment_id)
        if record.paid:
            return
        record.status = status.status
        record.paid = (
            status.paid and status.reference == record.reference and status.amount == record.amount
        )
        record.save()
    if record.paid:
        fulfil(record.reference)


@shared_task(autoretry_for=(TransportError,), retry_backoff=True, max_retries=5)
def trace_payment(payment_id):
    record = PaynowPayment.objects.get(pk=payment_id)
    status = paynow.trace(record.merchant_trace)
    if status is None:
        record.status = "NotFound"  # Paynow never created it
        record.save(update_fields=["status"])
        return
    record.poll_url = status.poll_url
    record.save(update_fields=["poll_url"])
    confirm_payment.delay(record.pk)
```

Catch anything that went missing, every 15 minutes with Celery beat:

```python
# payments/tasks.py
from datetime import timedelta

from django.utils import timezone


@shared_task
def reconcile_stale_payments():
    stale = PaynowPayment.objects.filter(
        paid=False,
        status__in=["Created", "Sent"],
        updated_at__lt=timezone.now() - timedelta(minutes=30),
    )
    for record in stale:
        if record.poll_url:
            confirm_payment.delay(record.pk)
        elif record.merchant_trace:
            trace_payment.delay(record.pk)
```

```python
# settings.py
CELERY_BEAT_SCHEDULE = {
    "reconcile-paynow": {
        "task": "payments.tasks.reconcile_stale_payments",
        "schedule": 15 * 60,
    },
}
```

The return-URL view shows the status from `PaynowPayment`, never from the query string.

## FastAPI

Use `AsyncPaynow`, opened and closed with the app:

```python
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, Request, Response

from paynow_zw import AsyncPaynow, HashMismatchError, StatusResponse, UnexpectedResponseError


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with AsyncPaynow.from_env() as paynow:
        app.state.paynow = paynow
        yield


app = FastAPI(lifespan=lifespan)


@app.post("/payments/paynow/result")
async def paynow_result(request: Request, tasks: BackgroundTasks) -> Response:
    paynow: AsyncPaynow = request.app.state.paynow
    try:
        update = paynow.parse_status_update(await request.body())  # not awaited: no network
    except (HashMismatchError, UnexpectedResponseError):
        return Response(status_code=400)
    tasks.add_task(record_update, paynow, update)
    return Response("OK")


async def record_update(paynow: AsyncPaynow, update: StatusResponse) -> None:
    payment = await get_payment(update.reference)  # your storage
    if payment is None or payment.paid:
        return
    await save_status(payment, update.status)
    if update.paid:
        status = await paynow.poll(payment.poll_url)
        if (
            status.paid
            and status.reference == payment.reference
            and status.amount == payment.amount
        ):
            await mark_paid_and_fulfil(payment)
```

## Flask

Use `Paynow`, and hand slow work to a queue such as RQ:

```python
from flask import Flask, abort, request

from paynow_zw import HashMismatchError, Paynow, UnexpectedResponseError

app = Flask(__name__)
paynow = Paynow.from_env()


@app.post("/payments/paynow/result")
def paynow_result():
    try:
        update = paynow.parse_status_update(request.get_data())
    except (HashMismatchError, UnexpectedResponseError):
        abort(400)
    queue.enqueue(record_update, update.reference, update.paid)
    return "OK"


def record_update(reference: str, paid: bool) -> None:  # runs in the worker
    payment = get_payment(reference)
    if payment is None or payment.paid or not paid:
        return
    status = paynow.poll(payment.poll_url)
    if status.paid and status.reference == payment.reference and status.amount == payment.amount:
        mark_paid_and_fulfil(payment)
```

In every framework, pass the raw request body to `parse_status_update()`: the hash depends on
the order of the fields, which a parsed form may not keep.
