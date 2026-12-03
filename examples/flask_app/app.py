"""Web checkout and EcoCash payments in Flask with paynow-zw.

Run it with `uv run flask --app app run`, with the PAYNOW_* variables set (see README.md).

The rules it follows: verify every status update, answer Paynow fast and do slow work in the
background, confirm a paid update by polling once and checking the reference and amount against
your own record, and never move a paid payment backwards.
"""

import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from flask import Flask, abort, redirect, request
from paynow_zw import (
    HashMismatchError,
    InvalidRequestError,
    Method,
    Paynow,
    PaynowApiError,
    Status,
    TransportError,
    UnexpectedResponseError,
)
from werkzeug.wrappers import Response

PENDING = {Status.CREATED, Status.SENT}

# Runs a job in the background. In production, use a real queue such as RQ or Celery, so jobs
# survive a restart; a thread pool keeps this example free of other services.
Background = Callable[..., Any]


@dataclass
class PaymentRecord:
    """One payment, as your database would keep it."""

    reference: str
    amount: Decimal
    status: str = "Created"
    paid: bool = False
    poll_url: str = ""
    merchant_trace: str = ""


def create_app(paynow: Paynow | None = None, background: Background | None = None) -> Flask:
    """Build the app. Tests pass their own client and run background jobs straight away."""
    app = Flask(__name__)
    client = paynow or Paynow.from_env()
    run_later = background or ThreadPoolExecutor(max_workers=4).submit
    payments: dict[str, PaymentRecord] = {}  # stands in for your database
    lock = threading.Lock()  # stands in for row locks

    def amount_from(form: dict[str, str]) -> Decimal:
        try:
            return Decimal(form.get("amount", ""))
        except InvalidOperation:
            abort(400, "amount must be a number such as 10.00")

    @app.post("/payments/web")
    def start_web_checkout() -> Response:
        """Send the customer to Paynow's payment page."""
        record = PaymentRecord(f"ORDER-{uuid.uuid4().hex[:8]}", amount_from(request.form))
        payments[record.reference] = record
        payment = client.create_payment(
            record.reference, return_url=request.url_root + f"payments/{record.reference}"
        )
        try:
            payment.add("Order", record.amount)
            init = client.send(payment)
        except (InvalidRequestError, PaynowApiError) as exc:
            record.status = "Error"
            abort(400, str(exc))
        except TransportError:
            # The customer never got Paynow's page, so this payment can't be paid: try again.
            record.status = "Error"
            abort(503, "Paynow didn't answer; please try again")
        record.poll_url = init.poll_url
        return redirect(init.redirect_url or "/")

    @app.post("/payments/ecocash")
    def start_ecocash() -> dict[str, str | None] | tuple[dict[str, str | None], int]:
        """Prompt the customer's phone for an EcoCash payment."""
        record = PaymentRecord(f"ORDER-{uuid.uuid4().hex[:8]}", amount_from(request.form))
        payments[record.reference] = record
        try:
            payment = client.create_payment(record.reference, auth_email=request.form["email"])
            payment.add("Order", record.amount)
            init = client.send_mobile(payment, request.form["phone"], Method.ECOCASH)
        except (InvalidRequestError, PaynowApiError) as exc:
            record.status = "Error"
            abort(400, str(exc))
        except TransportError as exc:
            # Paynow may have created it: keep the trace, and find it later with trace()
            record.merchant_trace = exc.merchant_trace or ""
            return {"reference": record.reference, "instructions": None}, 202
        record.poll_url = init.poll_url
        record.merchant_trace = init.merchant_trace or ""
        return {"reference": record.reference, "instructions": init.instructions}

    @app.post("/payments/paynow/result")
    def paynow_result() -> str:
        try:
            update = client.parse_status_update(request.get_data())  # the raw body
        except (HashMismatchError, UnexpectedResponseError):
            abort(400)
        run_later(record_update, update.reference, update.status)
        return "OK"

    @app.get("/payments/<reference>")
    def payment_status(reference: str) -> dict[str, object]:
        """The return page: your own record, confirmed with one poll if still pending."""
        record = payments.get(reference) or abort(404)
        if not record.paid and record.poll_url and record.status in PENDING:
            confirm(record)
        return {**asdict(record), "amount": str(record.amount)}  # exact, not a float

    def record_update(reference: str, status: Status) -> None:
        with lock:
            record = payments.get(reference)
            if record is None or record.paid:  # unknown, or never move paid backwards
                return
            record.status = status
        if status.is_paid:
            confirm(record)

    def confirm(record: PaymentRecord) -> None:
        status = client.poll(record.poll_url)  # the poll URL stored at the start
        with lock:
            if record.paid:
                return
            record.status = status.status
            record.paid = (
                status.paid
                and status.reference == record.reference
                and status.amount == record.amount
            )

    app.extensions["payments"] = payments
    return app
