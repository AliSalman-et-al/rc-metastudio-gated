"""PyInstaller entry point for the gated distribution."""

import os
import subprocess
import sys
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from PyQt6.QtCore import QEvent, Qt, QTimer
from PyQt6.QtGui import QFontDatabase, QFontMetrics, QIcon, QPixmap
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply
from PyQt6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QVBoxLayout,
)

from rc_metastudio import adaptive_window, qt6_resources, qt_layout

from activation.client import (
    DEVICE_FAILURE, INACTIVE, SUPPORT, ActivationError, ErrorKind, activate, inactive_path,
    license_path, renew,
)
from activation.device import device_id
from activation.license import CHECK_INTERVAL, TRUSTED_KEYS, WORKER_URL, LicenseState, read_license, valid_license

TITLE = "Activate RC MetaStudio"
ICON = ":/misc/meta.png"
KEY_PLACEHOLDER = "RCMS-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX"
ACTIVATE = "Activate"
ACTIVATING = "Activating…"
CHECKING = "Checking…"
SUBTITLE = "One-time setup. Works offline with occasional online checks."
RECONNECTING = "Checking your license…"
RETRY = "Try again"


class ActivationDialog(QDialog):
    def __init__(
        self, path: Path | None, device: str | None, *, expired: bytes = b"",
        url: str = WORKER_URL, trusted_keys: Mapping[str, bytes] = TRUSTED_KEYS, now: datetime | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle(TITLE)
        qt6_resources.ensure_application_resources()
        self.setWindowIcon(QIcon(ICON))
        self.path = path
        self.device = device
        self.expired = expired
        self.url = url
        self.trusted_keys = trusted_keys
        self.now = now
        self._renewal_error: ActivationError | None = None
        self.manager = QNetworkAccessManager(self)
        self._reply: QNetworkReply | None = None
        self._rejected = False
        self._renewing = False
        self._error_shown = False

        base_pt = max(9.0, self.font().pointSizeF())
        secondary_font = self.font()
        secondary_font.setPointSizeF(max(8.5, base_pt - 1.0))
        key_font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        key_font.setPointSizeF(base_pt)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 20)
        layout.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(12)
        self._header_icon = QLabel()
        self._header_icon.setFixedSize(36, 36)
        self._scale_header_icon()
        header.addWidget(self._header_icon, alignment=Qt.AlignmentFlag.AlignVCenter)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        heading = QLabel(TITLE)
        qt_layout.configure_heading(heading, 1.35)
        titles.addWidget(heading)
        subtitle = QLabel(SUBTITLE)
        qt_layout.configure_context_label(subtitle)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        layout.addLayout(header)

        intro = QLabel(
            "Paste the license key from your email. Each key activates one computer. Reinstalling or updating "
            "on the same computer? Use the same key."
        )
        qt_layout.configure_context_label(intro)
        layout.addWidget(intro)

        key_group = QVBoxLayout()
        key_group.setSpacing(6)
        label = QLabel("&License key")
        self.key = QLineEdit()
        self.key.setFont(key_font)
        self.key.setClearButtonEnabled(True)
        self.key.setMaxLength(128)
        self.key.setPlaceholderText(KEY_PLACEHOLDER)
        self.key.setAccessibleName("License key")
        self.key.setAccessibleDescription("Starts with RCMS followed by seven 4-character groups separated by hyphens.")
        label.setBuddy(self.key)
        key_group.addWidget(label)
        key_group.addWidget(self.key)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setAccessibleName("Activating RC MetaStudio")
        self.progress.hide()
        key_group.addWidget(self.progress)

        self.status = QLabel()
        qt_layout.configure_context_label(self.status)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status.setAccessibleName("Activation status")
        self.status.hide()
        key_group.addWidget(self.status)
        layout.addLayout(key_group)

        privacy = QLabel(
            "Activation sends only your key and an anonymous device ID. Later checks send only your signed license. "
            "No personal or study data is sent."
        )
        privacy.setFont(secondary_font)
        privacy.setWordWrap(True)
        layout.addWidget(privacy)

        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFixedHeight(1)
        separator.setStyleSheet("border: none; background-color: palette(mid);")
        layout.addWidget(separator)

        footer = QVBoxLayout()
        footer.setSpacing(12)
        self.support = QLabel()
        self.support.setFont(secondary_font)
        self.support.setTextFormat(Qt.TextFormat.RichText)
        self.support.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.support.setOpenExternalLinks(True)
        self.support.setWordWrap(True)
        self.support.setAccessibleName("Support email")
        self._render_support()
        footer.addWidget(self.support)

        self.buttons = QDialogButtonBox(self)
        self.submit = QPushButton(ACTIVATE)
        self.buttons.addButton(self.submit, QDialogButtonBox.ButtonRole.AcceptRole)
        cancel = self.buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        assert cancel is not None
        self.cancel = cancel
        self.cancel.setAutoDefault(False)
        self.cancel.setDefault(False)
        self.submit.setAutoDefault(True)
        self.submit.setDefault(True)
        self.submit.setEnabled(False)
        self.submit.clicked.connect(self.start)
        self.buttons.rejected.connect(self.reject)
        footer.addWidget(self.buttons)
        layout.addLayout(footer)

        self.setTabOrder(self.key, self.support)
        self.setTabOrder(self.support, self.submit)
        self.setTabOrder(self.submit, self.cancel)
        self.key.textChanged.connect(self._key_changed)
        self.key.setFocus()

        key_min_w = QFontMetrics(key_font).horizontalAdvance(KEY_PLACEHOLDER) + 48
        preferred = max(480, key_min_w + 48)
        adaptive_window.set_content_preferred_width(self, 440, preferred)
        self._layout_controller = adaptive_window.register_adaptive_window(self, adaptive_window.WindowRole.TRANSACTIONAL)
        if path is None or device is None:
            self.complete(DEVICE_FAILURE)
        elif inactive_path(path).exists():
            self.complete(INACTIVE)

    def changeEvent(self, event: QEvent | None) -> None:
        super().changeEvent(event)
        if event is not None and event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange):
            if hasattr(self, "support"):
                self._render_support()

    def event(self, event: QEvent | None) -> bool:
        # QWidget delivers device-pixel-ratio changes through event(), outside changeEvent().
        if event is not None and event.type() == QEvent.Type.DevicePixelRatioChange and hasattr(self, "_header_icon"):
            self._scale_header_icon()
        return super().event(event)

    def _scale_header_icon(self) -> None:
        dpr = self.devicePixelRatioF()
        pixels = round(36 * dpr)
        pixmap = QPixmap(ICON).scaled(
            pixels, pixels, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
        )
        pixmap.setDevicePixelRatio(dpr)
        self._header_icon.setPixmap(pixmap)

    def _render_support(self) -> None:
        link = qt_layout.readable_link_color(self.palette()).name()
        self.support.setText(
            f'Need help or moving to a new computer? Email <a style="color: {link}" href="mailto:{SUPPORT}">{SUPPORT}</a>.'
        )

    def _set_status(self, text: str, *, error: bool = False, activating: bool = False) -> None:
        self._error_shown = error
        if error:
            qt_layout.style_inline_error(self.status)
        else:
            qt_layout.clear_inline_error(self.status)
        self.status.setText(text)
        self.status.setVisible(bool(text))
        self.progress.setVisible(activating)
        layout = self.layout()
        if layout is not None:
            layout.activate()
        self.resize(self.width(), self.sizeHint().height())

    def _key_changed(self) -> None:
        has_key = bool(self.key.text().strip())
        if self._error_shown:
            self._set_status("")
        if self._renewal_error is not None and not has_key:
            self._set_status(self._renewal_error.message, error=True)
        self.submit.setText(RETRY if self.expired and not has_key else ACTIVATE)
        self.submit.setEnabled(self.key.isEnabled() and (bool(self.expired) or has_key))

    def start(self) -> None:
        if self.path is None or self.device is None or self._reply is not None:
            return
        renewing = bool(self.expired) and not self.key.text().strip()
        if not renewing and not self.submit.isEnabled():
            return
        self._renewing = renewing
        self.key.setEnabled(False)
        self.submit.setEnabled(False)
        status = RECONNECTING if renewing else ACTIVATING
        self.submit.setText(CHECKING if renewing else ACTIVATING)
        self.progress.setAccessibleName("Checking your license" if renewing else "Activating RC MetaStudio")
        self.setFocus()
        self._set_status(status, activating=True)
        if renewing:
            self._reply = renew(
                self.manager, self.expired, self.device, self.path, self.complete_renewal,
                url=self.url, trusted_keys=self.trusted_keys, now=self.now,
            )
        else:
            self._reply = activate(
                self.manager, self.key.text(), self.device, self.path, self.complete,
                url=self.url, trusted_keys=self.trusted_keys, now=self.now,
            )

    def complete_renewal(self, error: ActivationError | None) -> None:
        if error is INACTIVE:
            self.expired = b""
            self._renewal_error = None
        else:
            self._renewal_error = error
        self.complete(error)

    def complete(self, error: ActivationError | None) -> None:
        self._reply = None
        if self._rejected:
            return
        if error is None:
            self.cancel.setEnabled(False)
            self.key.setClearButtonEnabled(False)
            self._set_status("License confirmed. Starting RC MetaStudio…" if self._renewing
                             else "Activated. Starting RC MetaStudio…")
            QTimer.singleShot(500, self.accept)
            return

        self.submit.setText(RETRY if self.expired and not self.key.text().strip() else ACTIVATE)
        if error.kind is ErrorKind.DEVICE:
            self.key.setEnabled(False)
            self.submit.setEnabled(False)
            self.submit.setAutoDefault(False)
            self.submit.setDefault(False)
            self.cancel.setText("Close")
            self.cancel.setDefault(True)
            self.cancel.setFocus()
        else:
            self.key.setEnabled(True)
            self.submit.setEnabled(error is not INACTIVE)
            if error.kind is ErrorKind.KEY:
                self.key.setFocus()
                self.key.selectAll()
            else:
                self.submit.setFocus()
        self._set_status(error.message, error=True)

    def reject(self) -> None:
        if not self.cancel.isEnabled():
            return
        self._rejected = True
        if self._reply is not None and self._reply.isRunning():
            self._reply.abort()
        super().reject()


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
    return launch_licensed(app, upstream_main, path, device)


def launch_licensed(
    app: QApplication, upstream_main: Callable[[], int], path: Path | None, device: str | None, *,
    url: str = WORKER_URL, trusted_keys: Mapping[str, bytes] = TRUSTED_KEYS, now: datetime | None = None,
) -> int:
    expired = b""
    if path is not None and device is not None and not inactive_path(path).exists():
        envelope = read_license(path)
        current = now if now is not None else datetime.now(UTC)
        license_check = valid_license(envelope, device, trusted_keys, now=current)
        if license_check.state is LicenseState.VALID:
            checked = license_check.checked_at
            if checked is not None and current - checked >= CHECK_INTERVAL:
                manager = QNetworkAccessManager(app)
                renew(manager, envelope, device, path, lambda _error: manager.deleteLater(),
                      url=url, trusted_keys=trusted_keys, now=now)
            return upstream_main()
        if license_check.state is LicenseState.EXPIRED:
            expired = envelope
    dialog = ActivationDialog(path, device, expired=expired, url=url, trusted_keys=trusted_keys, now=now)
    try:
        if expired:
            dialog.start()
        if screenshot := os.environ.get("RCMS_ACTIVATION_SCREENSHOT"):
            dialog.show()
            dialog.grab().save(screenshot, "PNG")
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
    finally:
        dialog.deleteLater()
    return upstream_main() if accepted else 0


if __name__ == "__main__":
    raise SystemExit(main())
