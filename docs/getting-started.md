# Getting started

Set up paynow-zw and take your first, simulated payment in Paynow's test mode.

## 1. Install

```bash
pip install paynow-zw        # or: uv add paynow-zw
```

## 2. Get your integration ID and key

In your Paynow merchant account, create an integration. Paynow gives it an **integration ID**
and an **integration key**.

Keep the key secret, like a password: anything signed with it is trusted as coming from you, and
it's how paynow-zw knows a message really came from Paynow. Put it in an environment variable or
a secrets manager, never in your code or repository.

## 3. Understand test mode

A new integration starts in **test mode**: payments are simulated and no money moves. Paynow
publishes [test phone numbers and card tokens](testing.md) that pay, wait, cancel or fail on
cue. While you're in test mode, express checkout's `auth_email` must be a login email of your
Paynow merchant account.

## 4. Configure a client

`Paynow.from_env()` reads four environment variables:

| Variable | What it holds | Required |
| --- | --- | --- |
| `PAYNOW_INTEGRATION_ID` | Your integration ID | Yes |
| `PAYNOW_INTEGRATION_KEY` | Your integration key | Yes |
| `PAYNOW_RESULT_URL` | Where Paynow posts status updates | For starting payments |
| `PAYNOW_RETURN_URL` | Where Paynow sends the customer after web checkout | For starting payments |

```python
from paynow_zw import Paynow

paynow = Paynow.from_env()
```

Or pass them yourself:

```python
paynow = Paynow(
    "12345",
    "your-integration-key",
    result_url="https://shop.example/payments/paynow/result",
    return_url="https://shop.example/payments/return",
)
```

Create one client when your app starts and reuse it: it keeps its HTTP connections open
between requests. Use it as a context manager, or call `close()`, when you're done with it. For
asyncio, `AsyncPaynow` has the same methods, awaited.

## 5. Take a test payment

This sends an EcoCash payment to Paynow's test number that always succeeds, then polls once to
see the result.

```python
import time
from decimal import Decimal

from paynow_zw import Method, Paynow

with Paynow.from_env() as paynow:
    # In test mode, auth_email must be a login email of your Paynow account
    payment = paynow.create_payment("TEST-1", auth_email="you@example.com")
    payment.add("Test item", Decimal("1.00"))

    init = paynow.send_mobile(payment, "0771111111", Method.ECOCASH)
    print(init.instructions)  # This is a test transaction. Test Case: Success

    time.sleep(15)  # test mode takes about 10 seconds to mark it paid
    status = paynow.poll(init.poll_url)
    print(status.status, status.paid)  # Paid True
```

In a real app you don't sleep and poll: Paynow posts the outcome to your result URL. [Result URL
and polling](result-url.md) shows how to handle it.

## 6. Go live

1. Build your result-URL handler and test it. Paynow must be able to reach the URL over HTTPS.
2. Ask Paynow to take your integration out of test mode.
3. Use real customers' emails as `auth_email`, and real phone numbers.
4. Ask Paynow to enable each payment method you want, such as OneMoney, InnBucks, O'mari or
   saved cards.

## Next

- [Web checkout](web-checkout.md): send the customer to Paynow's payment page.
- [Express checkout](express-checkout.md): take payment without leaving your site.
- [Errors and retries](errors.md): what can go wrong, and what to do.
