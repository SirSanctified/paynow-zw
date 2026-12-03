from datetime import timedelta

from celery import shared_task
from django.db import transaction
from django.utils import timezone
from paynow_zw import TransportError

from . import paynow
from .models import PaynowPayment


@shared_task(autoretry_for=(TransportError,), retry_backoff=True, max_retries=5)
def confirm_payment(payment_id: int) -> None:
    """Poll once, and mark paid only if Paynow agrees and the reference and amount match."""
    record = PaynowPayment.objects.get(pk=payment_id)
    status = paynow.get_paynow().poll(record.poll_url)  # the poll URL stored at the start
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
            record.booking.confirmed = True
            record.booking.save(update_fields=["confirmed"])


@shared_task(autoretry_for=(TransportError,), retry_backoff=True, max_retries=5)
def trace_payment(payment_id: int) -> None:
    """Find a payment whose start timed out, by its merchant trace."""
    record = PaynowPayment.objects.get(pk=payment_id)
    status = paynow.get_paynow().trace(record.merchant_trace)
    if status is None:
        record.status = "NotFound"  # Paynow never created it
        record.save(update_fields=["status"])
        return
    record.poll_url = status.poll_url
    record.save(update_fields=["poll_url"])
    confirm_payment.delay(record.pk)


@shared_task
def reconcile_stale_payments() -> None:
    """Every 15 minutes: check payments still pending after 30 minutes."""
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
