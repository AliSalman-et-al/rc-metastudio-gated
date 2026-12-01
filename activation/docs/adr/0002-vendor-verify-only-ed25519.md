# Vendor verify-only Ed25519

## Status

Accepted. [ADR 0003](0003-renew-licenses.md) supersedes the lifetime-offline assumption.

## Context

The desktop verifies signed licenses on Windows, macOS and Linux. The release overlay needs to work with the upstream package metadata and locked dependencies.

## Decision

Implement RFC 8032 verification in the downstream Python package using the standard library. Use Web Crypto for Worker signing. Test RFC 8032 vectors, invalid encodings and Worker-to-Python interoperability.

## Consequences

The overlay keeps upstream dependency metadata and lockfile intact. The release SBOM does not acquire a new third-party runtime package. The downstream owns the verifier and its review. Secret signing operations remain in the Worker.
