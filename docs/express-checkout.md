# Express checkout

Take payment without sending the customer away from your site: they approve it on their phone,
in their wallet's app, or with a saved card.

## What every method shares

- **The payment needs an `auth_email`.** In test mode it must be a login email of your Paynow
  account; live, use the customer's email.
- **Store the merchant trace.** paynow-zw sends a unique `merchant_trace` with every express
  checkout and returns it as `init.merchant_trace`. If a request times out, it's how you find
  the payment with [`trace()`](errors.md#after-a-timeout).
- **Store the poll URL.** `init.poll_url` is how you confirm the outcome.
- **The outcome arrives later,** at your result URL. See [Result URL and polling](result-url.md).
- **Nothing is ever resent automatically,** so a customer is never asked to pay twice.

Phone numbers can be given as `07XXXXXXXX`, `2637XXXXXXXX` or `+2637XXXXXXXX`, with spaces,
hyphens or brackets; paynow-zw sends the local form, `07XXXXXXXX`.

## EcoCash and OneMoney

The customer gets a USSD prompt on their phone and approves the payment with their PIN.

```python
from paynow_zw import Method

payment = paynow.create_payment("INV-1001", auth_email="tendai@example.com")
payment.add("Room 4B deposit", "150.00")

init = paynow.send_mobile(payment, "0771234567", Method.ECOCASH)  # or Method.ONEMONEY
order.poll_url = init.poll_url
order.merchant_trace = init.merchant_trace
show_customer(init.instructions)  # what to do on their phone
```

If the customer can't pay, Paynow refuses straight away and `send_mobile()` raises
`PaynowApiError` with Paynow's message, such as *"Insufficient balance"*. Show the customer
`exc.message`.

!!! note "OneMoney: not yet tested"
    OneMoney works exactly like EcoCash, but hasn't been run against Paynow, because it isn't
    enabled on the test integration.

## InnBucks

!!! note "Not yet tested"
    Built from Paynow's docs and covered by unit tests, but not yet run against Paynow: Paynow
    refuses InnBucks while an integration is in test mode.

The customer approves the payment in the InnBucks app, with a code you show them.

```python
init = paynow.send_mobile(payment, "0771234567", Method.INNBUCKS)
code = init.innbucks
show_customer(
    code.authorization_code,  # to type in the app, or show as a QR code
    code.deep_link,  # a link that opens the payment in the InnBucks app
    code.expires_at,  # when the code stops working, in Harare time (UTC+2)
)
```

paynow-zw doesn't draw QR codes: any QR library can make one from `authorization_code`.
`expires_at` is `None` if Paynow's expiry text couldn't be read; the text is still in
`init.raw`.

## O'mari

!!! note "Not yet tested"
    Built from Paynow's docs and covered by unit tests, but not yet run against Paynow, because
    O'mari isn't enabled on the test integration.

Paynow texts the customer a one-time code, and you send it back.

```python
init = paynow.send_mobile(payment, "0781234567", Method.OMARI)
order.otp_url = init.omari.otp_url  # store it: the code arrives in a later request
ask_customer_for_code(init.omari.otp_reference)  # matches the reference in their SMS
```

Then, when the customer enters the code:

```python
status = paynow.submit_otp(order.otp_url, code_from_customer)  # or submit_otp(init, ...)
```

A wrong code raises `PaynowApiError`. Five wrong codes cancel the payment, so `submit_otp()` is
never retried. paynow-zw only sends the code to Paynow's own host, so a stored OTP URL that has
been tampered with can't leak it.

## Saved cards

!!! note "Not yet tested"
    Built from Paynow's docs and covered by unit tests, but not yet run against Paynow: card
    tokens need Paynow's approval, which the test merchant doesn't have.

Charge a Visa/Mastercard or Zimswitch card saved from an earlier
[web checkout with `tokenize=True`](web-checkout.md#saving-the-customers-card).

```python
init = paynow.send_token(payment, saved_card.token, Method.VISA_MASTERCARD)  # or ZIMSWITCH
```

Ask support@paynow.co.zw to approve card tokens for your merchant account first; until then
Paynow refuses with *"The use of tokenized transactions is not permitted for your merchant"*.
[Testing your integration](testing.md#test-card-tokens) lists Paynow's test tokens.

## In async code

`AsyncPaynow` has the same methods; await the ones that talk to Paynow:

```python
from paynow_zw import AsyncPaynow

async with AsyncPaynow.from_env() as paynow:
    init = await paynow.send_mobile(payment, "0771234567", Method.ECOCASH)
```
