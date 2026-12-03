# Security

See the rules paynow-zw follows to keep payments safe, and the ones your app has to follow.

Found a security problem? Please report it privately, as
[SECURITY.md](https://github.com/SirSanctified/paynow-zw/blob/main/SECURITY.md) explains, never
in a public issue.

## What paynow-zw does for you

**Verify before use.** Every message from Paynow with a hash is checked before any field is
read, and a mismatch raises `HashMismatchError`. Anyone can post to your result URL, so an
unverified "Paid" means nothing. The comparison runs in constant time.

**Refuse unsigned messages.** A status update without a hash is treated as forged. Only Paynow's
error replies, which carry no hash, are accepted unsigned, and they're never treated as
success. Even trace's "not found" answer is verified, so a forged one can't trick you into
charging a customer twice.

**Post only to Paynow.** `poll()` and `submit_otp()` accept only `https` URLs on
`www.paynow.co.zw`, with no other port and no credentials. You often store these URLs and pass
them back later; if one were changed, a forged poll URL could answer "Paid", and a forged OTP
URL could steal an O'mari code.

**Never follow redirects.** A redirect could lead a request off Paynow's host, so any redirect
is reported as an error, even if you pass your own HTTP client that follows them.

**Never resend a payment.** Starting a payment is never retried. After a timeout, the error
carries the merchant trace, and [`trace()`](errors.md#after-a-timeout) tells you whether Paynow
created the payment. Resending blindly could charge a customer twice.

**Always send a merchant trace.** Every express checkout and card payment gets a unique trace,
`uuid4().hex`, unless you pass your own. Without one, a timed-out payment can't be found.

**Retry only what's safe.** `poll()` and `trace()` retry connection errors and 5xx replies up
to three times. `submit_otp()` is never retried, because five wrong codes cancel an O'mari
payment.

**Exact money.** Amounts are `Decimal`, positive, with at most two decimal places, and go out as
`160.00`. Floats raise `TypeError`: with floats, three items at 1.10 total
3.3000000000000003.

**Hash raw values, encode once.** The hash is taken over the values as they are, and the request
body is form-encoded in one pass, so what you hash is exactly what Paynow reads.

**Time out.** Requests give up after 5 seconds to connect and 30 seconds to read or write, so an
unreachable Paynow can't hang your workers.

**Keep secrets out of sight.** The integration key never appears in `repr()` or in error
messages, and neither do card tokens or a payment's customer email. paynow-zw doesn't log.

**Read phone numbers carefully.** It accepts `07XXXXXXXX`, `2637XXXXXXXX` and `+2637XXXXXXXX`,
sends the local form, and refuses anything else before a request is made.

## What your app has to do

**Keep the integration key secret.** Anyone who has it can sign messages that paynow-zw will
trust. Keep it in an environment variable or a secrets manager, never in code or logs.

**Make result-URL handlers idempotent.** Paynow resends an update up to ten times while your
handler fails. Lock the payment's row, store the verified message, and never move a paid
payment back to pending. See [Result URL and polling](result-url.md).

**Confirm paid updates, and check them against your order.** Poll once after a paid update, as
Paynow advises, and check the reference and amount match the order you stored before releasing
goods or a booking. Paynow's hash doesn't fix where one field ends and the next begins, so
comparing with your own record matters.

**Don't trust the return URL.** Anyone can open it. Show the status your result-URL handler
recorded instead of anything in its query string.

**Don't put secrets in item titles.** They become the payment's description, which Paynow shows
the customer.

**Store card tokens like passwords.** With your integration key, a token can charge the card.

**Leave TLS verification on.** httpx verifies Paynow's certificate by default. If your network
needs its own certificate authority, add it rather than turning verification off:

```python
import ssl

import httpx

from paynow_zw import Paynow

context = ssl.create_default_context(cafile="/etc/ssl/certs/company-ca.pem")
paynow = Paynow.from_env(http_client=httpx.Client(verify=context, timeout=30.0))
```
