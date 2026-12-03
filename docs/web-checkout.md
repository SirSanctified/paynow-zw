# Web checkout

Send the customer to Paynow's payment page, where they choose how to pay, then bring them back
to your site.

## The flow

1. You start the payment with `send()`. Paynow returns a **redirect URL** for the customer and
   a **poll URL** for you.
2. You store the poll URL with the order and redirect the customer.
3. The customer pays on Paynow's page.
4. Paynow posts the outcome to your **result URL**, server to server. This is how you learn the
   payment's status: see [Result URL and polling](result-url.md).
5. Paynow sends the customer back to your **return URL**.

## Start the payment

```python
from decimal import Decimal


def checkout(order):
    payment = paynow.create_payment(order.reference)
    payment.add("Room 4B deposit", Decimal("150.00"))
    payment.add("Cleaning fee", "10.00")  # a str is fine; a float raises TypeError

    init = paynow.send(payment)

    order.poll_url = init.poll_url  # store it: you'll poll it to confirm the payment
    order.save()
    return redirect(init.redirect_url)
```

Paynow shows the item titles to the customer as the payment's description, so never put
anything confidential in them. Amounts are `Decimal`, `str` or `int`, positive, with at most two
decimal places, and paynow-zw sends the total as exactly two decimals.

## Return URL and result URL

These do different jobs, and mixing them up is a common mistake.

| | Result URL | Return URL |
| --- | --- | --- |
| Who calls it | Paynow's server | The customer's browser |
| When | Each time the status changes | Once, after the customer leaves Paynow's page |
| What you do | Verify the update and record it | Show the customer their order |
| Can you trust its data | Yes, after `parse_status_update()` verifies it | No |

The return URL carries nothing you can trust: anyone can open it. On that page, show the
order's status from your database, which your result-URL handler keeps up to date. If no update
has arrived yet, say the payment is being confirmed, and poll once if you need an answer now.

Set both on the client, or per payment, for example to put the order in the return URL:

```python
payment = paynow.create_payment(
    "INV-1001",
    return_url="https://shop.example/orders/1001/paid",
)
```

## Saving the customer's card

!!! note "Not yet tested"
    Built from Paynow's docs and covered by unit tests, but not yet run against Paynow:
    tokenising needs Paynow's approval, which the test merchant doesn't have.

Paynow can return a token for the card the customer paid with, so you can charge it again later
with [`send_token()`](express-checkout.md#saved-cards). Ask support@paynow.co.zw to approve
tokenising for your merchant account first; until then Paynow refuses with *"You are not
permitted to tokenize payment instruments"*.

```python
init = paynow.send(payment, tokenize=True)
```

The status update for the paid payment then carries the token:

```python
update = paynow.parse_status_update(request.body)
if update.paid and update.token:
    save_card(customer, token=update.token, expires=update.token_expiry)
```

Store tokens like passwords: anyone with your integration key and a token can charge the card.
paynow-zw never shows the token in `repr()`. A token lasts up to six months; `token_expiry` is
kept exactly as Paynow sends it.
