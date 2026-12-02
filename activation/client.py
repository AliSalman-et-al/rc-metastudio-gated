import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto
from pathlib import Path

from PyQt6.QtCore import QByteArray, QFileDevice, QIODevice, QLockFile, QSaveFile, QStandardPaths, QTimer, QUrl
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from activation.keys import normalize_key
from activation.license import LIMIT, TRUSTED_KEYS, WORKER_URL, LicenseState, read_license, valid_license

SUPPORT = "contactresearchconsultancy@gmail.com"


class ErrorKind(Enum):
    KEY = auto()
    TRANSIENT = auto()
    DEVICE = auto()


@dataclass(frozen=True)
class ActivationError:
    kind: ErrorKind
    message: str


BAD_FORMAT = ActivationError(
    ErrorKind.KEY,
    "That doesn't look like a complete license key. Check that you copied the full key from your email "
    "(RCMS followed by seven 4-character groups).",
)
DENIED = ActivationError(
    ErrorKind.KEY,
    "This license key couldn't be activated. It may be mistyped, already used on another computer, or no longer active. "
    "Check the key from your email, or email support below to reset it for a new computer.",
)
BAD_REQUEST = ActivationError(
    ErrorKind.KEY,
    "The activation server couldn't process this request. Check that your license key was copied completely and try "
    "again, or email support below.",
)
UNAVAILABLE = ActivationError(
    ErrorKind.TRANSIENT,
    "Couldn't reach the activation server. Check your internet connection and try again. If you're on a university "
    "or hospital network, a firewall or VPN may be blocking it.",
)
RATE_LIMITED = ActivationError(ErrorKind.TRANSIENT, "Too many attempts. Wait a minute and try again.")
NOT_CONFIGURED = ActivationError(
    ErrorKind.TRANSIENT,
    "Activation isn't configured in this copy of RC MetaStudio. Email support below for an updated installer.",
)
INVALID_LICENSE = ActivationError(
    ErrorKind.TRANSIENT,
    "The activation server returned an unreadable license. Try again in a moment, or email support below if this "
    "continues.",
)
SAVE_FAILED = ActivationError(
    ErrorKind.TRANSIENT,
    "RC MetaStudio couldn't save your license on this computer. Check your free disk space and user-folder "
    "permissions, then try again or email support below.",
)
DEVICE_FAILURE = ActivationError(
    ErrorKind.DEVICE,
    "RC MetaStudio couldn't identify this computer or access its local settings folder. Close and reopen the app to "
    "try again, or email support below if this continues.",
)

OFFLINE_EXPIRED = ActivationError(
    ErrorKind.TRANSIENT,
    "RC MetaStudio needs to confirm your license online. Check your internet connection or VPN and try again. "
    "You don't need to re-enter your key.",
)
INACTIVE = ActivationError(
    ErrorKind.KEY,
    "This license is no longer active on this computer. It may have been moved to another computer or "
    "deactivated. Enter your key again above, or email support below for help.",
)


def inactive_path(path: Path) -> Path:
    return path.with_suffix(".inactive")


def license_path() -> Path:
    folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    if not folder:
        raise OSError("Application data directory is unavailable.")
    return Path(folder) / "license.json"


def save_license(path: Path, envelope: bytes) -> None:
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
    done: Callable[[ActivationError | None], None],
    *,
    url: str = WORKER_URL,
    trusted_keys: Mapping[str, bytes] = TRUSTED_KEYS,
    now: datetime | None = None,
) -> QNetworkReply | None:
    """Start activation and return the reply if a request was sent."""
    try:
        canonical = normalize_key(key)
    except ValueError:
        done(BAD_FORMAT)
        return None

    return request_license(
        manager, {"activation_key": canonical, "device_id": device}, device, path, done, url, trusted_keys, now,
    )


def renew(
    manager: QNetworkAccessManager,
    envelope: bytes,
    device: str,
    path: Path,
    done: Callable[[ActivationError | None], None],
    *,
    url: str = WORKER_URL,
    trusted_keys: Mapping[str, bytes] = TRUSTED_KEYS,
    now: datetime | None = None,
) -> QNetworkReply | None:
    return request_license(
        manager, {"license": json.loads(envelope)}, device, path, done, url, trusted_keys, now,
        previous=envelope,
    )


def update_cache(path: Path, envelope: bytes, previous: bytes | None, *, inactive: bool = False) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = QLockFile(str(path.with_suffix(".lock")))
    if not lock.tryLock(0):
        raise OSError("Another instance is updating the license.")
    try:
        # A response for a superseded cache must not change a newer activation.
        if previous is not None and read_license(path) != previous:
            raise OSError("The cached license changed during renewal.")
        marker = inactive_path(path)
        if inactive:
            marker.touch()
            path.unlink(missing_ok=True)
        else:
            save_license(path, envelope)
            marker.unlink(missing_ok=True)
    finally:
        lock.unlock()


def request_license(
    manager: QNetworkAccessManager,
    body: dict[str, object],
    device: str,
    path: Path,
    done: Callable[[ActivationError | None], None],
    url: str,
    trusted_keys: Mapping[str, bytes],
    now: datetime | None,
    *,
    previous: bytes | None = None,
) -> QNetworkReply | None:
    endpoint = QUrl(url)
    if not endpoint.isValid() or not endpoint.host() or (
        endpoint.scheme() != "https"
        and not (url != WORKER_URL and endpoint.scheme() == "http" and endpoint.host() in {"127.0.0.1", "::1"})
    ):
        done(NOT_CONFIGURED)
        return None
    if previous is not None:
        if not endpoint.path().endswith("/v1/activate"):
            done(NOT_CONFIGURED)
            return None
        endpoint.setPath(endpoint.path().removesuffix("/activate") + "/renew")
    request = QNetworkRequest(endpoint)
    request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
    request.setAttribute(
        QNetworkRequest.Attribute.RedirectPolicyAttribute,
        QNetworkRequest.RedirectPolicy.ManualRedirectPolicy,
    )
    request.setAttribute(QNetworkRequest.Attribute.CookieLoadControlAttribute, QNetworkRequest.LoadControl.Manual)
    request.setAttribute(QNetworkRequest.Attribute.CookieSaveControlAttribute, QNetworkRequest.LoadControl.Manual)
    reply = manager.post(request, QByteArray(json.dumps(body).encode()))
    if reply is None:
        done(OFFLINE_EXPIRED if previous is not None else UNAVAILABLE)
        return None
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
        if status == 200 and len(received) > LIMIT:
            done(INVALID_LICENSE)
        elif error == QNetworkReply.NetworkError.OperationCanceledError:
            done(OFFLINE_EXPIRED if previous is not None else UNAVAILABLE)
        elif status == 403:
            if previous is None:
                done(DENIED)
            else:
                try:
                    update_cache(path, b"", previous, inactive=True)
                except OSError:
                    done(SAVE_FAILED)
                else:
                    done(INACTIVE)
        elif status == 429:
            done(RATE_LIMITED)
        elif status == 400:
            done(BAD_REQUEST)
        elif status != 200 or error != QNetworkReply.NetworkError.NoError:
            done(OFFLINE_EXPIRED if previous is not None else UNAVAILABLE)
        elif valid_license(bytes(received), device, trusted_keys, now=now).state is not LicenseState.VALID:
            done(INVALID_LICENSE)
        else:
            try:
                update_cache(path, bytes(received), previous)
            except OSError:
                done(SAVE_FAILED)
            else:
                done(None)

    reply.readyRead.connect(read)
    reply.finished.connect(finished)
    return reply
