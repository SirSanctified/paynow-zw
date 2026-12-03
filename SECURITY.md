# Security policy

## Supported versions

| Version | Supported |
| --- | --- |
| 1.x, latest minor | Yes |
| 0.x | Latest minor only, until 1.0 ships |
| Anything older | No |

## Reporting a vulnerability

Please don't open a public issue. Report privately through GitHub:
https://github.com/SirSanctified/paynow-zw/security/advisories/new

Include the version, what you found, how to reproduce it (against Paynow test mode if it
involves Paynow), and the impact. Never include real integration keys or customer data.

## What happens next

- You get an acknowledgement within 3 working days.
- You get an assessment and a fix plan within 7 days.
- Critical issues are fixed within 14 days; others in the next release.
- We publish a GitHub security advisory, request a CVE when warranted, and credit you unless
  you'd rather not be named.

## Scope

In scope: this library's code, examples and release pipeline. For example, a way to get a
forged status update accepted, a poll-URL check that can be bypassed, secrets in logs, or a
supply-chain weakness.

Out of scope: Paynow's own service and the official `paynow` SDK. Report those to Paynow at
support@paynow.co.zw.
