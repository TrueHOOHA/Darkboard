# Delivery conventions

How tickets are sliced, documented, and closed in this repo.

- **Docs travel with the behaviour**: a ticket that changes user-visible behaviour updates the relevant README/CONTRIBUTING text in that same ticket. The final docs/example ticket only adds examples, links, and cross-cutting verification. Keep main consistent between tickets instead of deferring user-facing docs to the end.
- **Acceptance criteria self-check**: before committing a ticket, map every acceptance criterion to a test or observed behaviour (and run `scripts/check.py`). Fix missing coverage or behaviour before closing the ticket.
- **Tests for public data stay generic**: privacy/leak tests assert generic properties (no URL schemes, no credential field names, no private addresses) rather than concrete internal endpoints or keys. The sensitive-data scan in `scripts/check.py` enforces this across tracked files.
