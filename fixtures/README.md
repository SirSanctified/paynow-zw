# Fixtures

JSON test vectors that define how paynow-zw talks to Paynow. The Python package's contract tests
run every case here, and the TypeScript port will run the same files.

Each fixture is one JSON file holding a name, the inputs, the exact ordered fields and wire body
expected, the integration key, and the expected hash or parsed result. The exact schema is written
here with the first fixture.

| Folder | Covers |
| --- | --- |
| `hashing/` | Hash generation and verification |
| `initiate/` | Web checkout requests and replies |
| `express/` | Express checkout requests and replies, per method |
| `status_update/` | Result-URL posts and poll replies |

Rules:

- Use only Paynow's published example key, `3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977`, never a real one.
- Never change what an existing fixture means; add a new one.
