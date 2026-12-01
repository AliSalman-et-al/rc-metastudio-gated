"""Install the downstream repository's six Apple signing secrets."""

import argparse
import base64
import getpass
import secrets
import subprocess
from pathlib import Path

REPO = "AliSalman-et-al/rc-metastudio-gated"
NAMES = (
    "APPLE_CERTIFICATE_P12_BASE64",
    "APPLE_CERTIFICATE_PASSWORD",
    "APPLE_APP_SPECIFIC_PASSWORD",
    "APPLE_ID",
    "APPLE_TEAM_ID",
    "KEYCHAIN_PASSWORD",
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="List secret names without prompting or calling GitHub.")
    args = parser.parse_args()
    for name in NAMES:
        if args.dry_run:
            print(f"Would set {name} in {REPO}")
            continue
        if name == NAMES[0]:
            value = getpass.getpass(f"{name} (base64 or .p12 path): ")
            if value.lower().endswith(".p12"):
                value = base64.b64encode(Path(value).expanduser().read_bytes()).decode("ascii")
            if not base64.b64decode(value, validate=True):
                parser.error("The certificate must be nonempty.")
        elif name == "KEYCHAIN_PASSWORD":
            value = getpass.getpass("KEYCHAIN_PASSWORD (Enter to generate): ") or secrets.token_urlsafe(32)
        else:
            value = getpass.getpass(f"{name}: ")
        if not value:
            parser.error(f"{name} cannot be empty.")
        subprocess.run(["gh", "secret", "set", name, "-R", REPO], input=value, text=True, check=True)


if __name__ == "__main__":
    main()
