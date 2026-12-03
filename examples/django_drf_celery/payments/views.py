import uuid

from django.db import transaction
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from paynow_zw import (
    HashMismatchError,
    InvalidRequestError,
    Method,
    PaynowApiError,
    TransportError,
    UnexpectedResponseError,
)
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import paynow, tasks
from .models import Booking, PaynowPayment

PENDING = ("Created", "Sent")


@api_view(["POST"])
def pay_with_ecocash(request: Request, booking_id: int) -> Response:
    """Prompt the customer's phone to pay the booking's deposit."""
    booking = get_object_or_404(Booking, pk=booking_id)
    record = PaynowPayment.objects.create(
        booking=booking,
        reference=f"BK-{booking.pk}-{uuid.uuid4().hex[:6]}",
        amount=booking.deposit,
    )
    client = paynow.get_paynow()
    try:
        payment = client.create_payment(record.reference, auth_email=request.data["email"])
        payment.add(f"Booking {booking.pk} deposit", record.amount)
        init = client.send_mobile(payment, request.data["phone"], Method.ECOCASH)
    except (InvalidRequestError, PaynowApiError) as exc:
        record.status = "Error"
        record.save(update_fields=["status"])
        return Response({"error": str(exc)}, status=400)
    except TransportError as exc:
        # Paynow may have created it: keep the trace for the reconciliation job
        record.merchant_trace = exc.merchant_trace or ""
        record.save(update_fields=["merchant_trace"])
        return Response({"reference": record.reference, "status": "checking"}, status=202)
    record.poll_url = init.poll_url
    record.merchant_trace = init.merchant_trace or ""
    record.save(update_fields=["poll_url", "merchant_trace"])
    return Response({"reference": record.reference, "instructions": init.instructions})


@csrf_exempt
@require_POST
def paynow_result(request: HttpRequest) -> HttpResponse:
    """Paynow's status updates: verified, recorded under a row lock, and answered fast."""
    try:
        update = paynow.get_paynow().parse_status_update(request.body)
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
                transaction.on_commit(lambda: tasks.confirm_payment.delay(record.pk))
    return HttpResponse("OK")


@require_GET
def payment_status(request: HttpRequest, reference: str) -> JsonResponse:
    """The return page: your own record, confirmed with one poll if still pending."""
    record = get_object_or_404(PaynowPayment, reference=reference)
    if not record.paid and record.poll_url and record.status in PENDING:
        tasks.confirm_payment(record.pk)
        record.refresh_from_db()
    return JsonResponse(
        {
            "reference": record.reference,
            "status": record.status,
            "paid": record.paid,
            "amount": str(record.amount),
            "booking_confirmed": record.booking.confirmed,
        }
    )
