import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum, auto
from pathlib import Path

from activation.ed25519 import verify
from activation.keys import KEY_ID, TIMESTAMP, decode_base64url

LIMIT = 2048
DOMAIN = b"RCMS-LICENSE-V2\x00"
CHECK_INTERVAL = timedelta(days=7)
VALIDITY = timedelta(days=30)

# Install the production public key before cutting a gated release.
TRUSTED_KEYS: dict[str, bytes] = {
    "rcms-2026-01": bytes.fromhex("65a355d0f6e9d802b6db7ef9c52c992a793d59918c69ee46bd3ba801838f988d"),
}
WORKER_URL = "https://rcms-activation.dev-rconsultancy.workers.dev/v1/activate"


class LicenseState(Enum):
    INVALID = auto()
    EXPIRED = auto()
    VALID = auto()


@dataclass(frozen=True)
class LicenseCheck:
    state: LicenseState
    checked_at: datetime | None = None


INVALID = LicenseCheck(LicenseState.INVALID)


def timestamp(value: object) -> datetime:
    if not isinstance(value, str) or not TIMESTAMP.fullmatch(value):
        raise ValueError("Invalid license timestamp.")
    return datetime.fromisoformat(value)


def valid_license(
    envelope: bytes, device: str, trusted_keys: Mapping[str, bytes] = TRUSTED_KEYS, *, now: datetime | None = None,
) -> LicenseCheck:
    if not 0 < len(envelope) <= LIMIT:
        return INVALID
    try:
        outer = json.loads(envelope.decode("utf-8"))
        if not isinstance(outer, dict) or set(outer) != {"kid", "payload", "signature"}:
            return INVALID
        kid = outer["kid"]
        if not isinstance(kid, str) or kid not in trusted_keys:
            return INVALID
        payload = decode_base64url(outer["payload"])
        signature = decode_base64url(outer["signature"])
        if not verify(trusted_keys[kid], DOMAIN + payload, signature):
            return INVALID
        fields = json.loads(payload.decode("utf-8"))
        if not isinstance(fields, dict) or set(fields) != {
            "schema_version", "kid", "key_id", "product", "device_id", "issued_at", "checked_at", "valid_until", "edition",
        }:
            return INVALID
        issued_at = timestamp(fields["issued_at"])
        checked_at = timestamp(fields["checked_at"])
        valid_until = timestamp(fields["valid_until"])
        key_id = fields["key_id"]
        if not (
            type(fields["schema_version"]) is int
            and fields["schema_version"] == 2
            and fields["kid"] == kid
            and fields["product"] == "rc-metastudio"
            and fields["edition"] == "full"
            and fields["device_id"] == device
            and isinstance(key_id, str)
            and KEY_ID.fullmatch(key_id)
            and issued_at <= checked_at
            and valid_until - checked_at == VALIDITY
        ):
            return INVALID
        current = now if now is not None else datetime.now(UTC)
        return LicenseCheck(LicenseState.EXPIRED if current > valid_until else LicenseState.VALID, checked_at)
    except (ValueError, TypeError, RecursionError):
        return INVALID


def read_license(path: Path) -> bytes:
    try:
        with path.open("rb") as file:
            return file.read(LIMIT + 1)
    except OSError:
        return b""
