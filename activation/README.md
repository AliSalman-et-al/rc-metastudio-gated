# RC MetaStudio activation

A gated release asks for an activation key on first use. It binds the key to an anonymous device fingerprint and stores a signed license in the user's local application data. The app starts offline for up to 30 days after a successful check-in. Once a check-in is at least seven days old, launch starts a renewal in the background. Students can keep using the same key and device as long as the license remains active. An OS reinstall or change in the OS device identifier can require a reset.

The gate is a courtesy lock. Recipients can modify, build and redistribute the GPL-covered source under the upstream license. Each gated release tag points to the source used to build its packages, with an upstream tag commit as its parent. Include that source and the required GPL and other notices when distributing the binaries. The packaged upstream qualification commands retain their automation bypass.

## Admin quick start

### Install Python and save the script

- **Windows.** Get a Python 3.10 or newer installer from [Python for Windows](https://www.python.org/downloads/windows/). Run it, select **Add python.exe to PATH** if offered, and complete the installation. Open PowerShell and run `py --version`.
- **macOS.** Get a Python 3.10 or newer macOS installer from [Python for macOS](https://www.python.org/downloads/macos/). Open the downloaded package and follow the installer. In Finder, open **Applications → Python 3.x** and double-click **Install Certificates.command**. Open Terminal and run `python3 --version`.

Save [rcms-admin.py](https://raw.githubusercontent.com/AliSalman-et-al/rc-metastudio-gated/master/activation/admin/rcms-admin.py) in a private folder, for example `RCMS-License-Admin` in your home folder. If your GitHub account cannot download the file, ask the owner for a copy. Keep the folder out of shared or synced drives such as OneDrive, iCloud Drive or Google Drive.

Open PowerShell or Terminal and use `cd` to enter that folder. On Windows, run `py rcms-admin.py setup`. On macOS, run `python3 rcms-admin.py setup`. Paste the token the owner sent, then press Enter. The token stays hidden while you paste it. Setup verifies your name and saves the token in `.env` beside the script. If the owner provided an additional URL setting, save that line in `.env` before running setup. If your token leaks, ask the owner to remove your old admin entry and add a new one, then run setup again.

### Work with students

Run `py rcms-admin.py` on Windows or `python3 rcms-admin.py` on macOS to open the menu. Check the **Signed in as** line before working with student records.

1. To issue one key, choose **1 → One student** and enter their name, email and workshop. Copy the displayed subject and message into an email to that student.
2. To issue several keys, fill in [students-example.csv](admin/students-example.csv) using the headers `name,email,workshop`. In Excel, save as **CSV UTF-8**. Choose **1 → CSV file** and enter the saved file's path. The script reports rows to fix before issuing any keys. It saves `students-keys.csv` alongside `students.csv`. Keep this output private and email each recipient only their own key.
3. To move a student to a new computer, choose **4**, look up their email, and confirm the displayed student and workshop. They can use the same key on the replacement computer.
4. To permanently revoke a key, choose **5**, look up the student, and confirm the displayed student and workshop.
5. Use **2** to search by name, email, workshop or key ID, and **3** to show a key again.

If the same email has several workshop or replacement keys, choose the right record from the list. To retry interrupted bulk issuance, use the original input. The service returns the same active keys as `existing`. Choose a new output file or approve replacing the earlier one.

### Run subcommands from scripts

`RCMS_ADMIN_TOKEN` and `RCMS_ADMIN_URL` in the process environment override the settings in the script's adjacent `.env`. That file accepts `KEY=VALUE`, comments starting with `#`, optional single or double quotes and a UTF-8 BOM. The URL defaults to the Worker origin set by the owner in the script. Use HTTPS or use HTTP on `127.0.0.1` or `::1` for local tests. Supply credentials through the environment or `.env`.

Use `--json` for one JSON result on stdout and messages on stderr. In an error result, `code` is the exit code, `error` explains the next step, and ambiguity adds `candidates`. Use `--no-input` to fail when a prompt is needed and `--yes` to approve confirmations, including replacing an existing output file. Use key IDs in shell commands to keep full keys out of shell history.

```text
python rcms-admin.py --json --no-input whoami
python rcms-admin.py --json --no-input issue --name "Ada Student" --email ada@example.test --workshop "March 2026"
python rcms-admin.py --json --no-input issue --csv students.csv --out march-keys.csv
python rcms-admin.py --json --no-input find ada@example.test
python rcms-admin.py --json --no-input show-key ABCDEFGHJKLM
python rcms-admin.py --json --no-input --yes reset ABCDEFGHJKLM
python rcms-admin.py --json --no-input --yes revoke ABCDEFGHJKLM
python rcms-admin.py --json --no-input list --workshop "March 2026"
python rcms-admin.py --json --no-input activity --limit 25
```

| Exit | Meaning |
| --- | --- |
| 0 | Success or user declined a confirmation |
| 2 | Usage, validation, file or prompt error |
| 3 | Missing, invalid or removed token |
| 4 | Key not found |
| 5 | Network, rate limit or service error |
| 6 | Conflict or ambiguous key |

### What reset and revocation do

Reset and revoke cut off the old device at its next renewal. On a device that launches the app while online, renewal is due within seven days of the last successful check-in. An offline license permits new launches for at most 30 days from that check-in. A denial during background renewal leaves the current session running and shows the inactive state on the next launch. There is no warning before expiry. After expiry the app reconnects on launch, and the recipient can retry or enter a key. Direct recipients who need help to contactresearchconsultancy@gmail.com.

The Worker accepts `POST /v1/renew` over HTTPS with an `application/json` body up to 2 KiB. Send `{"license": {"kid": "...", "payload": "...", "signature": "..."}}` using the stored envelope object. The Worker accepts expired signed licenses for an active device binding and returns a fresh signed envelope. A missing or revoked binding returns a generic HTTP 403.

## Owner setup and deployment

Install Node.js 20 or later, Python and GitHub CLI. Keep Worker secret backups encrypted and outside the repository. D1 contains recipient names and email addresses, workshop labels, key and device records, admins, and audit history. Restrict Cloudflare access to the owner and protect D1 backups.

1. In `activation/worker`, run `npm ci` and `npx wrangler login`. Enable the account's workers.dev hostname. Run `npx wrangler d1 create rcms-activation-staging` and `npx wrangler d1 create rcms-activation-production`. Replace the respective placeholder D1 IDs in `wrangler.toml`. The top-level database is for local use.
2. Run `npx wrangler d1 migrations apply rcms-activation-staging --remote --env staging`. Repeat for `rcms-activation-production` with `--env production`.
3. From the repo root, run `node activation/scripts/worker_secrets.mjs staging /private/staging.secrets.json --generate-only`. Repeat with `production` and a different backup path. Run each command again with `--upload` to upload the HMAC and signing configuration. If Wrangler requires the named Worker to exist, deploy first and retry the upload. The Worker returns 503 until its secrets are configured. Keep the HMAC secret with the Worker and its private recovery material.
4. In `activation/worker`, run `npx wrangler deploy --env staging` and `npx wrangler deploy --env production`. Set `WORKER_URL` in `activation/license.py` to the production URL with `/v1/activate` and add the production public key to `TRUSTED_KEYS`. Set `PRODUCTION_URL` in `activation/admin/rcms-admin.py` to the same origin without the path. Set `DOWNLOAD_URL` to the student download page. Edit `EMAIL_BODY` in that file to update the message. Commit the endpoints, D1 IDs and production public key before distributing the files.
5. Set repository variables `RCMS_STAGING_URL` (full activation URL) and `RCMS_STAGING_PUBLIC_KEY` (raw hex). The **Gated staging activation** workflow uses a dedicated staging admin token in `RCMS_STAGING_ADMIN_TOKEN` to issue throwaway keys. Run the workflow on master once staging is configured.
6. Run `python activation/scripts/apple_secrets.py` from a private terminal. It prompts for six values and sends them to this repository via `gh secret set` on stdin. The certificate prompt accepts base64 or a .p12 path. Leave the keychain password empty to generate it. Use `--dry-run` to list the names and destination.
7. In GitHub's fine-grained personal access token settings, select `AliSalman-et-al` as the resource owner and `rc-metastudio-gated` as the only repository. Grant **Contents** and **Workflows** read/write access. Save the token in the downstream repository's **Settings → Secrets and variables → Actions** as `RCMS_UPSTREAM_SYNC_TOKEN`. The sync workflow uses its GitHub Actions token to report issues. [Creating a fine-grained personal access token](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens#creating-a-fine-grained-personal-access-token)

### Add, list or remove admins

Run these commands from the downstream checkout with the owner's Wrangler login. Start by adding each of the two admins individually.

```text
python activation/scripts/owner_admins.py --env production add "Alex Admin"
python activation/scripts/owner_admins.py --env production list
python activation/scripts/owner_admins.py --env production remove "Alex Admin"
```

Send the admin the script or download link, the private token line, and the quick start. Include `RCMS_ADMIN_URL` only when they need an origin other than the one configured in the script. The token is displayed once. For replacement, remove the old entry and add the same name again to issue a different token. Removal retains past audit entries and ends access for later requests. To test locally, use `--local` and optionally set `RCMS_LOCAL_D1_STATE` to Wrangler's `--persist-to` path.

The owner script passes changes to Wrangler as private SQL files. Remote ingestion can temporarily make D1 unavailable and returns execution counts. The remote roster uses a separate fixed, read-only query for active names. The Worker rate limits activation and renewal by source IP at 30 requests per minute per edge location. The admin API uses a separate limit of 120 requests per minute per source IP and per admin, also per edge location. Responses use `Cache-Control: no-store`. The Worker keeps request bodies and credentials out of logs. [Workers rate limiting](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/)

## Release and distribute

Keep the upstream organization and application names unchanged and keep every previously shipped `kid` in `TRUSTED_KEYS`. Changing either name moves the cached license path and prompts every student to activate again. Removing a historical `kid` forces students with licenses signed by that key to reactivate.

1. Ensure production endpoint and verifier keys are committed and the staging matrix passed. Confirm users upgrading from a pre-activation package have received instructions and a key.
2. Run **Build gated release** on downstream master with an upstream stable tag, for example `v0.7.1`. The workflow applies the activation overlay to that tag in a separate build checkout, then uses the tag's package scripts and version. Downstream master tracks the upstream PyInstaller specs. On each target the workflow checks the fresh activation dialog, starts the bundled R worker and analyzes a shipped sample. The Apple silicon DMG uses upstream's Developer ID signing, notarization and stapling steps and also checks sample startup via LaunchServices. Windows and Linux remain unsigned.
3. Review the three qualification artifacts and the release checksums. The workflow publishes to `gated-v0.7.1` (or the equivalent requested upstream version) only after all target checks pass. Download the exact Windows ZIP, macOS DMG and Linux tarball from the downstream release. Verify them against `SHA256SUMS`, copy those files and the checksums to Drive, and include the downstream release link for corresponding source. Check the uploaded files' checksums and share links with recipients.
4. Review the weekly **Gated upstream sync** result. The workflow opens or updates one issue per failure type. For conflicts, use the affected paths in the issue to resolve the merge on downstream master. For missing tokens or rejected pushes, check the token setup above and rerun the sync.

## Rotation and retirement

For signing-key rotation, run the secret script with `--generate-only NEW_KID` and a new backup path. Copy the active HMAC secret from the current private backup into the new backup before uploading it. Ship and distribute a client version that trusts both public keys before switching the Worker's `RCMS_SIGNING_KID` and private key. Before upload, add `previous_public_keys` to the new private backup as an object mapping all previous key IDs to their raw hex public keys. The setup script includes these with the new public key so the Worker can renew licenses signed before the rotation. Rotate during a maintenance window because separate changes to the keys and identifier can temporarily interrupt activation or renewal. Clients need the new verification key before they can accept the resulting licenses. Keep the current HMAC secret during signing rotation. Replacing the HMAC secret invalidates all outstanding keys from the old secret for future redemption, including keys needed for reset. Reissue them under the new secret.

Before retiring the endpoint, tell users how long first activation and resets will remain available. Existing installations can start offline until the current license expires, at most 30 days after the last successful check-in. Preserve source tags and release notices and keep protected backups of D1 and Worker secrets according to the owner's retention policy.

## Local verification

The [local evidence and rerun instructions](evidence/2026-12-01-admin/README.md) cover strict typing, Worker typing, RFC 8032 vectors, the local Worker and D1, and the signing interop fixture. Local tests create isolated throwaway secrets and state outside this checkout.
