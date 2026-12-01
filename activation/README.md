# RC MetaStudio activation

A gated release asks for an activation key on first use. It binds the key to an anonymous device fingerprint and stores a signed license in the user's local application data. The app starts offline for up to 30 days after a successful check-in. Once a check-in is at least seven days old, launch starts a renewal in the background. Students can keep using the same key and device as long as the license remains active. An OS reinstall or change in the OS device identifier can require a reset.

The gate is a courtesy lock. Recipients can modify, build and redistribute the GPL-covered source under the upstream license. Each gated release tag points to the source used to build its packages, with an upstream tag commit as its parent. Include that source and the required GPL and other notices when distributing the binaries. The packaged upstream qualification commands retain their automation bypass.

## Set up staging and production

Install Node.js (Wrangler requires Node 20 or later), Python, and GitHub CLI. Use a private directory outside the repository with access limited to you. Keep an encrypted backup of both Worker secret files and the owner ledgers.

1. In `activation/worker`, run `npm ci` and `npx wrangler login`. Enable your account's workers.dev hostname. Run `npx wrangler d1 create rcms-activation-staging` and `npx wrangler d1 create rcms-activation-production`. Replace the respective placeholder D1 IDs in `wrangler.toml`. The top-level D1 binding is for local testing.
2. Apply the migrations with `npx wrangler d1 migrations apply rcms-activation-staging --remote --env staging`. Repeat for `rcms-activation-production` with `--env production`.
3. From the repo root, run `node activation/scripts/worker_secrets.mjs staging /private/staging.secrets.json --generate-only`. Repeat with `production` and a different file. The script prints the raw 32-byte public key as hex and the key ID. Run each command again with `--upload` to stream the HMAC secret, signing key and renewal verification keys to Wrangler. If Wrangler prompts to create the named Worker first, deploy it before uploading and rerun `--upload`. Verify you are operating on the intended Cloudflare account and named environment. The Worker returns 503 until its secrets are configured.
4. In `activation/worker`, run `npx wrangler deploy --env staging` and `npx wrangler deploy --env production`. Use the production workers.dev URL followed by `/v1/activate` for `WORKER_URL` in `activation/license.py`. Add the production public key as `"rcms-2026-01": bytes.fromhex("…")` to `TRUSTED_KEYS`. Commit the endpoint, database IDs and production public key. Staging public keys stay outside the shipped trust store.
5. Set the downstream repository variables `RCMS_STAGING_URL` (full HTTPS endpoint) and `RCMS_STAGING_PUBLIC_KEY` (raw hex). Set the repository secret `RCMS_STAGING_HMAC_SECRET_B64` to the staging secret only. Run **Gated staging activation** on master. Each runner issues a throwaway staging key privately for its own device.
6. Run `python activation/scripts/apple_secrets.py` from a private terminal. It prompts for six values and sends them to this repository via `gh secret set` on stdin. The certificate prompt accepts base64 or a .p12 path. Leave the keychain password empty to generate it. Use `--dry-run` to list the names and destination.
7. In GitHub's fine-grained personal access token settings, select `AliSalman-et-al` as the resource owner and `rc-metastudio-gated` as the only repository. Grant **Contents** and **Workflows** read/write access. Save the token in the downstream repository's **Settings → Secrets and variables → Actions** as `RCMS_UPSTREAM_SYNC_TOKEN`. The sync workflow uses its GitHub Actions token to report issues. [Creating a fine-grained personal access token](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens#creating-a-fine-grained-personal-access-token)

The Worker rate limits by source IP to approximately 30 activation and renewal requests combined per minute per edge location. D1 stores key IDs, fingerprints and activation, check-in and revocation times. The Worker never logs request bodies or credentials. Check Cloudflare request and CPU usage after deployment. [Workers rate limiting](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/)

## Issue, find, reset and revoke

Run `activation/rcms-admin` on macOS or Linux, `activation\rcms-admin.cmd` on Windows, or `python -m activation.admin` from the repository root. Put `--env staging` or `--env production` before the subcommand. The CLI prompts for the environment's HMAC secret for `issue` and `key`, or reads `RCMS_STAGING_HMAC_SECRET_B64` or `RCMS_PRODUCTION_HMAC_SECRET_B64` from the process environment. Avoid shell traces, shared terminals and transcripts when issuing or regenerating keys.

| Subcommand | Operation |
| --- | --- |
| `issue --count 2 --to "First recipient" --to "Second recipient"` | Generate keys offline, record their IDs and recipients, and print keys in issuance order. Email each key individually. |
| `key KEY_ID` | Regenerate the display key from its ID and the environment's secret. |
| `find recipient` | Find IDs by case-insensitive text in the ledger. |
| `status KEY_ID` | Inspect activation and revocation timestamps in D1. Empty timestamps mean D1 has no corresponding record. |
| `reset KEY_ID` | Remove the device binding. The old device is denied at its next renewal, and the key can activate a replacement. |
| `revoke KEY_ID` | Permanently deny activation and renewal. For transfer, revoke and issue a replacement key. |

Commands with `KEY_ID` also accept the full key. Prefer the ID to keep the key out of shell history. `status`, `reset` and `revoke` use Wrangler's configured Cloudflare credentials by default. Append `--local` to use the local Worker database. For local testing with an isolated Wrangler state directory, set `RCMS_LOCAL_D1_STATE` to the same path as Wrangler's `--persist-to`.

The ledger defaults to `~/RCMS-Licensing/ledger-staging.csv` or `~/RCMS-Licensing/ledger-production.csv`. Override the path with `RCMS_STAGING_LEDGER` or `RCMS_PRODUCTION_LEDGER`, pointing outside this repository. The ledger contains key IDs, recipients and issuance times. Back up the ledger and HMAC secret together. If printing keys is interrupted after an issue run, recover the IDs with `find` and regenerate with `key`. If an interrupted write leaves a `.lock` or `.tmp`, first ensure no issue process is running. The main CSV contains the last committed ledger. Move the leftover files aside privately before retrying.

Reset and revoke cut off the old device at its next renewal. On a device that launches the app while online, renewal is due within seven days of the last successful check-in. An offline license permits new launches for at most 30 days from that check-in. A denial during background renewal leaves the current session running and shows the inactive state on the next launch. There is no warning before expiry. After expiry the app reconnects on launch, and the recipient can retry or enter a key. Direct recipients who need help to contactresearchconsultancy@gmail.com.

The Worker accepts `POST /v1/renew` over HTTPS with an `application/json` body up to 2 KiB. Send `{"license": {"kid": "...", "payload": "...", "signature": "..."}}` using the stored envelope object. The Worker accepts expired signed licenses for an active device binding and returns a fresh signed envelope. A missing or revoked binding returns a generic HTTP 403.

## Release and distribute

Keep the upstream organization and application names unchanged and keep every previously shipped `kid` in `TRUSTED_KEYS`. Changing either name moves the cached license path and prompts every student to activate again. Removing a historical `kid` forces students with licenses signed by that key to reactivate.

1. Ensure production endpoint and verifier keys are committed and the staging matrix passed. Confirm users upgrading from a pre-activation package have received instructions and a key.
2. Run **Build gated release** on downstream master with an upstream stable tag, for example `v0.7.1`. The workflow applies the activation overlay to that tag in a separate build checkout, then uses the tag's package scripts and version. Downstream master tracks the upstream PyInstaller specs. On each target the workflow checks the fresh activation dialog, starts the bundled R worker and analyzes a shipped sample. The Apple silicon DMG uses upstream's Developer ID signing, notarization and stapling steps and also checks sample startup via LaunchServices. Windows and Linux remain unsigned.
3. Review the three qualification artifacts and the release checksums. The workflow publishes to `gated-v0.7.1` (or the equivalent requested upstream version) only after all target checks pass. Download the exact Windows ZIP, macOS DMG and Linux tarball from the downstream release. Verify them against `SHA256SUMS`, copy those files and the checksums to Drive, and include the downstream release link for corresponding source. Check the uploaded files' checksums and share links with recipients.
4. Review the weekly **Gated upstream sync** result. The workflow opens or updates one issue per failure type. For conflicts, use the affected paths in the issue to resolve the merge on downstream master. For missing tokens or rejected pushes, check the token setup above and rerun the sync.

## Rotation and retirement

For signing-key rotation, run the secret script with `--generate-only NEW_KID` and a new backup path. Copy the active HMAC secret from the current private backup into the new backup before uploading it. Ship and distribute a client version that trusts both public keys before switching the Worker's `RCMS_SIGNING_KID` and private key. Before upload, add `previous_public_keys` to the new private backup as an object mapping all previous key IDs to their raw hex public keys. The setup script includes these with the new public key so the Worker can renew licenses signed before the rotation. Rotate during a maintenance window because separate changes to the keys and identifier can temporarily interrupt activation or renewal. Clients need the new verification key before they can accept the resulting licenses. Keep the current HMAC secret during signing rotation. Replacing the HMAC secret invalidates all outstanding keys from the old secret for future redemption, including keys needed for reset. Reissue them under the new secret.

Before retiring the endpoint, tell users how long first activation and resets will remain available. Existing installations can start offline until the current license expires, at most 30 days after the last successful check-in. Preserve source tags and release notices and keep protected backups of the ledgers and secrets according to the owner's retention policy.

## Local verification

The [local evidence and rerun instructions](evidence/2026-12-01-renewal/README.md) cover strict typing, Worker typing, RFC 8032 vectors, the local Worker and D1, and the signing interop fixture. Local tests create isolated throwaway secrets and state outside this checkout.
