# Activation renewal verification

Windows x64 downstream source run. Python 3.14.10, Qt and PyQt 6.12.0, Node.js 26.13.1, and Wrangler 4.86.0.

| Check | Result | Evidence |
| --- | --- | --- |
| Repository-wide strict typing, including activation | Pass, `win32` | [Command and exit code](typing-command.json), [stdout](typing-stdout.log), [stderr](typing-stderr.log) |
| Worker TypeScript | Pass | [tsc transcript](worker-typing.log) |
| RFC 8032 valid and invalid vectors | Pass | [RFC transcript](rfc8032.log) |
| Worker-to-Python schema 2 signing interop | Pass | [Signed fixture](interop.json), [E2E transcript](local-e2e.log) |
| Local Wrangler, D1, Qt and owner CLI | Pass | [E2E transcript](local-e2e.log), [Worker request statuses](worker-requests.log), [fresh source dialog](source-dialog.png) |
| Native dialog rendering and focus | Pass, 51 captures | [Capture transcript](capture.log), [screenshot index](#screenshots) |

The E2E harness performs real Qt network requests to a disposable Worker and D1 database. It generates one signing key and three activation keys for the run. It uses the local OS device ID for Qt activation and synthetic device digests for the concurrent claim and public fixture. A disposable Worker wrapper passes test UTC instants to the production handler. The launcher receives matching times through its Python arguments.

The day-3 launch log contains zero requests. Day 8 hands off before the cache changes and then saves the renewal, preserving the original issue time. An administrative revocation followed by the next due renewal returns 403, removes the cache, and causes the next launch to show the inactive state. Reset denies renewal before and after a replacement device activates. Concurrent different-device claims yield one 200 and one 403. At day 30 the original license is still valid. At day 31 the stopped Worker produces the offline-expired state. After restarting Wrangler on the same port, clicking **Try again** renews the expired license and hands off without a key. The harness also checks tampering, the 2 KiB limit, version-independent cache identity and automation argument forwarding.

The timed source scenarios observe the handoff with a callback and use the real Qt dialog for the outage and retry. A separate fresh process also displays the gated dialog. Packaged app execution, macOS/Linux rendering, Cloudflare deployment and staging were outside this local run.

## Screenshots

The capture script checked label sizing and layout in all 51 native Windows captures. The table links each visually inspected reconnecting, offline-expired, inactive and success image. The subtitle fits on one line at 100% in light and dark modes. The disabled button reads **Checking…** during reconnecting and through renewal success. First activation success retains **Activating…** until the dialog closes.

| State | Light | Dark | Light at 150% |
| --- | --- | --- | --- |
| Activation success | [Light](light-13-success.png) | [Dark](dark-13-success.png) | [150%](light-150-13-success.png) |
| Reconnecting | [Light](light-14-reconnecting.png) | [Dark](dark-14-reconnecting.png) | [150%](light-150-14-reconnecting.png) |
| Offline and expired | [Light](light-15-offline-expired.png) | [Dark](dark-15-offline-expired.png) | [150%](light-150-15-offline-expired.png) |
| No longer active | [Light](light-16-no-longer-active.png) | [Dark](dark-16-no-longer-active.png) | [150%](light-150-16-no-longer-active.png) |
| Renewal success | [Light](light-17-renewal-success.png) | [Dark](dark-17-renewal-success.png) | [150%](light-150-17-renewal-success.png) |

## Rerun

From the downstream checkout in PowerShell. For a fresh checkout, first run `uv sync --locked --group dev`, generate Qt forms with `uv run --locked python scripts/build_qt6.py generate --build-root build/qt6-verification`, and run `npm ci` in `activation/worker`.

```powershell
.venv/Scripts/python.exe -m activation.scripts.check_typing

Push-Location activation/worker
npm run check
Pop-Location
.venv/Scripts/python.exe -m unittest activation.tests.test_ed25519 -v

$env:RCMS_QT6_BUILD_ROOT = (Resolve-Path build/qt6-verification).Path
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONIOENCODING = 'utf-8'
$dir = Join-Path .tmp ('renewal-e2e-' + (Get-Date -Format yyyyMMddHHmmssfff))
New-Item -ItemType Directory $dir | Out-Null
.venv/Scripts/python.exe -u -m activation.tests.local_e2e $dir *> (Join-Path $dir local-e2e.log)

$env:QT_QPA_PLATFORM = 'windows:darkmode=2'
.venv/Scripts/python.exe -m activation.scripts.capture_dialog_states $dir --fixture (Join-Path $dir interop.json) *> (Join-Path $dir capture.log)
```

The capture script uses the E2E suite's signed schema 2 activation and renewal envelopes and their test clock. It defaults to the committed fixture if no fixture path is provided. The E2E harness runs `wrangler d1 migrations apply rcms-activation-local --local --persist-to <temp-d1>` and `wrangler dev --local --ip 127.0.0.1 --port <ephemeral-port> --persist-to <temp-d1>`. It stops and restarts the latter for the outage and recovery, then retains request paths and response codes. The timestamp segments in those paths are test clock values in Unix milliseconds.

For the retained run, the E2E output directory was `.tmp/ux-round-e2e`. Its artifacts were copied here. The retained capture command used `activation/evidence/2026-12-01-renewal` as its output directory.
