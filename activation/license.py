import json
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from activation.ed25519 import verify
from activation.keys import KEY_ID, TIMESTAMP, decode_base64url

LIMIT = 2048
DOMAIN = b"RCMS-LICENSE-V1\x00"

# Install the production public key before cutting a gated release.
TRUSTED_KEYS: dict[str, bytes] = {}
WORKER_URL = ""


def valid_license(
    envelope: bytes, device: str, trusted_keys: Mapping[str, bytes] = TRUSTED_KEYS
) -> bool:
    if not 0 < len(envelope) <= LIMIT:
        return False
    try:
        outer = json.loads(envelope.decode("utf-8"))
        if not isinstance(outer, dict) or set(outer) != {"kid", "payload", "signature"}:
            return False
        kid = outer["kid"]
        if not isinstance(kid, str) or kid not in trusted_keys:
            return False
        payload = decode_base64url(outer["payload"])
        signature = decode_base64url(outer["signature"])
        if not verify(trusted_keys[kid], DOMAIN + payload, signature):
            return False
        fields = json.loads(payload.decode("utf-8"))
        if not isinstance(fields, dict):
            return False
        issued_at = fields.get("issued_at")
        if not isinstance(issued_at, str) or not TIMESTAMP.fullmatch(issued_at):
            return False
        datetime.fromisoformat(issued_at)
        key_id = fields.get("key_id")
        return (
            type(fields.get("schema_version")) is int
            and fields["schema_version"] == 1
            and fields.get("kid") == kid
            and fields.get("product") == "rc-metastudio"
            and fields.get("edition") == "full"
            and "expires_at" in fields
            and fields["expires_at"] is None
            and fields.get("device_id") == device
            and isinstance(key_id, str)
            and bool(KEY_ID.fullmatch(key_id))
        )
    except (ValueError, TypeError, RecursionError):
        return False


def cached_license(path: Path, device: str, trusted_keys: Mapping[str, bytes] = TRUSTED_KEYS) -> bool:
    try:
        with path.open("rb") as file:
            return valid_license(file.read(LIMIT + 1), device, trusted_keys)
    except OSError:
        return False
