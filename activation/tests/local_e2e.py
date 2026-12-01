"""Drive Qt networking, the Worker, local D1 and the owner CLI."""

import base64
import hmac
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Generator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from unittest.mock import patch

from PyQt6.QtCore import QEventLoop, QStandardPaths, QTimer
from PyQt6.QtNetwork import QNetworkAccessManager
from PyQt6.QtWidgets import QApplication

from rc_metastudio import launch

from activation.tests.admin_e2e import CLI, ROOT, check_throttle, machine, students
from activation.client import DENIED, INACTIVE, OFFLINE_EXPIRED, ActivationError, activate, license_path
from activation.entry import RECONNECTING, ActivationDialog, launch_licensed
from activation.device import device_id
from activation.keys import ALPHABET, decode_base64url, normalize_key
from activation.license import DOMAIN, LicenseState, valid_license
from activation.scripts.check_packaged_dialog import check_dialog

WORKER = ROOT / "activation/worker"
KID = "rcms-2026-01"
FIRST = "a" * 64
SECOND = "b" * 64
WRANGLER = ["node", str(WORKER / "node_modules/wrangler/bin/wrangler.js")]


def encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def post(url: str, body: dict[str, object]) -> tuple[int, bytes]:
    request = Request(
        url, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "RCMetaStudio-Activation-Test"},
    )
    try:
        with urlopen(request, timeout=10) as reply:
            assert reply.headers["Cache-Control"] == "no-store"
            return reply.status, reply.read()
    except HTTPError as error:
        with error:
            assert error.headers["Cache-Control"] == "no-store"
            return error.code, error.read()


def redeem(url: str, key: str, device: str) -> tuple[int, bytes]:
    return post(url, {"activation_key": key, "device_id": device})


def renew_request(url: str, envelope: bytes) -> tuple[int, bytes]:
    return post(url.removesuffix("/activate") + "/renew", {"license": json.loads(envelope)})


def qt_activate(
    manager: QNetworkAccessManager, url: str, key: str, device: str, license_file: Path,
    trusted: Mapping[str, bytes],
) -> ActivationError | None:
    loop = QEventLoop()
    results: list[ActivationError | None] = []

    def complete(error: ActivationError | None) -> None:
        results.append(error)
        loop.quit()

    activate(manager, key, device, license_file, complete, url=url, trusted_keys=trusted)
    if not results:
        loop.exec()
    return results[0]


def unregistered_key(secret: bytes) -> str:
    key_id = "".join(secrets.choice(ALPHABET) for _ in range(12))
    bits = int.from_bytes(hmac.digest(secret, b"rcms-key-v1\0" + key_id.encode("ascii"), "sha256")[:10], "big")
    return "RCMS" + key_id + "".join(ALPHABET[(bits >> shift) & 31] for shift in range(75, -1, -5))


def wrong_product(envelope: bytes, pkcs8: str) -> bytes:
    outer = json.loads(envelope)
    payload = json.loads(base64.urlsafe_b64decode(outer["payload"] + "=" * (-len(outer["payload"]) % 4)))
    payload["product"] = "another-product"
    raw = json.dumps(payload).encode()
    node = """
const { createPrivateKey, sign } = require('node:crypto');
const { key, message } = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const privateKey = createPrivateKey({ key: Buffer.from(key, 'base64'), format: 'der', type: 'pkcs8' });
process.stdout.write(sign(null, Buffer.from(message, 'base64url'), privateKey).toString('base64url'));
"""
    result = subprocess.run(
        ["node", "-e", node], input=json.dumps({"key": pkcs8, "message": encode(DOMAIN + raw)}),
        capture_output=True, text=True, check=True, timeout=10,
    )
    outer.update(payload=encode(raw), signature=result.stdout)
    return json.dumps(outer).encode()


def assert_rejections(envelope: bytes, device: str, trusted: dict[str, bytes], pkcs8: str) -> None:
    original = json.loads(envelope)
    for field in ("payload", "signature"):
        changed = original[field]
        first = "A" if changed[0] != "A" else "B"
        assert LicenseState.INVALID is valid_license(json.dumps({**original, field: first + changed[1:]}).encode(), device, trusted).state
    assert LicenseState.INVALID is valid_license(envelope, SECOND, trusted).state
    assert LicenseState.INVALID is valid_license(json.dumps({**original, "kid": "unknown"}).encode(), device, trusted).state
    assert LicenseState.INVALID is valid_license(wrong_product(envelope, pkcs8), device, trusted).state
    print("Rejected tampered payload, tampered signature, wrong device, unknown kid and independently signed wrong product.")


def verify_offline(path: Path, trusted: dict[str, bytes]) -> None:
    proof = (
        "from pathlib import Path; from activation.device import device_id; "
        "from activation.license import LicenseState, valid_license; import sys; "
        "assert valid_license(Path(sys.argv[1]).read_bytes(), device_id(), {sys.argv[2]: bytes.fromhex(sys.argv[3])}).state is LicenseState.VALID"
    )
    subprocess.run([sys.executable, "-c", proof, str(path), KID, trusted[KID].hex()], check=True, timeout=10)


@contextmanager
def isolated_license() -> Generator[Path]:
    QStandardPaths.setTestModeEnabled(True)
    try:
        path = license_path()
        # Refuse to use an existing directory, including any other test's data.
        path.parent.mkdir(parents=True)
        try:
            yield path
        finally:
            path.unlink(missing_ok=True)
            path.parent.rmdir()
    finally:
        QStandardPaths.setTestModeEnabled(False)


def verify_version_upgrade(path: Path, version: str, trusted: dict[str, bytes]) -> None:
    bumped = "0.8.1" if version == "0.8.0" else "0.8.0"
    proof = """
import sys
from pathlib import Path

from PyQt6.QtCore import QStandardPaths
from PyQt6.QtWidgets import QApplication

from activation.client import license_path
from activation.device import device_id
from activation.license import LicenseState, valid_license
from rc_metastudio import launch

app = QApplication([])
launch.configure_application(app)
QStandardPaths.setTestModeEnabled(True)
assert app.applicationVersion() == sys.argv[1]
assert license_path() == Path(sys.argv[3])
app.setApplicationVersion(sys.argv[2])
path = license_path()
assert path == Path(sys.argv[3])
assert sys.argv[1] not in str(path) and sys.argv[2] not in str(path)
assert valid_license(path.read_bytes(), device_id(), {sys.argv[4]: bytes.fromhex(sys.argv[5])}).state is LicenseState.VALID
"""
    subprocess.run(
        [sys.executable, "-c", proof, version, bumped, str(path), KID, trusted[KID].hex()],
        check=True, timeout=10,
    )
    print(f"Fresh process upgraded {version} to {bumped}, used the same version-free license path "
          "and accepted the cached license.")


def payload(envelope: bytes) -> dict[str, object]:
    return json.loads(decode_base64url(json.loads(envelope)["payload"]))


def utc_text(value: datetime) -> str:
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def spin_until(predicate: Callable[[], bool], seconds: float = 8) -> None:
    deadline = time.monotonic() + seconds
    while not predicate():
        QApplication.processEvents()
        assert time.monotonic() < deadline, "Timed out waiting for Qt or Worker"
        time.sleep(0.01)


@contextmanager
def running_worker(
    command: list[str], work: Path, env: dict[str, str], port: int, log_path: Path,
) -> Generator[None]:
    # Wrangler prints binding diagnostics. Retain only request lines in the evidence.
    with log_path.open("ab") as log:
        server = subprocess.Popen(command, cwd=work, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(200):
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                        break
                except OSError:
                    assert server.poll() is None, "Local Wrangler terminated during startup."
                    time.sleep(0.1)
            else:
                raise AssertionError("Local Wrangler did not listen.")
            yield
        finally:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/PID", str(server.pid), "/T", "/F"],
                    capture_output=True, timeout=10, check=False,
                )
            else:
                server.terminate()
            server.wait(timeout=10)


def local(evidence: Path) -> None:
    app = QApplication([])
    launch.configure_application(app)
    manager = QNetworkAccessManager(app)
    evidence.mkdir(parents=True, exist_ok=True)
    with isolated_license() as license_file, tempfile.TemporaryDirectory(prefix="rcms-activation-") as temporary:
        scratch = Path(temporary)
        work = scratch / "worker"
        work.mkdir()
        for name in ("src", "migrations"):
            shutil.copytree(WORKER / name, work / name)
        shutil.copyfile(WORKER / "wrangler.toml", work / "wrangler.toml")
        # The wrapper exists only in this disposable copy. Production fetch always uses server UTC.
        (work / "src/clock.ts").write_text("""
import { handle } from "./index";
export default {
  fetch(request: Request, env: Parameters<typeof handle>[1]) {
    const url = new URL(request.url);
    if (url.pathname.startsWith("/v1/admin/")) return handle(request, env, new Date());
    const [, stamp, ...path] = url.pathname.split("/");
    url.pathname = "/" + path.join("/");
    return handle(new Request(url, request), env, new Date(Number(stamp)));
  },
};
""", encoding="utf-8")
        config = work / "wrangler.toml"
        config.write_text(config.read_text(encoding="utf-8").replace("src/index.ts", "src/clock.ts"), encoding="utf-8")
        backup = scratch / "throwaway.secrets.json"
        subprocess.run(
            ["node", "activation/scripts/worker_secrets.mjs", "staging", str(backup), "--generate-only"],
            cwd=ROOT, check=True, stdout=subprocess.DEVNULL, timeout=10,
        )
        material = json.loads(backup.read_text(encoding="utf-8"))
        trusted = {KID: bytes.fromhex(material["public_key"])}
        secret = material["RCMS_HMAC_SECRET_B64"]
        pkcs8 = material["RCMS_SIGNING_KEY_PKCS8_B64"]
        public_keys = json.dumps({KID: material["public_key"]}, separators=(",", ":"))
        (work / ".dev.vars").write_text(
            f"RCMS_HMAC_SECRET_B64={secret}\nRCMS_SIGNING_KEY_PKCS8_B64={pkcs8}\n"
            f"RCMS_SIGNING_PUBLIC_KEYS_JSON='{public_keys}'\n", encoding="ascii",
        )
        state = str(scratch / "d1")
        env = {
            **{key: value for key, value in os.environ.items() if key not in ("RCMS_ADMIN_TOKEN", "RCMS_ADMIN_URL")},
            "RCMS_LOCAL_D1_STATE": state, "WRANGLER_SEND_METRICS": "false",
        }
        subprocess.run(
            [*WRANGLER, "d1", "migrations", "apply", "rcms-activation-local", "--local", "--persist-to", state],
            cwd=work, check=True, env=env, timeout=30,
        )
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        issued = datetime.now(UTC).replace(microsecond=0)
        device = device_id()
        started: list[str] = []
        worker_log = scratch / "wrangler.log"
        dev_command = [*WRANGLER, "dev", "--local", "--ip", "127.0.0.1", "--port", str(port), "--persist-to", state]

        def url(at: datetime) -> str:
            return f"http://127.0.0.1:{port}/{int(at.timestamp() * 1000)}/v1/activate"

        def launch_at(at: datetime) -> int:
            return launch_licensed(app, lambda: started.append(utc_text(at)) or 42,
                                   license_file, device, url=url(at), trusted_keys=trusted, now=at)

        def requests() -> list[str]:
            return [line for line in worker_log.read_text(encoding="utf-8", errors="replace").splitlines()
                    if line.startswith(("[wrangler:info] POST /", "[wrangler:info] GET /")) and "/v1/" in line]

        try:
            with running_worker(dev_command, work, env, port, worker_log):
                base = f"http://127.0.0.1:{port}"
                admin, keys = students(base, env, scratch, evidence)
                ids = [normalize_key(key)[4:16] for key in keys]
                assert redeem(url(issued), unregistered_key(base64.b64decode(secret)), FIRST)[0] == 403
                print("An independently generated key with a valid HMAC tag and no D1 row returned 403.")
                formatted_key = "\u00a0" + "".join(
                    part + separator for part, separator in zip(
                        keys[0].lower().split("-"), "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u00a0",
                        strict=True,
                    )
                )
                assert qt_activate(manager, url(issued), formatted_key, device, license_file, trusted) is None
                stored = license_file.read_bytes()
                initial = payload(stored)
                assert initial == {
                    "schema_version": 2, "kid": KID, "key_id": ids[0], "product": "rc-metastudio",
                    "device_id": device, "issued_at": utc_text(issued), "checked_at": utc_text(issued),
                    "valid_until": utc_text(issued + timedelta(days=30)), "edition": "full",
                }
                assert normalize_key(keys[0]).encode() not in stored
                print("Fresh Qt activation stored schema 2, original issue/check-in, and 30 days of validity.")
                verify_version_upgrade(license_file, app.applicationVersion(), trusted)

                day1 = issued + timedelta(days=1)
                status, same_device = redeem(url(day1), keys[0], device)
                assert status == 200 and payload(same_device)["issued_at"] == utc_text(issued)
                assert payload(same_device)["checked_at"] == utc_text(day1)
                assert qt_activate(manager, url(issued), keys[0], SECOND, scratch / "denied.json", trusted) == DENIED
                assert not (scratch / "denied.json").exists()

                day3, day8 = (issued + timedelta(days=day) for day in (3, 8))
                assert launch_at(day3) == 42 and started == [utc_text(day3)]
                assert license_file.read_bytes() == stored
                assert launch_at(day8) == 42 and started[-1] == utc_text(day8)
                assert license_file.read_bytes() == stored
                spin_until(lambda: license_file.read_bytes() != stored)
                fresh = payload(license_file.read_bytes())
                assert fresh == {**initial, "checked_at": utc_text(day8),
                                 "valid_until": utc_text(day8 + timedelta(days=30))}
                spin_until(lambda: any("/v1/renew" in line for line in requests()))
                assert [line for line in requests() if "/v1/renew" in line] == [
                    next(line for line in requests() if f"/{int(day8.timestamp() * 1000)}/v1/renew" in line)
                ]
                print("Day 3 started with zero renewal requests. Day 8 handed off before the response, "
                      "then saved fresh dates and preserved issued_at.")

                machine(admin, env, "revoke", ids[0])
                assert machine(admin, env, "show-key", ids[0])["revoked_at"]
                refused = machine(admin, env, "reset", ids[0], code=6)
                assert refused["error"] == (
                    "This key is revoked and cannot be moved to a new computer. "
                    "Issue a new key if the student needs access."
                )
                assert redeem(url(day8), keys[0], device)[0] == 403
                assert renew_request(url(day8), stored)[0] == 403
                day16 = day8 + timedelta(days=8)
                assert launch_at(day16) == 42
                spin_until(lambda: not license_file.exists())

                def inactive(dialog: ActivationDialog) -> int:
                    assert dialog.status.text() == INACTIVE.message and dialog.key.isEnabled()
                    assert not dialog.submit.isEnabled()
                    return dialog.result()

                with patch.object(ActivationDialog, "exec", inactive):
                    assert launch_at(day16) == 0
                assert started[-1] == utc_text(day16)
                print("Revocation returned 403, removed the license after handoff, and showed inactive on next launch.")

                def claim(digest: str) -> int:
                    return redeem(url(issued), keys[1], digest)[0]

                with ThreadPoolExecutor(max_workers=2) as pool:
                    statuses = sorted(pool.map(claim, (FIRST, SECOND)))
                assert statuses == [200, 403], statuses
                print(f"Concurrent different-device claims returned {statuses}.")

                assert qt_activate(manager, url(issued), keys[2], device, license_file, trusted) is None
                renewable = license_file.read_bytes()
                machine(admin, env, "reset", ids[2])
                assert renew_request(url(day8), renewable)[0] == 403
                status, fixture = redeem(url(issued), keys[2], FIRST)
                assert status == 200 and valid_license(fixture, FIRST, trusted).state is LicenseState.VALID
                assert renew_request(url(day8), renewable)[0] == 403
                print("Reset denied the old device's renewal both before and after replacement activation.")
                outer = json.loads(fixture)
                signature = outer["signature"]
                outer["signature"] = ("B" if signature[0] == "A" else "A") + signature[1:]
                assert renew_request(url(day8), json.dumps(outer).encode())[0] == 403
                assert post(url(day8).removesuffix("/activate") + "/renew", {"license": " " * 2048})[0] == 400
                print("Renewal rejected a tampered envelope with 403 and an oversized request with 400.")
                changed = keys[2][:-1] + ("A" if keys[2][-1] != "A" else "B")
                assert redeem(url(issued), changed, FIRST)[0] == 403
                assert redeem(url(issued), keys[2], FIRST + "\n")[0] == 400
                assert redeem(url(issued), keys[2] + " " * 2048, FIRST)[0] == 400
                assert_rejections(stored, device, trusted, pkcs8)
                capture_time = issued + timedelta(days=31)
                status, capture_renewed = renew_request(url(capture_time), fixture)
                assert status == 200
                assert valid_license(capture_renewed, FIRST, trusted, now=capture_time).state is LicenseState.VALID
                (evidence / "interop.json").write_text(json.dumps({
                    "public_key_hex": trusted[KID].hex(), "device_id": FIRST, "envelope": json.loads(fixture),
                    "renewed_envelope": json.loads(capture_renewed),
                }, indent=2) + "\n", encoding="utf-8")
                machine(admin, env, "reset", ids[2])
                assert qt_activate(manager, url(issued), keys[2], device, license_file, trusted) is None

                check_throttle(admin, env, base)

            network = machine(admin, env, "whoami", code=5)
            assert "Check your internet connection" in network["error"]
            print("With the Worker stopped, the admin CLI returned JSON exit 5 and network guidance.")

            day30 = issued + timedelta(days=30)
            assert valid_license(license_file.read_bytes(), device, trusted, now=day30).state is LicenseState.VALID
            day31 = issued + timedelta(days=31)
            assert valid_license(license_file.read_bytes(), device, trusted, now=day31).state is LicenseState.EXPIRED
            try:
                renew_request(url(day31), fixture)
            except URLError:
                pass
            else:
                raise AssertionError("The local Worker is still reachable.")

            real_exec = ActivationDialog.exec

            def outage_then_retry(dialog: ActivationDialog) -> int:
                dialog.show()
                spin_until(lambda: dialog.status.text() == RECONNECTING)
                assert dialog.progress.isVisible()
                spin_until(lambda: dialog.status.text() == OFFLINE_EXPIRED.message)
                assert dialog.submit.text() == "Try again" and dialog.submit.hasFocus()
                assert dialog.key.isEnabled() and dialog.key.text() == ""
                dialog.key.setText(keys[2])
                assert dialog.submit.text() == "Activate"
                dialog.key.clear()
                assert dialog.submit.text() == "Try again"
                print("Day 31 with Worker down: auto-reconnect, offline-expired, Retry and usable key entry.")
                with running_worker(dev_command, work, env, port, worker_log):
                    QTimer.singleShot(0, dialog.submit.click)
                    return real_exec(dialog)

            with patch.object(ActivationDialog, "exec", outage_then_retry):
                assert launch_at(day31) == 42 and started[-1] == utc_text(day31)
            renewed = payload(license_file.read_bytes())
            assert renewed["issued_at"] == utc_text(issued) and renewed["checked_at"] == utc_text(day31)
            assert renewed["valid_until"] == utc_text(day31 + timedelta(days=30))
            print("Retry renewed an expired license and started the app without a key.")
        finally:
            (evidence / "worker-requests.log").write_text("\n".join(requests()) + "\n", encoding="utf-8")

        bypass = subprocess.run(
            [sys.executable, "-m", "activation.entry", "--automation-package-runtime-probe"],
            cwd=ROOT, capture_output=True, text=True, timeout=20,
        )
        assert bypass.returncode != 0 and "requires an output path" in bypass.stderr, bypass.stderr
        print("Gated entry forwarded the first automation argument to the upstream runtime probe.")
        check_dialog([sys.executable, "-m", "activation.entry"], evidence / "source-dialog.png", ROOT)


def staging() -> None:
    app = QApplication([])
    manager = QNetworkAccessManager(app)
    url = os.environ["RCMS_STAGING_URL"]
    trusted = {KID: bytes.fromhex(os.environ["RCMS_STAGING_PUBLIC_KEY"])}
    env = {**os.environ, "RCMS_ADMIN_URL": url.removesuffix("/v1/activate"),
           "RCMS_ADMIN_TOKEN": os.environ["RCMS_STAGING_ADMIN_TOKEN"]}
    row = machine(CLI, env, "issue", "--name", "Staging verification",
                  "--email", f"staging-{secrets.token_hex(8)}@example.test", "--workshop", "Staging verification")
    key: str = row["key"]
    device = device_id()
    with tempfile.TemporaryDirectory(prefix="rcms-staging-") as directory:
        path = Path(directory) / "license.json"
        assert qt_activate(manager, url, key, device, path, trusted) is None
        status, same_device = redeem(url, key, device)
        assert status == 200 and payload(same_device)["issued_at"] == payload(path.read_bytes())["issued_at"]
        assert qt_activate(manager, url, key, SECOND, path, trusted) == DENIED
        verify_offline(path, trusted)
    print("Staging Qt redemption, same-device retry, second-device denial and fresh-process offline validation passed.")


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if sys.platform == "win32":
        os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ["WINDIR"]) / "Fonts"))
    if sys.argv[1:] == ["--staging"]:
        staging()
    elif len(sys.argv) == 2:
        local(Path(sys.argv[1]))
    else:
        raise SystemExit("Pass an evidence directory or --staging.")
