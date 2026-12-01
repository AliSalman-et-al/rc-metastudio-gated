"""Capture and check every real activation dialog state on local Qt."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from time import monotonic
from typing import cast

from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QLabel, QWidget

from rc_metastudio import launch, qt_layout

from activation import client
from activation.entry import ACTIVATING, CHECKING, RECONNECTING, RETRY, SUBTITLE, ActivationDialog
from activation.keys import decode_base64url
from activation.license import LicenseState, valid_license

DEVICE = "a" * 64
KEY = "RCMS-ABCD-EFGH-JKLM-NPQR-STUV-WXYZ-2345"
DEFAULT_FIXTURE = Path(__file__).resolve().parents[1] / "evidence/2026-12-01-renewal/interop.json"


def capture(output: Path, mode: str, fixture_path: Path) -> None:
    # PyQt's stubs describe these namespace functions as instance methods.
    key_click = cast(Callable[[QWidget, Qt.Key], None], QTest.keyClick)
    wait = cast(Callable[[int], None], QTest.qWait)
    app = QApplication(sys.argv[:1])
    scheme = Qt.ColorScheme.Dark if mode == "dark" else Qt.ColorScheme.Light
    hints = app.styleHints()
    assert hints is not None
    hints.setColorScheme(scheme)
    launch.configure_application(app)
    app.processEvents()
    print(f"{mode}: {app.platformName()}, "
          f"Qt={QT_VERSION_STR}, PyQt={PYQT_VERSION_STR}, scale={os.environ['QT_SCALE_FACTOR']}", flush=True)

    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert fixture["device_id"] == DEVICE
    envelope = json.dumps(fixture["envelope"]).encode()
    renewed = json.dumps(fixture["renewed_envelope"]).encode()
    trusted = {fixture["envelope"]["kid"]: bytes.fromhex(fixture["public_key_hex"])}
    checked_at = datetime.fromisoformat(json.loads(decode_base64url(fixture["envelope"]["payload"]))["checked_at"])
    release = Event()
    release_renewal = Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            size = int(self.headers["Content-Length"])
            request = json.loads(self.rfile.read(size))
            if self.path.endswith("/v1/renew"):
                assert request == {"license": fixture["envelope"]}
                if self.path.startswith("/hold/"):
                    release_renewal.wait(5)
                    self.send_response(503)
                    response = b""
                elif self.path.startswith("/valid/"):
                    self.send_response(200)
                    response = renewed
                else:
                    self.send_response(403)
                    response = b""
                self.send_header("Content-Length", str(len(response)))
                self.end_headers()
                self.wfile.write(response)
                return
            assert request == {"activation_key": KEY.replace("-", ""), "device_id": DEVICE}
            if self.path == "/hold":
                release.wait(5)
                return
            response = envelope if self.path == "/valid" else b"{}"
            status = int(self.path.removeprefix("/")) if self.path[1:].isdigit() else 200
            self.send_response(status)
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, tempfile.TemporaryDirectory() as directory:
        port = server.server_port
        server_thread = Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            path = Path(directory) / "license.json"
            dlg = ActivationDialog(path, DEVICE, trusted_keys=trusted, now=checked_at)
            dlg.show()
            dlg.activateWindow()
            app.processEvents()
            width = dlg.width()
            assert dlg.key.hasFocus()
            assert dlg.submit.isDefault() and not dlg.submit.isEnabled()
            assert not dlg.cancel.isDefault() and not dlg.cancel.autoDefault()
            assert dlg.progress.isHidden() and dlg.status.isHidden()

            def shot(name: str, dialog: ActivationDialog) -> None:
                app.processEvents()
                assert dialog.isVisible()
                assert dialog.width() == width, (name, dialog.width(), width)
                assert qt_layout.readable_link_color(dialog.palette()).name() in dialog.support.text()
                dark = dialog.palette().window().color().lightness() < 128
                assert dark == (scheme == Qt.ColorScheme.Dark), (name, dialog.palette().window().color().name())
                for label in dialog.findChildren(QLabel):
                    if mode != "light-150" and label.text() == SUBTITLE:
                        assert label.fontMetrics().horizontalAdvance(SUBTITLE) <= label.contentsRect().width()
                    if label.isVisible() and label.wordWrap():
                        assert label.height() >= label.heightForWidth(label.width()), (
                            name, label.text(), label.height(), label.heightForWidth(label.width()),
                        )
                image = dialog.grab()
                expected_dpr = 1.5 if mode == "light-150" else 1.0
                assert image.devicePixelRatio() == expected_dpr, (name, image.devicePixelRatio())
                assert image.save(str(output / f"{mode}-{name}.png"), "PNG")
                print(f"{mode}-{name}: {dialog.width()} × {dialog.height()} logical pixels", flush=True)

            shot("01-empty", dlg)
            empty_height = dlg.height()
            dlg.key.setText(" ")
            assert not dlg.submit.isEnabled() and dlg.status.isHidden()
            dlg.key.setText(KEY)
            assert dlg.submit.isEnabled() and dlg.submit.isDefault() and dlg.status.isHidden()
            shot("02-filled", dlg)
            for widget in (dlg.support, dlg.submit, dlg.cancel, dlg.key):
                key_click(dlg, Qt.Key.Key_Tab)
                assert widget.hasFocus(), type(widget).__name__

            def submit(route: str, target: Path = path) -> None:
                url = f"http://127.0.0.1:{port}/{route}" if route else ""
                dlg.path = target
                dlg.url = url
                focused = dlg.focusWidget()
                assert focused is not None
                key_click(focused, Qt.Key.Key_Return)

            submit("hold")
            reply = dlg._reply
            assert reply is not None and reply.isRunning()
            assert dlg.progress.isVisible() and not dlg.key.isEnabled() and not dlg.submit.isEnabled()
            assert dlg.cancel.isEnabled() and dlg.focusWidget() is dlg
            assert dlg.progress.accessibleName() == "Activating RC MetaStudio"
            key_click(dlg, Qt.Key.Key_Return)
            assert dlg._reply is reply and dlg.isVisible()
            shot("03-activating", dlg)
            dlg.cancel.click()
            assert reply.isFinished() and dlg.result() == QDialog.DialogCode.Rejected
            assert not dlg.isVisible() and not path.exists() and dlg.status.text() == "Activating…"
            release.set()
            print("Cancel aborted the active reply and the completion did not change the dialog.", flush=True)
            dlg.deleteLater()

            dlg = ActivationDialog(path, DEVICE, trusted_keys=trusted, now=checked_at)
            dlg.show()
            dlg.activateWindow()
            app.processEvents()

            def wait_for_completion() -> None:
                deadline = monotonic() + 5
                while dlg.progress.isVisible() and monotonic() < deadline:
                    wait(10)
                assert not dlg.progress.isVisible()

            invalid_parent = Path(directory) / "file"
            invalid_parent.touch()
            errors = (
                ("04-bad-format", "RCMS-ABCD", "400", path, client.BAD_FORMAT),
                ("05-denied", KEY, "403", path, client.DENIED),
                ("06-bad-request", KEY, "400", path, client.BAD_REQUEST),
                ("07-unavailable", KEY, "503", path, client.UNAVAILABLE),
                ("08-rate-limited", KEY, "429", path, client.RATE_LIMITED),
                ("09-not-configured", KEY, "", path, client.NOT_CONFIGURED),
                ("10-invalid-license", KEY, "invalid", path, client.INVALID_LICENSE),
                ("11-save-failure", KEY, "valid", invalid_parent / "license.json", client.SAVE_FAILED),
            )
            for name, key, route, target, error in errors:
                if error is client.RATE_LIMITED:
                    assert dlg.status.text() == client.UNAVAILABLE.message and dlg.submit.hasFocus()
                else:
                    dlg.key.setText(key)
                    assert dlg.status.isHidden() and not dlg.status.property("rcmsInlineError")
                submit(route, target)
                wait_for_completion()
                assert dlg.status.text() == error.message and dlg.status.property("rcmsInlineError")
                assert dlg.submit.isEnabled() and dlg.submit.isDefault() and dlg.key.isEnabled()
                if error.kind == client.ErrorKind.KEY:
                    assert dlg.key.hasFocus() and dlg.key.selectedText() == key
                else:
                    assert dlg.submit.hasFocus()
                shot(name, dlg)
                if error is client.UNAVAILABLE:
                    continue  # Press Enter on Activate to retry this key without editing it.
                # Edit the value to exercise clearing and reuse this dialog.
                dlg.key.setText(f"{key} ")
                assert dlg.status.isHidden() and not dlg.status.property("rcmsInlineError")
                app.processEvents()
                assert dlg.height() == empty_height

            dlg.key.setText(KEY)
            submit("valid")
            wait_for_completion()
            assert dlg.status.text() == "Activated. Starting RC MetaStudio…"
            assert not dlg.status.property("rcmsInlineError")
            assert not dlg.key.isEnabled() and dlg.key.text() == KEY
            assert not dlg.submit.isEnabled() and not dlg.cancel.isEnabled()
            assert dlg.submit.text() == ACTIVATING
            assert valid_license(path.read_bytes(), DEVICE, trusted, now=checked_at).state is LicenseState.VALID
            shot("13-success", dlg)
            deadline = monotonic() + 2
            while dlg.isVisible() and monotonic() < deadline:
                wait(10)
            assert not dlg.isVisible() and dlg.result() == QDialog.DialogCode.Accepted
            dlg.deleteLater()

            failed = ActivationDialog(None, None)
            failed.show()
            failed.activateWindow()
            app.processEvents()
            assert not failed.key.isEnabled() and not failed.submit.isEnabled() and not failed.submit.isDefault()
            assert failed.cancel.isDefault() and failed.cancel.hasFocus() and failed.cancel.text() == "Close"
            assert failed.status.text() == client.DEVICE_FAILURE.message and failed.status.property("rcmsInlineError")
            shot("12-device-failure", failed)
            key_click(failed, Qt.Key.Key_Return)
            assert not failed.isVisible() and failed.result() == QDialog.DialogCode.Rejected
            failed.deleteLater()

            dlg = ActivationDialog(
                path, DEVICE, expired=envelope, trusted_keys=trusted, now=checked_at + timedelta(days=31),
                url=f"http://127.0.0.1:{port}/hold/v1/activate",
            )
            dlg.start()
            dlg.show()
            dlg.activateWindow()
            app.processEvents()
            assert dlg.status.text() == RECONNECTING and not dlg.status.property("rcmsInlineError")
            assert dlg.progress.isVisible() and not dlg.key.isEnabled()
            assert dlg.submit.text() == CHECKING and not dlg.submit.isEnabled()
            assert dlg.progress.accessibleName() == "Checking your license"
            shot("14-reconnecting", dlg)
            release_renewal.set()
            wait_for_completion()
            assert dlg.status.text() == client.OFFLINE_EXPIRED.message and dlg.submit.text() == RETRY
            assert dlg.submit.hasFocus() and dlg.key.isEnabled() and dlg.status.property("rcmsInlineError")
            shot("15-offline-expired", dlg)
            dlg.url = f"http://127.0.0.1:{port}/v1/activate"
            dlg.submit.click()
            wait_for_completion()
            assert dlg.status.text() == client.INACTIVE.message and dlg.key.hasFocus()
            assert dlg.status.property("rcmsInlineError") and dlg.key.isEnabled() and not dlg.submit.isEnabled()
            assert not path.exists()
            shot("16-no-longer-active", dlg)
            dlg.reject()
            dlg.deleteLater()

            path.write_bytes(envelope)
            dlg = ActivationDialog(
                path, DEVICE, expired=envelope, trusted_keys=trusted, now=checked_at + timedelta(days=31),
                url=f"http://127.0.0.1:{port}/valid/v1/activate",
            )
            dlg.start()
            dlg.show()
            wait_for_completion()
            assert dlg.status.text() == "License confirmed. Starting RC MetaStudio…"
            assert dlg.submit.text() == CHECKING and not dlg.submit.isEnabled() and not dlg.cancel.isEnabled()
            assert path.read_bytes() == renewed
            shot("17-renewal-success", dlg)
            deadline = monotonic() + 2
            while dlg.isVisible() and monotonic() < deadline:
                wait(10)
            assert not dlg.isVisible() and dlg.result() == QDialog.DialogCode.Accepted
            dlg.deleteLater()
        finally:
            release.set()
            release_renewal.set()
            server.shutdown()
            server_thread.join()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--mode", choices=("light", "dark", "light-150"))
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if args.mode:
        capture(output, args.mode, args.fixture)
        return
    for mode, scale in (("light", "1"), ("dark", "1"), ("light-150", "1.5")):
        environment = {
            **os.environ, "QT_ENABLE_HIGHDPI_SCALING": "0", "QT_FONT_DPI": "96", "QT_SCALE_FACTOR": scale,
        }
        subprocess.run(
            [sys.executable, "-m", "activation.scripts.capture_dialog_states", str(output), "--mode", mode,
             "--fixture", str(args.fixture.resolve())],
            env=environment, check=True,
        )


if __name__ == "__main__":
    main()
