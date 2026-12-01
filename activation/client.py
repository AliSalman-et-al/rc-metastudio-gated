import json
from collections.abc import Callable, Mapping
from pathlib import Path

from PyQt6.QtCore import QByteArray, QFileDevice, QIODevice, QSaveFile, QStandardPaths, QTimer, QUrl
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from activation.keys import normalize_key
from activation.license import LIMIT, TRUSTED_KEYS, WORKER_URL, valid_license

SUPPORT = "contactresearchconsultancy@gmail.com"
DENIED = "This key is unknown, revoked, or already used on another device."
UNAVAILABLE = "Could not contact the activation service. Check your internet connection and retry."


def license_path() -> Path:
    folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    if not folder:
        raise OSError("Application data directory is unavailable.")
    return Path(folder) / "license.json"


def save_license(path: Path, envelope: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    file = QSaveFile(str(path))
    file.setDirectWriteFallback(False)
    if not file.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError("Could not open license file.")
    permissions = QFileDevice.Permission.ReadOwner | QFileDevice.Permission.WriteOwner
    if not file.setPermissions(permissions) or file.write(envelope) != len(envelope):
        file.cancelWriting()
        raise OSError("Could not write license file.")
    if not file.commit():
        raise OSError("Could not save license file.")


def activate(
    manager: QNetworkAccessManager,
    key: str,
    device: str,
    path: Path,
    done: Callable[[str | None], None],
    *,
    url: str = WORKER_URL,
    trusted_keys: Mapping[str, bytes] = TRUSTED_KEYS,
) -> None:
    """Start activation on Qt's asynchronous network stack."""
    try:
        canonical = normalize_key(key)
    except ValueError as error:
        done(str(error))
        return

    endpoint = QUrl(url)
    if not endpoint.isValid() or (
        endpoint.scheme() != "https"
        and not (url != WORKER_URL and endpoint.scheme() == "http" and endpoint.host() in {"127.0.0.1", "::1"})
    ):
        done("The activation service is unavailable in this build.")
        return
    request = QNetworkRequest(endpoint)
    request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
    request.setAttribute(
        QNetworkRequest.Attribute.RedirectPolicyAttribute,
        QNetworkRequest.RedirectPolicy.ManualRedirectPolicy,
    )
    request.setAttribute(QNetworkRequest.Attribute.CookieLoadControlAttribute, QNetworkRequest.LoadControl.Manual)
    request.setAttribute(QNetworkRequest.Attribute.CookieSaveControlAttribute, QNetworkRequest.LoadControl.Manual)
    body = json.dumps({"activation_key": canonical, "device_id": device}).encode()
    reply = manager.post(request, QByteArray(body))
    if reply is None:
        done(UNAVAILABLE)
        return
    reply.setReadBufferSize(LIMIT + 1)
    timer = QTimer(reply)
    timer.setSingleShot(True)
    timer.timeout.connect(reply.abort)
    timer.start(15_000)
    received = bytearray()

    def read_available() -> None:
        count = min(reply.bytesAvailable(), LIMIT + 1 - len(received))
        if count > 0:
            received.extend(bytes(reply.read(count)))

    def read() -> None:
        read_available()
        if len(received) > LIMIT:
            reply.abort()

    def finished() -> None:
        timer.stop()
        read_available()
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        error = reply.error()
        reply.deleteLater()
        if status == 403:
            done(DENIED)
        elif status == 429:
            done("Too many activation requests. Wait a minute, then retry.")
        elif status == 400:
            done("The activation service rejected the request.")
        elif status != 200 or error != QNetworkReply.NetworkError.NoError:
            done(UNAVAILABLE)
        elif not valid_license(bytes(received), device, trusted_keys):
            done("The activation service returned an invalid license.")
        else:
            try:
                save_license(path, bytes(received))
            except OSError:
                done("Could not save the license. Check your application data permissions and retry.")
            else:
                done(None)

    reply.readyRead.connect(read)
    reply.finished.connect(finished)
