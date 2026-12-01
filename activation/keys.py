import base64
import re

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
KEY_ID = re.compile(rf"[{ALPHABET}]{{12}}", re.ASCII)
KEY = re.compile(rf"RCMS[{ALPHABET}]{{28}}", re.ASCII)
DIGEST = re.compile(r"[0-9a-f]{64}", re.ASCII)
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", re.ASCII)


def normalize_key(value: str) -> str:
    if value.isascii():
        canonical = value.translate(str.maketrans("", "", "- \t\r\n")).upper()
        if KEY.fullmatch(canonical):
            return canonical
    raise ValueError("Invalid activation key format.")


def decode_base64url(value: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError("Invalid base64url.")
    data = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    if base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii") != value:
        raise ValueError("Non-canonical base64url.")
    return data
