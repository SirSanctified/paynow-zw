# Result URL and polling

Learn reliably when a payment is paid: verify Paynow's status updates, confirm the important
ones, and catch anything that went missing.

## How a payment's status reaches you

```mermaid
sequenceDiagram
    participant C as Customer
    participant A as Your app
    participant P as Paynow
    A->>P: send() or send_mobile()
    P-->>A: poll URL (and redirect URL)
    C->>P: pays
    P->>A: status update to your result URL
    A->>A: parse_status_update(): verify the hash
    A-->>P: 200 OK
    A->>P: poll(poll_url), once, for a paid update
    P-->>A: verified status
    A->>A: check reference and amount, then fulfil
```

## Handle the result URL

Paynow posts each status change to your result URL. Anyone can post to that URL, so verify
every update before believing it:

```python
from paynow_zw import HashMismatchError


def paynow_result(request):
    try:
        update = paynow.parse_status_update(request.body)  # the raw body, as bytes
    except HashMismatchError:
        return HttpResponseBadRequest()  # forged or changed: change nothing
    record_update(update)
    return HttpResponse("OK")
```

Pass the **raw request body**. The hash depends on the order of the fields, and a framework's
parsed form may not keep it. A mapping works too, if it keeps the order Paynow sent.

Make the handler safe to run more than once:

- **Paynow retries.** It resends an update up to ten times while your handler returns an
  error, so the same update can arrive more than once.
- **Answer fast.** Record the update and return `200 OK`; do slow work, such as fulfilling the
  order, in the background.
- **Never move a paid payment backwards.** Lock the payment's row while you update it, and
  ignore updates for a payment you've already marked paid.
- **Keep the verified message.** Storing `update.raw` gives you an audit trail.

## Confirm paid updates

Paynow advises polling once to confirm an important status update, such as a paid one, before
you release goods or a booking:

```python
status = paynow.poll(order.poll_url)  # the poll URL you stored when the payment started
if status.paid and status.reference == order.reference and status.amount == order.amount:
    fulfil(order)
```

Check the reference and amount against **your own order**, not only the update. Paynow's hash
covers the fields' values joined together with no separator, so it doesn't fix where one field
ends and the next begins: a signed update for `BK-1` paying `10.00` has the same hash as one for
`BK-11` paying `0.00`. Comparing with your stored order closes that gap.

Use the poll URL you stored when the payment started, rather than the one in the update.

## Polling

`poll()` asks Paynow for a payment's current status, once, and verifies the reply.

- **Don't poll in a loop.** Paynow asks merchants to poll only to confirm an important update,
  or before deleting an old transaction. paynow-zw never polls on its own.
- **Connection errors are retried for you.** `poll()` retries connection errors and 5xx replies
  up to three times, waiting 0.5, 1 and 2 seconds.
- **Only Paynow's URLs.** `poll()` refuses any URL that isn't `https` on `www.paynow.co.zw`, so
  a forged poll URL can't answer "Paid".

## Catch what went missing

Updates can go missing, for example while your site is down for longer than Paynow keeps
retrying. Run a job every 15 minutes or so that looks for payments still pending after half an
hour:

- If you have the payment's poll URL, `poll()` it once.
- If you don't, because starting an express checkout timed out, use
  [`trace()`](errors.md#after-a-timeout) with its merchant trace.

[Framework guides](guides.md) has a full Celery version.

## Statuses

| Status | Meaning | `paid` |
| --- | --- | --- |
| `Paid` | Paid; funds arrive at the next settlement | `True` |
| `Awaiting Delivery` | Paid, held until you confirm delivery | `True` |
| `Delivered` | Delivery confirmed; funds held for a 24-hour window | `True` |
| `Created` | Created, not yet paid | `False` |
| `Sent` | With the customer or their wallet, not yet paid | `False` |
| `Cancelled` | Cancelled; start a new payment to try again | `False` |
| `Disputed` | Disputed by the customer; funds held | `False` |
| `Refunded` | Refunded to the customer | `False` |

`status` is a `Status`, which compares as Paynow spells it (`update.status == "Paid"`), and
lookups ignore letter case. A message with any other status raises `UnexpectedResponseError`.
