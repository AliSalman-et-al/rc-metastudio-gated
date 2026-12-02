# RC MetaStudio activation

> **Issuing student keys?** Jump straight to [Admin quick start](#admin-quick-start).

A gated release asks for an activation key on first use. It binds the key to an anonymous device fingerprint and stores a signed license in the user's local application data. The app starts offline for up to 30 days after a successful check-in. Once a check-in is at least seven days old, launch starts a renewal in the background. Students can keep using the same key and device as long as the license remains active. An OS reinstall or change in the OS device identifier can require a reset.

The gate is a courtesy lock. Recipients can modify, build and redistribute the GPL-covered source under the upstream license. Each gated release tag points to the source used to build its packages, with an upstream tag commit as its parent. Include that source and the required GPL and other notices when distributing the binaries. The packaged upstream qualification commands retain their automation bypass.

## Admin quick start

1. **Install Python.** Use Python 3.10 or newer.
   - **Windows.** Download [Python for Windows](https://www.python.org/downloads/windows/). In the installer, tick **Add python.exe to PATH**.
   - **macOS.** Download [Python for macOS](https://www.python.org/downloads/macos/). After installing, run **Install Certificates.command** in **Applications / Python 3.x**.
2. **Save the tool in a private, non-synced folder.** Right-click the [raw rcms-admin.py link](https://raw.githubusercontent.com/AliSalman-et-al/rc-metastudio-gated/master/activation/admin/rcms-admin.py) and choose **Save Link As...**. Make sure the filename ends in `.py` and avoid `.py.txt`. Keep the folder outside OneDrive, iCloud Drive, Google Drive and other shared or synced folders. If the link is unavailable to your account, ask the owner for a copy.
3. **Open the tool and enter the token.**
   - **Windows.** Double-click `rcms-admin.py`, or right-click the folder, choose **Open in Terminal**, and run `py rcms-admin.py`.
   - **macOS.** Open Terminal to run the script. Avoid double-clicking it. Type `python3` followed by a space, drag `rcms-admin.py` into Terminal, and press Return.
   - Paste the token or the full `RCMS_ADMIN_TOKEN=...` line when prompted. Characters stay hidden while you paste. On Windows, use right-click or Ctrl+V to paste. If the owner gave you an additional URL setting, save that line in `.env` beside the script before setup.
   - If your token leaks, ask the owner for a new one and choose **8. Set up / change my token**.
4. **Work with students.**
   - **Issue one.** Choose **1. Issue keys**, then **1. One student**. Enter their name, email and workshop. Copy the subject and message between the email markers.
   - **Bulk CSV.** Fill out [students-example.csv](admin/students-example.csv), or use any sheet with `name`, `email` and `workshop` columns. Other columns are ignored and left out of the output. In Excel, choose **Save As / CSV UTF-8**. In the tool, choose **1. Issue keys**, then **2. Bulk CSV file**, and drag in the file. Review the summary and confirm. The output CSV, saved next to the input as `<name>-keys.csv`, has the columns `name`, `email`, `workshop`, `key` and `status` (`new` or `existing`) and opens correctly in Excel. Use it as the data source for a mail merge, and put the download link in the email template. Keep the output CSV private. Email each student only their own key and never attach the CSV to a group email. Rerunning the input CSV safely returns existing active keys for the same email and workshop.
   - **Find or show a key again.** Use **2. Find a student** to search and **3. Show a student's key again** to retrieve their key. If several keys match, the tool shows the status for each one.
   - **Move to a new computer.** Choose **4**, verify the student and workshop, and confirm with `y`. The student can use the same key on the new computer.
   - **Revoke.** Choose **5**, verify the student and workshop, and type `revoke` to confirm. Revocation cannot be undone.

### Run subcommands from scripts

`RCMS_ADMIN_TOKEN` and `RCMS_ADMIN_URL` in the process environment override the settings in the script's adjacent `.env`. That file accepts `KEY=VALUE`, comments starting with `#`, optional single or double quotes and a UTF-8 BOM. The URL defaults to the Worker origin set by the owner in the script. Use HTTPS or use HTTP on `127.0.0.1` or `::1` for local tests. Supply credentials through the environment or `.env`.

Use `--json` for one JSON object on stdout and diagnostics on stderr. Run `--help` for the command list and `<command> --help` for arguments. Use `--no-input` to fail when a prompt is needed and `--yes` to approve confirmations, including replacing an existing output file. Use key IDs in shell commands to keep full keys out of shell history.

- `find`, `list` and `activity` return `{"rows": [...]}`.
- `issue` returns one key record for a single student. Bulk issuance returns `output`, `total`, `new`, `existing` and `rows`. Each row contains `key_id`, `name`, `email`, `workshop`, `key`, `status`, `issued_at` and `issued_by`.
- `show-key` returns the key record with the full `key`. `reset` and `revoke` return `key_id`, `action`, `name`, `email` and `workshop`.
- `whoami` returns `name`. `setup` returns `name` and `env_path`.
- A declined confirmation returns `{"cancelled": true}`. Errors return `code` and `error`. Ambiguous identifiers also return `candidates`.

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

1. In `activation/worker`, run `npm ci`, `npx wrangler login` and `npx wrangler whoami`. Enable the account's workers.dev hostname if it does not already have one. Set up staging first. Run `npx wrangler d1 create rcms-activation-staging --binding DB --update-config=false` and copy the returned ID into the staging binding in `wrangler.toml`.
2. In `activation/worker`, run `npx wrangler d1 migrations apply rcms-activation-staging --remote --env staging`. Run `npx wrangler deploy --env staging` and record the Worker origin.
3. Create an owner-only backup directory outside the repo and any synced folder before generating keys. From the repo root, run `node activation/scripts/worker_secrets.mjs staging /private/staging.secrets.json --generate-only`, then repeat with `--upload`. Keep the backup for recovery. After all three secrets are uploaded, send malformed JSON to `POST /v1/activate` with `Content-Type: application/json` and check for HTTP 400. Call `GET /v1/admin/whoami` without a token and check for HTTP 401.
4. Repeat steps 1–3 for the production environment using D1 name `rcms-activation-production`, a separate backup path, and `--env production` for migrations and deploy. Set `WORKER_URL` in `activation/license.py` to the production URL with `/v1/activate` and add the production public key to `TRUSTED_KEYS`. Set `PRODUCTION_URL` in `activation/admin/rcms-admin.py` to the same origin without the path. Commit the endpoints, D1 IDs and production public key. The student download link is set to the RC MetaStudio Google Drive folder. To change it, edit `DOWNLOAD_URL` in `activation/admin/rcms-admin.py`. Edit `EMAIL_BODY` to update the message.
5. Set repository variables `RCMS_STAGING_URL` (full activation URL) and `RCMS_STAGING_PUBLIC_KEY` (raw hex). Create a dedicated admin with `python activation/scripts/owner_admins.py --env staging add "CI Staging"` and securely capture its token. Set it as the repository secret `RCMS_STAGING_ADMIN_TOKEN`. Run **Gated staging activation** on downstream master and verify that all three platforms exercised the staging endpoint.
6. Run `python activation/scripts/apple_secrets.py` from a private terminal. It prompts for six values and sends them to this repository via `gh secret set` on stdin. The certificate prompt accepts base64 or a .p12 path. Leave the keychain password empty to generate it. Use `--dry-run` to list the names and destination.
7. In GitHub's fine-grained personal access token settings, name the token `rcms-gated-upstream-sync`, select `AliSalman-et-al` as the resource owner, and restrict it to `rc-metastudio-gated`. Grant **Contents**, **Workflows** and **Issues** read/write access. Choose the longest expiration allowed by the owner and record it in this runbook. Save the token in the downstream repository's **Settings → Secrets and variables → Actions** as `RCMS_UPSTREAM_SYNC_TOKEN`. The sync workflow uses its GitHub Actions token to report issues. [Creating a fine-grained personal access token](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens#creating-a-fine-grained-personal-access-token)

The current `rcms-gated-upstream-sync` token expires on **December 1, 2027**. Rotate it before that date and verify a manual sync run.

### Add, list or remove admins

Run these commands from the downstream checkout with the owner's Wrangler login. Add each admin individually.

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
