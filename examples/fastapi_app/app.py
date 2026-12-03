"""EcoCash payments in FastAPI with paynow-zw's AsyncPaynow.

Run it with `uv run uvicorn app:app --reload`, with the PAYNOW_* variables set (see README.md).

The rules it follows: verify every status update, answer Paynow fast and do slow work in the
background, confirm a paid update by polling once and checking the reference and amount against
your own record, and never move a paid payment backwards.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from decimal import Decimal

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from paynow_zw import (
    AsyncPaynow,
    HashMismatchError,
    InvalidRequestError,
    Method,
    PaynowApiError,
    Status,
    StatusResponse,
    TransportError,
    UnexpectedResponseError,
)
from pydantic import BaseModel

PENDING = {Status.CREATED, Status.SENT}


@dataclass
class PaymentRecord:
    """One payment, as your database would keep it."""

    reference: str
    amount: Decimal
    status: str = "Created"
    paid: bool = False
    poll_url: str = ""
    merchant_trace: str = ""


class Store:
    """An in-memory store standing in for your database; the lock stands in for row locks."""

    def __init__(self) -> None:
        self.payments: dict[str, PaymentRecord] = {}
        self.lock = asyncio.Lock()


class StartPayment(BaseModel):
    phone: str
    email: str
    amount: Decimal


def create_app(paynow: AsyncPaynow | None = None) -> FastAPI:
    """Build the app. Tests pass their own client; otherwise it's read from the environment."""
    store = Store()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with paynow or AsyncPaynow.from_env() as client:
            app.state.paynow = client
            yield

    app = FastAPI(lifespan=lifespan)

    def client(request: Request) -> AsyncPaynow:
        paynow: AsyncPaynow = request.app.state.paynow
        return paynow

    @app.post("/payments")
    async def start_payment(
        body: StartPayment, request: Request, response: Response
    ) -> dict[str, str | None]:
        record = PaymentRecord(reference=f"ORDER-{uuid.uuid4().hex[:8]}", amount=body.amount)
        store.payments[record.reference] = record
        paynow = client(request)
        try:
            payment = paynow.create_payment(record.reference, auth_email=body.email)
            payment.add("Order", record.amount)
            init = await paynow.send_mobile(payment, body.phone, Method.ECOCASH)
        except (InvalidRequestError, PaynowApiError) as exc:
            record.status = "Error"
            raise HTTPException(status_code=400, detail=str(exc)) from None
        except TransportError as exc:
            # Paynow may have created it: keep the trace, and find it later with trace()
            record.merchant_trace = exc.merchant_trace or ""
            response.status_code = 202
            return {"reference": record.reference, "instructions": None}
        record.poll_url = init.poll_url
        record.merchant_trace = init.merchant_trace or ""
        return {"reference": record.reference, "instructions": init.instructions}

    @app.post("/payments/paynow/result")
    async def paynow_result(request: Request, tasks: BackgroundTasks) -> Response:
        paynow = client(request)
        try:
            update = paynow.parse_status_update(await request.body())  # no network: not awaited
        except (HashMismatchError, UnexpectedResponseError):
            return Response(status_code=400)
        tasks.add_task(record_update, paynow, update)
        return Response("OK")

    @app.get("/payments/{reference}")
    async def payment_status(reference: str, request: Request) -> dict[str, object]:
        """What a return page shows: your own record, confirmed with one poll if still pending."""
        record = store.payments.get(reference)
        if record is None:
            raise HTTPException(status_code=404)
        if not record.paid and record.poll_url and record.status in PENDING:
            await confirm(client(request), record)
        return {**asdict(record), "amount": str(record.amount)}  # exact, not a float

    async def record_update(paynow: AsyncPaynow, update: StatusResponse) -> None:
        async with store.lock:
            record = store.payments.get(update.reference)
            if record is None or record.paid:  # unknown, or never move paid backwards
                return
            record.status = update.status
        if update.paid:
            await confirm(paynow, record)

    async def confirm(paynow: AsyncPaynow, record: PaymentRecord) -> None:
        status = await paynow.poll(record.poll_url)  # the poll URL stored at the start
        async with store.lock:
            if record.paid:
                return
            record.status = status.status
            record.paid = (
                status.paid
                and status.reference == record.reference
                and status.amount == record.amount
            )

    app.state.store = store
    return app


app = create_app()
