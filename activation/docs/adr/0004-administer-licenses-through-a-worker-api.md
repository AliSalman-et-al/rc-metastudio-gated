# Administer licenses through a token-protected Worker API

## Status

Accepted. Supersedes the issuance and storage decisions in [ADR 0001](0001-use-self-verifying-activation-keys.md). The existing key format, HMAC derivation and renewal rules stay in use.

## Context

Several admins issue keys from different computers. The Cloudflare owner needs to grant and remove access centrally. Offline issuance and a local CSV ledger share the HMAC secret across computers and leave admins without a common record.

## Decision

Use D1 as the source of truth for keys, activations, check-ins, revocations, admins and audit events. Store recipient names and email addresses in D1 with their workshop and issue history. This reverses the earlier decision to keep names in a separate ledger. D1 enforces one non-revoked key per normalized email and workshop.

Issue keys on the Worker and keep the HMAC secret in Worker configuration, with the owner's protected recovery backup. Redemption requires a valid tag and an active D1 key. Admins authenticate with individual random 256-bit bearer tokens. D1 stores their SHA-256 hashes. Issuing or looking up a full key leaves an audit event, and ordinary list and search results contain only the key ID.

Reserve admin management to the Cloudflare owner. The owner's script uses Wrangler and their existing Cloudflare login. Removing an admin disables their token while preserving historical attribution.

## Consequences

Issuance and regeneration require connectivity to the Worker and D1. The public Worker gains an admin endpoint that needs authentication, rate limiting and maintenance. D1 now holds personal information and needs restricted access and protected backups. Admins can work without Cloudflare membership or access to the HMAC secret.
