# Windows local activation evidence

The Windows x64 run used CPython 3.14.10, PyQt6 6.12, Node.js 26.13.1, Wrangler 4.86.0 and local Miniflare D1. The activation request used the real Windows device-ID reader. The exported interoperability fixture uses a synthetic device fingerprint and a disposable verification key. The harness generated three disposable activation keys and a disposable signing keypair and HMAC secret in a temporary directory.

## Results

| Check | Observation | Artifact |
| --- | --- | --- |
| Strict repository typing including activation | Passed on the win32 target | [Command and exit code](typing-command.json), [stdout](typing-stdout.log), [stderr](typing-stderr.log) |
| Worker strict TypeScript | Passed | [Transcript](worker-typing.log) |
| RFC 8032 | Two positive vectors and invalid message, point, length and scalar checks passed | [Transcript](rfc8032.log) |
| Qt client and local Wrangler/D1 | Passed activation, private ledger operations, same-device byte-identical retry, second-device denial, reset, revocation, malformed request checks, and two-device contention with HTTP 200 and 403 | [Transcript](local-e2e.log), [Worker-signed fixture](interop.json) |
| Offline validation and startup | Fresh process accepted the saved license with Wrangler stopped. Automation forwarded to the real upstream argument handler. A separate fresh source launch displayed the activation dialog under Qt offscreen. | [Transcript](local-e2e.log), [Dialog](source-dialog.png) |
| Release definition | Workflow syntax and the overlay on the three `v0.7.1` specs passed. The source bundle also fetched successfully into a shallow build checkout. | [Workflow check](workflow-check.log), [Spec overlay check](spec-overlay.log) |
| Secret setup | Generated disposable Worker material locally during E2E. Apple script listed all six destinations and skipped uploads. | [Apple dry-run](apple-secrets-dry-run.log) |

Earlier attempts exposed two platform-specific failures. D1 returned 503 when its SQLite runtime rejected an overlong GLOB in a timestamp constraint. The migration now checks canonical UTC timestamps with `strftime`. Qt on Windows exited with `0xc0000409` when an exhausted reply was read again in the finished handler. The client now reads only available bytes. The retained run exercises both fixes.

## Release and sync follow-up

- `git diff upstream/master -- packaging/` was empty. The `v0.7.1` scratch checkout changed exactly the three PyInstaller specs when `apply_overlay` ran. The staging workflow and local activation E2E drive the source entry point directly. [Overlay transcript](follow-up-overlay.log)
- The Windows strict typing gate passed with activation included. [Command and results](follow-up-typing.log)
- Actionlint 1.7.8 passed on all three gated workflows. A local Bash drive with stubbed Git and GitHub operations checked that missing tokens skip Git operations and that missing-token, merge-conflict and rejected-push reports create or update the exact-title issue. [Workflow transcript](follow-up-workflows.log)
- The Windows startup path with `RCMS_STARTUP_PROJECT_SMOKE=1` opened the Barza sample through the gated entry and wrote its post-close marker. This source run used offscreen Qt, the `v0.7.1` source and the R library from the matching upstream Windows package. An initial run against master stopped at the R worker's RCMetaR source-match check. [Source startup transcript](follow-up-source-startup.log)

The release job runs `--automation-package-runtime-probe` on each extracted Windows ZIP and Linux tarball and on the app copied from the stapled macOS DMG. This mirrors `Invoke-PackagedRuntimeProbe` in `build-windows-package.ps1`, the launcher probe in the trusted release workflow's Linux qualification, and `qualify_signed_app` in `sign-notarize-macos-artifact.sh`. The result must identify a frozen application and an R worker using a shared library inside the extracted package.

The binary random-effects analysis uses the existing `--automation-package-analyze` call and DerSimonian–Laird estimator from `assemble_packaged_smoke_evidence.py`. It must open the shipped Barza sample on Windows or the Colditz sample on Linux and macOS, then produce a nonempty summary. The macOS job also uses `open -W -n` with `--automation-startup-project-smoke`, as in `macos-trusted-release-candidate.yml`, and checks the post-close marker. The `qualification-*` artifacts retain the runtime and analysis JSON, process logs, dialog image, typing evidence and macOS startup marker.

Packaged execution and staging still require the platform CI runs.

## Reproduce

From downstream master in PowerShell, run the source verification in this order. Use an empty output directory for a new run.

```powershell
uv sync --locked --group dev
uv run --locked python scripts/build_qt6.py generate --build-root build/qt6-verification
uv run --locked python -m activation.scripts.check_typing
$env:RCMS_QT6_BUILD_ROOT = (Resolve-Path build/qt6-verification).Path
$env:QT_QPA_PLATFORM = 'offscreen'
$env:WRANGLER_SEND_METRICS = 'false'
$env:PYTHONIOENCODING = 'utf-8'
Push-Location activation/worker
npm ci
npm run check
Pop-Location
uv run --locked python -m unittest activation.tests.test_ed25519 -v
uv run --locked python -u -m activation.tests.local_e2e .tmp/activation-recheck
uv run --locked python activation/scripts/apple_secrets.py --dry-run
```

The local harness executes `wrangler d1 migrations apply rcms-activation-local --local --persist-to <temp-d1>` and `wrangler dev --local --ip 127.0.0.1 --port <ephemeral-port> --persist-to <temp-d1>` from an isolated copy of the Worker directory. It calls the owner CLI and Qt activation function against that Worker. It uses two distinct synthetic devices for the concurrent claim and a real platform fingerprint for the cached-license and retry paths.

Validate the three workflow files with `actionlint 1.7.8`. Compare the tracked packaging files with `git diff upstream/master -- packaging/`. For the overlay check, check out `v0.7.1` in a disposable clone, run `python -m activation.scripts.apply_overlay` there with the downstream repo on `PYTHONPATH`, and use `git diff --check` and `git diff --name-only` to confirm only the three PyInstaller specs changed. In each spec's `Analysis` call, the entry is `activation/entry.py` and the first `pathex` entry is the repository root.

To reproduce the bundle check, run the release workflow's source and exact-source-checkout Git steps in two disposable local checkouts. Use this repository as the upstream fetch URL and `v0.7.1` as the input, and omit the production settings assertion for the local check. Compare both checked-out commit IDs and verify that the tagged source diff outside `activation/` contains exactly the three specs.
