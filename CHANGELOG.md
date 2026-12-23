# Changelog

## Unreleased

- `SB_FORWARDED_ALLOW_IPS`: behind a reverse proxy or load balancer every request came from the
  proxy's address, so all customers shared one rate-limit bucket and one busy visitor could lock
  everyone out. `sbot serve` now takes the customer's address from `X-Forwarded-For` when the
  request comes from a listed proxy.
- CI tests Python 3.11 to 3.14 with every action pinned to a commit and cancels superseded runs.
  Dependabot covers actions, pip and the Dockerfile.
