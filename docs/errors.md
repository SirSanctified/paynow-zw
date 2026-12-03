# Errors and retries

Know what each error means, what paynow-zw already retried, and what to do next.

## The exception tree

Every error paynow-zw raises is a `PaynowError`, so one `except` catches them all:

```text
PaynowError
├── InvalidRequestError      caught before sending: bad amount, phone, URL or OTP, no auth_email
├── PaynowApiError           Paynow replied status=Error; .message holds Paynow's words
├── HashMismatchError        a message failed verification; treat it as forged
├── UnexpectedResponseError  the reply wasn't a Paynow message (HTML error page, missing fields)
└── TransportError           timeout or connection failure; carries merchant_trace
```

A float amount raises the built-in `TypeError` instead, because it's a programming error rather
than a bad request.

## What to do for each

| Error | Typical cause | What to do |
| --- | --- | --- |
| `InvalidRequestError` | A zero or over-precise amount, a phone number paynow-zw can't read, a missing `auth_email` for express checkout, a poll URL that isn't Paynow's | Fix the input. Nothing was sent. It's also a `ValueError`. |
| `PaynowApiError` | Paynow refused: insufficient balance, a wrong O'mari code, a method not enabled for you | Show the customer `exc.message`, or fix your setup. |
| `HashMismatchError` | A status update or reply that was forged, changed, or signed with another key | In a result-URL handler, answer 400 and change nothing. Check your integration key. |
| `UnexpectedResponseError` | An HTTP error page from Paynow, or a reply with missing or malformed fields | Try again later; for a status, poll later. |
| `TransportError` | A timeout or a failed connection | See [After a timeout](#after-a-timeout). |

Error messages never contain your integration key, so they're safe to log.

## What paynow-zw retries

| Call | Retried | Why |
| --- | --- | --- |
| `poll()`, `trace()` | Up to three times, after 0.5, 1 and 2 seconds, on connection errors and 5xx replies | Reading a status twice does no harm. |
| `send()`, `send_mobile()`, `send_token()` | Never | A second request could create a second payment. |
| `submit_otp()` | Never | Five wrong codes cancel an O'mari payment. |

A read timeout isn't retried even for `poll()` and `trace()`, because each attempt can take up
to 30 seconds. Timeouts default to 5 seconds to connect and 30 seconds to read or write; change
them with `timeout=`.

## After a timeout

When starting a payment times out, Paynow may or may not have created it. paynow-zw never
resends it, because the customer could end up paying twice.

**For express checkout**, the `TransportError` carries the merchant trace that was sent. Ask
Paynow what happened:

```python
from paynow_zw import Method, TransportError

try:
    init = paynow.send_mobile(payment, phone, Method.ECOCASH)
except TransportError as exc:
    order.merchant_trace = exc.merchant_trace  # store it, then check
    status = paynow.trace(exc.merchant_trace)
    if status is None:
        ...  # Paynow never created it: safe to send again
    else:
        order.poll_url = status.poll_url  # it exists: carry on as if send_mobile() had worked
```

`trace()` returns `None` only when Paynow answers that it has no such payment; that answer is
signed and verified like any other. If `trace()` itself fails, keep the merchant trace and try
again later, for example from a [reconciliation job](result-url.md#catch-what-went-missing).

**For web checkout**, the customer never received Paynow's payment page, so the payment can't
have been paid, and you can start it again. Paynow's trace only finds express checkouts.
