# Renew licenses to make revocation effective

## Status

Accepted. This supersedes the lifetime-offline assumption in [ADR 0002](0002-vendor-verify-only-ed25519.md).

## Context

A lifetime offline license keeps working after its key is revoked. Removing a binding in order to move to a new device has the same limitation. Students should be able to start normally without an online check on every launch.

## Decision

Activation and renewal issue signed licenses with 30 days of offline validity. Launch starts the app immediately while the license is valid. When the last successful check-in was at least seven days ago, launch also attempts renewal in the background. The service grants renewal while the binding still exists and the key remains active. A denial takes effect on the next launch. There are no expiry warnings. After expiry the activation dialog attempts to reconnect and offers retry or key entry.

## Consequences

A device that stays offline past the 30-day validity window needs a connection before it can start again. Online devices contact the service about weekly if they launch regularly. Clock rollback is out of scope. Upstream public installers remain unaffected.
