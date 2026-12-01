"""PyInstaller entry point for the gated distribution."""

import os
import subprocess
import sys
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtNetwork import QNetworkAccessManager
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QPushButton, QVBoxLayout

from activation.client import SUPPORT, activate, license_path
from activation.device import device_id
from activation.license import cached_license


class ActivationDialog(QDialog):
    def __init__(self, path: Path | None, device: str | None) -> None:
        super().__init__()
        self.setWindowTitle("Activate RC MetaStudio")
        self.setMinimumWidth(440)
        self.path = path
        self.device = device
        self.manager = QNetworkAccessManager(self)
        layout = QVBoxLayout(self)
        intro = QLabel("Enter your license key to activate RC MetaStudio. Internet is required only for activation.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        privacy = QLabel("Your device sends only an anonymous device fingerprint alongside the key.")
        privacy.setWordWrap(True)
        layout.addWidget(privacy)
        label = QLabel("&License key")
        self.key = QLineEdit()
        self.key.setMaxLength(512)
        self.key.setPlaceholderText("RCMS-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX")
        label.setBuddy(self.key)
        layout.addWidget(label)
        layout.addWidget(self.key)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        support = QLabel(f'Support: <a href="mailto:{SUPPORT}">{SUPPORT}</a>')
        support.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        support.setOpenExternalLinks(True)
        layout.addWidget(support)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.submit = QPushButton("Activate")
        buttons.addButton(self.submit, QDialogButtonBox.ButtonRole.AcceptRole)
        self.submit.setDefault(True)
        self.submit.clicked.connect(self.start)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.key.setFocus()
        if path is None or device is None:
            self.status.setText("Could not read the device fingerprint or application data location. Restart and retry.")
            self.key.setEnabled(False)
            self.submit.setEnabled(False)

    def start(self) -> None:
        if self.path is None or self.device is None or not self.submit.isEnabled():
            return
        self.status.setText("Activating…")
        self.key.setEnabled(False)
        self.submit.setEnabled(False)
        activate(self.manager, self.key.text(), self.device, self.path, self.complete)

    def complete(self, error: str | None) -> None:
        if error is None:
            self.key.clear()
            self.accept()
        else:
            self.status.setText(error)
            self.key.setEnabled(True)
            self.submit.setEnabled(True)


def main() -> int:
    from rc_metastudio.__main__ import main as upstream_main

    # The upstream Windows packager passes a project path and this environment flag.
    if os.environ.get("RCMS_STARTUP_PROJECT_SMOKE") == "1" or (
        len(sys.argv) > 1 and sys.argv[1].startswith("--automation-")
    ):
        return upstream_main()

    from rc_metastudio import app_error_handler, launch

    app = app_error_handler.get_or_create_application(sys.argv)
    launch.configure_application(app)
    try:
        path, device = license_path(), device_id()
    except (OSError, ValueError, subprocess.SubprocessError):
        path, device = None, None
    if path is not None and device is not None and cached_license(path, device):
        return upstream_main()
    dialog = ActivationDialog(path, device)
    try:
        if screenshot := os.environ.get("RCMS_ACTIVATION_SCREENSHOT"):
            dialog.show()
            dialog.grab().save(screenshot, "PNG")
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
    finally:
        dialog.manager.deleteLater()
        dialog.deleteLater()
    return upstream_main() if accepted else 0


if __name__ == "__main__":
    raise SystemExit(main())
