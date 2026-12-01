# Activation dialog verification

Windows x64 source run with Python 3.14.10, Qt/PyQt 6.12.0 and Node.js 26.13.1. Strict typing passed for the `win32` target. [Command and exit code](typing-command.json), [stdout](typing-stdout.log), [stderr](typing-stderr.log).

The native Qt drive exercised keyboard tab order, Enter submission, key selection after key errors, Enter retry after HTTP 503, clearing an error by editing, aborting an active reply, and the timed transition to Accepted after success. The dialog stayed 480 logical pixels wide in all 39 captures. Visual review confirmed the native accent on enabled Activate, the accent on Close for device failures, and readable support links in dark mode. The captured text fits at 96 logical DPI. In an additional Windows run at 120 logical DPI, Qt wrapped the last word of the HTTP 403 copy onto its own line. The dialog uses the specified width formula and verbatim copy. [Capture transcript](capture.log).

The local Qt client, Wrangler 4.86.0 and local D1 passed end to end. A fresh process at application version 0.8.0 accepted the license saved at 0.7.1 using the same version-free `license_path()`. Qt test mode isolated the file while retaining the application's organization and application names. Re-entering the same key after deleting the cache recovered the original `issued_at` on the same device. The harness also verified formatted Unicode keys and accepted the signed cache in a fresh process with the local endpoint stopped. [End-to-end transcript](local-e2e.log), [local Worker fixture](e2e/interop.json), [fresh source launch](e2e/source-dialog.png).

## Screenshots

| State | Light | Dark | Light at 150% |
| --- | --- | --- | --- |
| Empty | [Light](light-01-empty.png) | [Dark](dark-01-empty.png) | [150%](light-150-01-empty.png) |
| Filled | [Light](light-02-filled.png) | [Dark](dark-02-filled.png) | [150%](light-150-02-filled.png) |
| Activating | [Light](light-03-activating.png) | [Dark](dark-03-activating.png) | [150%](light-150-03-activating.png) |
| Bad format | [Light](light-04-bad-format.png) | [Dark](dark-04-bad-format.png) | [150%](light-150-04-bad-format.png) |
| HTTP 403 | [Light](light-05-denied.png) | [Dark](dark-05-denied.png) | [150%](light-150-05-denied.png) |
| HTTP 400 | [Light](light-06-bad-request.png) | [Dark](dark-06-bad-request.png) | [150%](light-150-06-bad-request.png) |
| Server unavailable (HTTP 503) | [Light](light-07-unavailable.png) | [Dark](dark-07-unavailable.png) | [150%](light-150-07-unavailable.png) |
| HTTP 429 | [Light](light-08-rate-limited.png) | [Dark](dark-08-rate-limited.png) | [150%](light-150-08-rate-limited.png) |
| Endpoint missing | [Light](light-09-not-configured.png) | [Dark](dark-09-not-configured.png) | [150%](light-150-09-not-configured.png) |
| Invalid license | [Light](light-10-invalid-license.png) | [Dark](dark-10-invalid-license.png) | [150%](light-150-10-invalid-license.png) |
| Save failure | [Light](light-11-save-failure.png) | [Dark](dark-11-save-failure.png) | [150%](light-150-11-save-failure.png) |
| Device/app-data failure | [Light](light-12-device-failure.png) | [Dark](dark-12-device-failure.png) | [150%](light-150-12-device-failure.png) |
| Success | [Light](light-13-success.png) | [Dark](dark-13-success.png) | [150%](light-150-13-success.png) |

## Reproduce

Run from the downstream checkout in PowerShell. The capture script runs the real client against a loopback HTTP server using a checked-in local signing fixture and synthetic key. Each mode starts its own Qt process with fixed logical DPI and a scale of 1 or 1.5. For local D1, install the locked Node dependencies with `npm ci` from `activation/worker` if needed. Use a fresh path for the end-to-end output.

```powershell
uv run --locked python scripts/build_qt6.py generate --build-root build/qt6-verification
uv run --locked python scripts/build_qt6.py generate --build-root build/qt6
uv run --locked python -m activation.scripts.check_typing
$env:RCMS_QT6_BUILD_ROOT = (Resolve-Path build/qt6).Path
$env:PYTHONIOENCODING = 'utf-8'
$env:QT_QPA_PLATFORM = 'windows:darkmode=2'
uv run --locked python -m activation.scripts.capture_dialog_states activation/evidence/2026-12-01-dialog
$env:QT_QPA_PLATFORM = 'offscreen'
uv run --locked python -u -m activation.tests.local_e2e build/dialog-final-e2e
```
