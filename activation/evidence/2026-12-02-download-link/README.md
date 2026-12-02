# Student download link verification

Windows x64, Python 3.14.10, Node.js 26.14.0. Run from the repository root with the Python dev dependencies, generated Qt forms, and Worker dependencies installed as described in the [local admin instructions](../2026-12-01-admin/README.md).

## Strict typing

```powershell
.venv/Scripts/python.exe -m activation.scripts.check_typing
```

Exit 0 on win32. [Command](typing-command.json) (checkout paths relative to the repository root), [stdout](typing-stdout.log). Stderr was empty.

## Unauthenticated download folder request

```powershell
curl.exe -q --silent --show-error --location --max-time 40 --output NUL --write-out 'HTTP %{http_code}\nFinal URL %{url_effective}\nRedirects %{num_redirects}\n' 'https://drive.google.com/drive/folders/18JpGM1Iyk2NNt49QoPePcm_pMQv_sJ48'
```

```text
HTTP 200
Final URL https://drive.google.com/drive/folders/18JpGM1Iyk2NNt49QoPePcm_pMQv_sJ48
Redirects 0
```

The returned HTML had the title “RC MetaStudio – Google Drive”.

## Local admin E2E

The documented full harness was stopped during the admin tests after identifying that its final desktop launch can read the normal license path. The run below exercised the existing `activation/tests/admin_e2e.py` through the same disposable Wrangler Worker and D1 setup, then exited before desktop activation. It used the test module's student rows, CSV fixtures and guided answers.

```powershell
$run = Join-Path .tmp ('admin-e2e-download-link-' + (Get-Date -Format yyyyMMddHHmmssfff))
New-Item -ItemType Directory $run | Out-Null
$env:RCMS_QT6_BUILD_ROOT = (Resolve-Path build/qt6-verification).Path
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_QPA_FONTDIR = Join-Path $env:WINDIR Fonts
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONPATH = (Get-Location).Path
@'
import sys
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from activation.tests import local_e2e

class AdminChecksComplete(Exception):
    pass

def stop_after_admin_checks(*args):
    local_e2e_students(*args)
    raise AdminChecksComplete

output = Path(sys.argv[1]).resolve()
local_e2e_students = local_e2e.students
with patch.object(local_e2e, "isolated_license", lambda: nullcontext(output / "unused-license.json")), patch.object(
    local_e2e, "students", stop_after_admin_checks
):
    try:
        local_e2e.local(output)
    except AdminChecksComplete:
        print("Admin checks completed and the local Worker shut down.")
    else:
        raise AssertionError("Admin checks did not run.")

assert not (output / "unused-license.json").exists()
'@ | Set-Content -LiteralPath "$run/run-admin-only.py" -Encoding utf8
.venv/Scripts/python.exe -u "$run/run-admin-only.py" $run *> "$run/local-e2e.log"
$LASTEXITCODE
```

Exit 0. Selected transcript lines follow.

```text
A 201-row CSV issued in two requests, and listing returned all 201 keys across three pages.
Admin E2E passed: full token-line setup, owner lifecycle, JSON shapes/exits, CSV validation and replay, concurrent issuance, audit, ambiguous lookup, typed revoke confirmation and guided menu.
Admin checks completed and the local Worker shut down.
```

In the guided transcript, the email's download URL occupied its own line, preceded by three spaces and followed immediately by a newline. The placeholder reminder did not appear. The email matched a second call to the CLI renderer after substituting the same example key. The [captured email](rendered-email.txt) uses an example key and example.com addresses.
