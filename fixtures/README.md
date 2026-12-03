# Fixtures

JSON test vectors that define how paynow-zw talks to Paynow. The Python package's contract tests
(`python/tests/contract/test_fixtures.py`) run every case here, and the TypeScript port will run
the same files.

| Folder | Covers |
| --- | --- |
| `hashing/` | Hash generation and verification |
| `initiate/` | Web checkout requests and replies |
| `express/` | Express checkout requests and replies, per method |
| `status_update/` | Result-URL posts and poll replies |
| `trace/` | Finding an express checkout by its merchant trace |

## Format

Each fixture is one JSON file, named for what it proves in kebab-case
(`status-update-tampered-amount.json`):

```json
{
  "name": "Paynow's worked example",
  "description": "What the case proves, and where its values come from.",
  "operation": "make_hash",
  "integration_key": "3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977",
  "input": { "fields": [["id", "1201"], ["reference", "TEST REF"]] },
  "expected": { "hash": "2A03…" }
}
```

- `operation` says what to run, and decides the shape of `input` and `expected` (table below).
  A runner fails on an operation it doesn't know.
- Message fields are always a list of `[key, value]` string pairs, in message order, with values
  URL-decoded. Never a JSON object: the hash depends on order.
- Keys keep the letter case Paynow uses (`Status`, `BrowserUrl`, `Hash`).

| Operation | `input` | `expected` |
| --- | --- | --- |
| `make_hash` | `fields`: the message without its hash | `hash`: 128 uppercase hex characters |
| `verify_hash` | `fields`: the received message, hash included | `valid`: `true` or `false` |
| `build_web_request` | `config`, `payment`, and `tokenize` (default `false`) | `url`, `fields`, `body` |
| `build_express_request` | `config`, `payment`, `phone`, `method`, `merchant_trace` | `url`, `fields`, `body` |
| `parse_web_reply` | `body` | `result` or `error` |
| `parse_express_reply` | `body`, `merchant_trace`, and `method` (default `ecocash`) | `result` or `error` |
| `parse_status` | `body`: a status update or poll reply | `result` or `error` |
| `build_token_request` | `config`, `payment`, `token`, `method`, `merchant_trace` | `url`, `fields`, `body` |
| `build_otp_request` | `config`, `otp_url`, `otp` | `url`, `fields`, `body`, or `error` |
| `build_trace_request` | `config`, `merchant_trace` | `url`, `fields`, `body` |
| `parse_trace_reply` | `body` | `result` (`null` for NotFound) or `error` |

Shapes used above:

- `config`: `integration_id`, and optionally `result_url` and `return_url`. The key is the
  fixture's `integration_key`.
- `payment`: `reference`, `items` as `[title, amount]` pairs with amounts as strings, and
  optionally `auth_email`, `result_url` and `return_url`.
- `result`: the parsed fields to compare, in snake_case. Amounts are strings (`"150.00"`), statuses
  are spelled as Paynow spells them (`"Awaiting Delivery"`), and a missing value is `null`. Fields
  not listed aren't compared. An InnBucks result has an `innbucks` object with `authorization_code`,
  `expires_at` (ISO 8601 with its UTC offset, or `null`) and `deep_link`; an O'mari one has an `omari` object with `otp_reference` and `otp_url`.
- `error`: `type` is one of `invalid_request`, `api_error`, `hash_mismatch` or
  `unexpected_response`; `message`, when given, must match exactly.

New operations are added to this table with their first fixture.

## Rules

- Use only Paynow's published example key, `3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977`, never a real
  one. The contract tests enforce this.
- Only `paynow-worked-example.json` comes from Paynow. The other hashes were computed by the
  Python implementation after it matched that example.
- Never change what an existing fixture means; add a new one.
