# Local admin and activation verification

The Windows x64 run used Python 3.14.10, Node.js 26.13.1, Wrangler 4.86.0 and offscreen Qt. The downloadable CLI and owner script ran under [Python 3.10.22](admin-python.log). The test harness created a fresh D1 database, a local Worker with a temporary clock adapter, three copies of the downloadable CLI, three throwaway admin tokens and a disposable signing key. The retained keys redeem only against the discarded local database and secret. The transcript, request log and audit records omit admin tokens, token hashes, Worker secrets and request bodies.

| Check | Result | Evidence |
| --- | --- | --- |
| Repository strict typing including activation on win32 | Pass | [Command and exit](typing-command.json), [stdout](typing-stdout.log), [stderr](typing-stderr.log) |
| Worker TypeScript | Pass | [tsc transcript](worker-typing.log) |
| RFC 8032 and Worker-to-Python signing interop | Pass | [RFC transcript](rfc8032.log), [signed local fixture](interop.json), [E2E transcript](local-e2e.log) |
| Two independent admin setups, concurrent issuance, owner lifecycle and audit | Pass | [E2E transcript](local-e2e.log), [activity](activity.json), [request statuses](worker-requests.log) |
| CSV validation, replay, chunking and pagination | Pass | [BOM input](students-input.csv), [first output](students-keys.csv), [replay output](students-keys-rerun.csv), [invalid input](students-invalid.csv), [E2E transcript](local-e2e.log) |
| Admin HTTP 429 and CLI network and rate-limit guidance | Pass | [E2E transcript](local-e2e.log), [request statuses](worker-requests.log) |
| Guided setup, single and bulk issue, find, show-key, reset, typed revoke, list, activity and quit | Pass | [Transcript with inputs](guided-transcript.txt), [scripted input](guided-stdin.txt), [guided CSV](guided-students.csv) |
| CLI help | Captured | [Top-level help](help.txt), [issue help](issue-help.txt) |
| Local Qt activation, reset, revoke, signed renewal, outage and retry | Pass | [E2E transcript](local-e2e.log), [source dialog](source-dialog.png) |

The E2E run tested full token-line setup, wrong and removed bearer tokens, no token, environment precedence, no admin-management routes, a tag-valid unregistered key, ambiguous lookup, unsafe HTTP URL rejection, CSV overwrite approval and network outage. It also asserted the JSON row and total shapes, an empty workshop filter exit 2, revoked reset exit 6, and refusal to revoke on a typed 'y'. It issued a 201-row CSV across two requests and read the corresponding keys over three list pages. Two admins concurrently requesting the same email and workshop received one new key and one existing key, with separate audit attribution that survived admin removal.

The guided transcript interleaves scripted answers with actual CLI output and masks the disposable token. Retained text omits trailing spaces. Redirected input does not exercise the native hidden-entry prompt or TTY-only pauses. The scope was local Wrangler and D1. Remote file ingestion, production deployment, macOS certificate repair and packaged desktop apps were outside this run.

## Reproduce

From the downstream checkout, use PowerShell. For a fresh checkout, first run `uv sync --locked --group dev`, generate Qt forms with `uv run --locked python scripts/build_qt6.py generate --build-root build/qt6-verification`, and run `npm ci` in `activation/worker`.

```powershell
.venv/Scripts/python.exe -m activation.scripts.check_typing

Push-Location activation/worker
npm run check
Pop-Location
.venv/Scripts/python.exe -m unittest activation.tests.test_ed25519 -v

$env:RCMS_QT6_BUILD_ROOT = (Resolve-Path build/qt6-verification).Path
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONIOENCODING = 'utf-8'
$run = Join-Path .tmp ('admin-e2e-' + (Get-Date -Format yyyyMMddHHmmssfff))
New-Item -ItemType Directory -Force $run | Out-Null
.venv/Scripts/python.exe -u -m activation.tests.local_e2e $run *> "$run/local-e2e.log"
```

The harness applies migrations using `wrangler d1 migrations apply rcms-activation-local --local --persist-to <temp-d1>`. It starts and restarts `wrangler dev --local --ip 127.0.0.1 --port <ephemeral-port> --persist-to <temp-d1>` for the outage and retry. Timestamp prefixes in activation and renewal paths are UTC test instants in Unix milliseconds.

The retained output came from `.tmp/ux-round-e2e`. To use a separate Python 3.10 interpreter for the CLI and owner commands, set `RCMS_ADMIN_TEST_PYTHON` to its executable path before running the harness.

To reproduce the help captures, run the selected Python executable with the arguments below.

```powershell
& $env:RCMS_ADMIN_TEST_PYTHON activation/admin/rcms-admin.py --help
& $env:RCMS_ADMIN_TEST_PYTHON activation/admin/rcms-admin.py issue --help
```
