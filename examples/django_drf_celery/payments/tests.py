"""The whole booking-payment flow against a fake Paynow. Run with `python manage.py test`."""

import hashlib
from datetime import timedelta
from decimal import Decimal
from unittest import mock
from urllib.parse import parse_qsl, urlencode

import httpx
from django.test import TestCase
from django.utils import timezone
from paynow_zw import Paynow

from .models import Booking, PaynowPayment
from .tasks import reconcile_stale_payments

KEY = "3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977"  # Paynow's published example key
POLL_URL = "https://www.paynow.co.zw/Interface/CheckPayment/?guid=test"


def signed(fields: list[tuple[str, str]], key: str = KEY) -> str:
    """Sign a message the way Paynow does: values in order, then the key, SHA-512."""
    joined = "".join(value for _, value in fields) + key.lower()
    digest = hashlib.sha512(joined.encode()).hexdigest().upper()
    return urlencode([*fields, ("hash", digest)])


def status_message(reference: str, status: str = "Paid", amount: str = "150.00") -> str:
    return signed(
        [
            ("reference", reference),
            ("amount", amount),
            ("paynowreference", "1169"),
            ("pollurl", POLL_URL),
            ("status", status),
        ]
    )


class FakePaynow:
    def __init__(self) -> None:
        self.reference = ""
        self.poll_status = "Paid"
        self.poll_amount = "150.00"
        self.timeout_express = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/interface/remotetransaction":
            self.reference = dict(parse_qsl(request.content.decode()))["reference"]
            if self.timeout_express:
                raise httpx.ReadTimeout("slow")
            reply = [("status", "Ok"), ("instructions", "Dial *151#"), ("pollurl", POLL_URL)]
            return httpx.Response(200, text=signed(reply))
        if request.url.path == "/interface/trace":
            return httpx.Response(200, text=status_message(self.reference, "Sent"))
        return httpx.Response(
            200, text=status_message(self.reference, self.poll_status, self.poll_amount)
        )


class BookingPaymentTests(TestCase):
    def setUp(self) -> None:
        self.paynow = FakePaynow()
        client = Paynow(
            "1201",
            KEY,
            result_url="https://rooms.example/payments/paynow/result",
            return_url="https://rooms.example/return",
            http_client=httpx.Client(transport=httpx.MockTransport(self.paynow)),
        )
        patcher = mock.patch("payments.paynow.get_paynow", return_value=client)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.booking = Booking.objects.create(title="Room 4B", deposit=Decimal("150.00"))

    def start(self) -> PaynowPayment:
        response = self.client.post(
            f"/bookings/{self.booking.pk}/pay/ecocash",
            {"phone": "0771111111", "email": "you@example.com"},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["instructions"], "Dial *151#")
        return PaynowPayment.objects.get(reference=response.json()["reference"])

    def post_update(self, body: str) -> int:
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                "/payments/paynow/result", body, content_type="application/x-www-form-urlencoded"
            )
        return response.status_code

    def test_a_paid_update_confirms_the_booking(self) -> None:
        record = self.start()
        self.assertEqual(record.poll_url, POLL_URL)
        self.assertEqual(len(record.merchant_trace), 32)

        self.assertEqual(self.post_update(status_message(record.reference)), 200)

        record.refresh_from_db()
        self.booking.refresh_from_db()
        self.assertTrue(record.paid)
        self.assertTrue(self.booking.confirmed)
        self.assertIn("hash=", record.last_message)

    def test_a_forged_update_is_refused_and_changes_nothing(self) -> None:
        record = self.start()
        forged = status_message(record.reference).replace("hash=", "hash=0")
        self.assertEqual(self.post_update(forged), 400)
        self.assertEqual(self.post_update(f"reference={record.reference}&status=Paid"), 400)
        record.refresh_from_db()
        self.assertFalse(record.paid)
        self.assertEqual(record.status, "Created")

    def test_a_different_amount_from_paynow_does_not_confirm(self) -> None:
        self.paynow.poll_amount = "0.01"
        record = self.start()
        self.post_update(status_message(record.reference))
        record.refresh_from_db()
        self.booking.refresh_from_db()
        self.assertFalse(record.paid)
        self.assertFalse(self.booking.confirmed)

    def test_a_paid_payment_never_moves_backwards(self) -> None:
        record = self.start()
        self.post_update(status_message(record.reference))
        self.post_update(status_message(record.reference, "Cancelled"))
        record.refresh_from_db()
        self.assertTrue(record.paid)
        self.assertEqual(record.status, "Paid")

    def test_an_update_for_an_unknown_payment_is_404(self) -> None:
        self.assertEqual(self.post_update(status_message("NOT-OURS")), 404)

    def test_the_status_page_polls_once_while_pending(self) -> None:
        self.paynow.poll_status = "Sent"
        record = self.start()
        self.assertEqual(self.client.get(f"/payments/{record.reference}").json()["status"], "Sent")
        self.paynow.poll_status = "Paid"
        state = self.client.get(f"/payments/{record.reference}").json()
        self.assertTrue(state["paid"])
        self.assertTrue(state["booking_confirmed"])

    def test_a_timed_out_payment_is_found_by_the_reconciliation_job(self) -> None:
        self.paynow.timeout_express = True
        response = self.client.post(
            f"/bookings/{self.booking.pk}/pay/ecocash",
            {"phone": "0771111111", "email": "you@example.com"},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 202)
        record = PaynowPayment.objects.get(reference=response.json()["reference"])
        self.assertEqual(record.poll_url, "")
        self.assertEqual(len(record.merchant_trace), 32)

        PaynowPayment.objects.filter(pk=record.pk).update(
            updated_at=timezone.now() - timedelta(hours=1)
        )
        reconcile_stale_payments()

        record.refresh_from_db()
        self.assertEqual(record.poll_url, POLL_URL)
        self.assertTrue(record.paid)
