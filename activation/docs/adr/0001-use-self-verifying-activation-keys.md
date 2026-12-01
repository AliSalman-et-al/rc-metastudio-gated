# Use self-verifying activation keys

## Status

The key format and HMAC derivation remain accepted. [ADR 0004](0004-administer-licenses-through-a-worker-api.md) supersedes offline issuance, tag-only redemption, owner access to the issuance secret, and the recipient ledger.

## Context

The owner issues and emails activation keys manually. Pre-registering hashed keys couples issuance to the availability of D1 and requires write credentials for routine issuance.

## Decision

Give each activation key a random key ID and an 80-bit HMAC tag. Keep separate staging and production secrets. The Worker authenticates the key at redemption and records the first device. The owner's ledger holds recipient assignments and key IDs.

## Consequences

Issuance and regeneration work offline. D1 credentials are only required for administration and deployment. The Worker and the owner both hold the HMAC secret, and compromise permits unauthorized issuance. Rotation requires coordinating issuance and redemption for outstanding keys. The format and authentication rules are difficult to revise once keys have reached recipients.
