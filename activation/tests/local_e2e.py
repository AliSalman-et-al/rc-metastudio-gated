"""Drive Qt networking, the Worker, local D1 and the owner CLI."""

import base64
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Generator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from PyQt6.QtCore import QEventLoop, QStandardPaths
from PyQt6.QtNetwork import QNetworkAccessManager
from PyQt6.QtWidgets import QApplication

from rc_metastudio import launch

from activation.admin import ALPHABET, ROOT, WORKER, display_key
from activation.client import DENIED, ActivationError, activate, license_path
from activation.device import device_id
from activation.keys import decode_base64url, normalize_key
from activation.license import DOMAIN, cached_license, valid_license
from activation.scripts.check_packaged_dialog import check_dialog

KID = "rcms-2026-01"
FIRST = "a" * 64
SECOND = "b" * 64
WRANGLER = ["node", str(WORKER / "node_modules/wrangler/bin/wrangler.js")]


def encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def redeem(url: str, key: str, device: str) -> tuple[int, bytes]:
    request = Request(
        url, data=json.dumps({"activation_key": key, "device_id": device}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=10) as reply:
            assert reply.headers["Cache-Control"] == "no-store"
            return reply.status, reply.read()
    except HTTPError as error:
        with error:
            assert error.headers["Cache-Control"] == "no-store"
            return error.code, error.read()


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


def run_admin(environment: dict[str, str], *arguments: str) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "activation.admin", "--env", "staging", *arguments],
        cwd=ROOT, env=environment, capture_output=True, text=True, timeout=40,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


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
        assert not valid_license(json.dumps({**original, field: first + changed[1:]}).encode(), device, trusted)
    assert not valid_license(envelope, SECOND, trusted)
    assert not valid_license(json.dumps({**original, "kid": "unknown"}).encode(), device, trusted)
    assert not valid_license(wrong_product(envelope, pkcs8), device, trusted)
    print("Rejected tampered payload, tampered signature, wrong device, unknown kid and independently signed wrong product.")


def verify_offline(path: Path, trusted: dict[str, bytes]) -> None:
    proof = (
        "from pathlib import Path; from activation.device import device_id; "
        "from activation.license import cached_license; import sys; "
        "assert cached_license(Path(sys.argv[1]), device_id(), {sys.argv[2]: bytes.fromhex(sys.argv[3])})"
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
from activation.license import cached_license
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
assert cached_license(path, device_id(), {sys.argv[4]: bytes.fromhex(sys.argv[5])})
"""
    subprocess.run(
        [sys.executable, "-c", proof, version, bumped, str(path), KID, trusted[KID].hex()],
        check=True, timeout=10,
    )
    print(f"Fresh process upgraded {version} to {bumped}, used the same version-free license path "
          "and accepted the cached license.")


def issued_at(envelope: bytes) -> str:
    outer = json.loads(envelope)
    payload = json.loads(decode_base64url(outer["payload"]))
    return str(payload["issued_at"])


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
        backup = scratch / "throwaway.secrets.json"
        subprocess.run(
            ["node", "activation/scripts/worker_secrets.mjs", "staging", str(backup), "--generate-only"],
            cwd=ROOT, check=True, stdout=subprocess.DEVNULL, timeout=10,
        )
        material = json.loads(backup.read_text(encoding="utf-8"))
        trusted = {KID: bytes.fromhex(material["public_key"])}
        secret = material["RCMS_HMAC_SECRET_B64"]
        pkcs8 = material["RCMS_SIGNING_KEY_PKCS8_B64"]
        (work / ".dev.vars").write_text(
            f"RCMS_HMAC_SECRET_B64={secret}\nRCMS_SIGNING_KEY_PKCS8_B64={pkcs8}\n", encoding="ascii",
        )
        state = str(scratch / "d1")
        env = {
            **os.environ, "RCMS_STAGING_HMAC_SECRET_B64": secret,
            "RCMS_STAGING_LEDGER": str(scratch / "ledger.csv"),
            "RCMS_LOCAL_D1_STATE": state, "WRANGLER_SEND_METRICS": "false",
        }
        subprocess.run(
            [*WRANGLER, "d1", "migrations", "apply", "rcms-activation-local", "--local", "--persist-to", state],
            cwd=work, check=True, env=env, timeout=30,
        )
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        url = f"http://127.0.0.1:{port}/v1/activate"
        dev_command = [*WRANGLER, "dev", "--local", "--ip", "127.0.0.1", "--port", str(port), "--persist-to", state]
        # Dev output remains temporary because configuration diagnostics can describe secret bindings.
        with (scratch / "wrangler.log").open("wb") as log:
            server = subprocess.Popen(dev_command, cwd=work, env=env, stdout=log, stderr=subprocess.STDOUT)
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
                device = device_id()
                keys = run_admin(env, "issue", "--count", "3", "--to", "Local test recipient").splitlines()
                assert len(keys) == 3
                ids = [normalize_key(key)[4:16] for key in keys]
                assert run_admin(env, "key", ids[0]) == keys[0]
                assert run_admin(env, "key", keys[0]) == keys[0]
                ledger = run_admin(env, "find", "local test")
                assert ids[0] in ledger and ids[1] not in ledger and keys[0] not in ledger
                assert '"activated_at": null' in run_admin(env, "status", keys[0], "--local")
                print("CLI issued, regenerated, found and queried keys. Ledger output contains no activation keys.")

                assert not cached_license(license_file, device, trusted)
                status, discarded = redeem(url, keys[0], device)
                assert status == 200, status
                assert not license_file.exists()
                time.sleep(1.05)
                formatted_key = "\u00a0" + "".join(
                    part + separator for part, separator in zip(
                        keys[0].lower().split("-"), "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u00a0",
                        strict=True,
                    )
                )
                assert qt_activate(manager, url, formatted_key, device, license_file, trusted) is None
                stored = license_file.read_bytes()
                assert cached_license(license_file, device, trusted) and normalize_key(keys[0]).encode() not in stored
                print("Qt activation normalized seven Unicode dash variants and NBSP, verified the Worker "
                      "signature and saved a usable offline license.")
                verify_version_upgrade(license_file, app.applicationVersion(), trusted)

                original_issued_at = issued_at(stored)
                license_file.unlink()
                assert not cached_license(license_file, device, trusted)
                assert qt_activate(manager, url, keys[0], device, license_file, trusted) is None
                restored = license_file.read_bytes()
                assert cached_license(license_file, device, trusted)
                assert issued_at(restored) == original_issued_at
                print(f"Re-entering the same key after deleting license.json restored the original "
                      f"issued_at ({original_issued_at}) on the same device.")

                assert discarded == stored and redeem(url, keys[0], device) == (200, stored)
                assert qt_activate(manager, url, keys[0], SECOND, scratch / "denied.json", trusted) == DENIED
                assert not (scratch / "denied.json").exists()
                print("Discarded response followed by same-device retry yielded byte-identical envelopes. Second device denied.")
                assert '"activated_at": null' not in run_admin(env, "status", ids[0], "--local")
                run_admin(env, "reset", ids[0], "--local")
                assert redeem(url, keys[0], SECOND)[0] == 200
                run_admin(env, "revoke", keys[0], "--local")
                assert '"revoked_at": null' not in run_admin(env, "status", ids[0], "--local")
                assert redeem(url, keys[0], SECOND)[0] == 403
                print("CLI reset permitted a replacement. CLI revoke denied future redemption.")

                def claim(digest: str) -> int:
                    return redeem(url, keys[1], digest)[0]

                with ThreadPoolExecutor(max_workers=2) as pool:
                    statuses = sorted(pool.map(claim, (FIRST, SECOND)))
                assert statuses == [200, 403], statuses
                print(f"Concurrent different-device claims returned {statuses}.")
                status, fixture = redeem(url, keys[2], FIRST)
                assert status == 200 and valid_license(fixture, FIRST, trusted)
                changed = keys[2][:-1] + ("A" if keys[2][-1] != "A" else "B")
                assert redeem(url, changed, FIRST)[0] == 403
                assert redeem(url, keys[2], FIRST + "\n")[0] == 400
                assert redeem(url, keys[2] + " " * 2048, FIRST)[0] == 400
                assert_rejections(stored, device, trusted, pkcs8)
                (evidence / "interop.json").write_text(json.dumps({
                    "public_key_hex": trusted[KID].hex(), "device_id": FIRST, "envelope": json.loads(fixture),
                }, indent=2) + "\n", encoding="utf-8")
            finally:
                if sys.platform == "win32":
                    subprocess.run(
                        ["taskkill", "/PID", str(server.pid), "/T", "/F"],
                        capture_output=True, timeout=10, check=False,
                    )
                else:
                    server.terminate()
                server.wait(timeout=10)
                if sys.platform == "win32":
                    time.sleep(0.5)  # Let terminated workerd children release SQLite handles.

        try:
            redeem(url, keys[0], device)
        except URLError:
            pass
        else:
            raise AssertionError("The local activation endpoint is still reachable.")
        verify_offline(license_file, trusted)
        print("Fresh Python process accepted the local license with the activation endpoint down.")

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
    secret = base64.b64decode(os.environ["RCMS_STAGING_HMAC_SECRET_B64"], validate=True)
    url = os.environ["RCMS_STAGING_URL"]
    trusted = {KID: bytes.fromhex(os.environ["RCMS_STAGING_PUBLIC_KEY"])}
    key = display_key(secret, "".join(secrets.choice(ALPHABET) for _ in range(12)))
    device = device_id()
    with tempfile.TemporaryDirectory(prefix="rcms-staging-") as directory:
        path = Path(directory) / "license.json"
        assert qt_activate(manager, url, key, device, path, trusted) is None
        assert redeem(url, key, device) == (200, path.read_bytes())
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
