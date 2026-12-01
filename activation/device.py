import hashlib
import plistlib
import re
import subprocess
import sys
from pathlib import Path
from uuid import UUID


def device_id() -> str:
    if sys.platform == "win32":
        import winreg

        platform = "windows"
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
            access=winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
        ) as key:
            raw, _ = winreg.QueryValueEx(key, "MachineGuid")
    elif sys.platform == "darwin":
        platform = "macos"
        result = subprocess.check_output(
            ["/usr/sbin/ioreg", "-a", "-rd1", "-c", "IOPlatformExpertDevice"],
            timeout=5,
        )
        entries = plistlib.loads(result)
        if not isinstance(entries, list) or not entries or not isinstance(entries[0], dict):
            raise ValueError("Missing platform identifier.")
        raw = entries[0].get("IOPlatformUUID")
    elif sys.platform == "linux":
        platform = "linux"
        raw = Path("/etc/machine-id").read_text(encoding="ascii")
    else:
        raise ValueError("Unsupported platform.")

    if not isinstance(raw, str) or not raw.isascii():
        raise ValueError("Invalid platform identifier.")
    normalized = raw.strip().lower()
    if platform == "linux":
        if not re.fullmatch(r"[0-9a-f]{32}", normalized) or normalized == "0" * 32:
            raise ValueError("Invalid machine ID.")
    else:
        identifier = UUID(normalized)
        if not identifier.int:
            raise ValueError("Invalid machine UUID.")
        normalized = str(identifier)
    return hashlib.sha256(f"rc-metastudio:device:v1\0{platform}\0{normalized}".encode("ascii")).hexdigest()
