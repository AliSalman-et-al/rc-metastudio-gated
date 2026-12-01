"""Owner CLI. Run as python -m activation.admin."""

import argparse
import base64
import csv
import getpass
import hashlib
import hmac
import os
import secrets
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from activation.keys import ALPHABET, KEY_ID, normalize_key

ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "activation/worker"
NPX = "npx.cmd" if sys.platform == "win32" else "npx"
COLUMNS = ("key_id", "recipient", "issued_at")


def timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def display_key(secret: bytes, key_id: str) -> str:
    if not KEY_ID.fullmatch(key_id):
        raise ValueError("Invalid key ID.")
    digest = hmac.digest(secret, b"rcms-key-v1\x00" + key_id.encode("ascii"), hashlib.sha256)
    bits = int.from_bytes(digest[:10], "big")
    tag = "".join(ALPHABET[(bits >> shift) & 31] for shift in range(75, -1, -5))
    symbols = key_id + tag
    return "RCMS-" + "-".join(symbols[index:index + 4] for index in range(0, 28, 4))


def key_id_from(value: str) -> str:
    if KEY_ID.fullmatch(value):
        return value
    return normalize_key(value)[4:16]


def hmac_secret(environment: str) -> bytes:
    name = f"RCMS_{environment.upper()}_HMAC_SECRET_B64"
    value = os.environ.get(name) or getpass.getpass(f"{name}: ")
    decoded = base64.b64decode(value, validate=True)
    if len(decoded) != 32:
        raise ValueError("The HMAC secret must encode 32 bytes.")
    return decoded


def ledger_path(environment: str) -> Path:
    default = Path.home() / "RCMS-Licensing" / f"ledger-{environment}.csv"
    path = Path(os.environ.get(f"RCMS_{environment.upper()}_LEDGER", str(default))).expanduser().resolve()
    if path.is_relative_to(ROOT):
        raise ValueError("The private ledger must be outside the repository.")
    return path


def read_ledger(path: Path) -> list[dict[str, str]]:
    try:
        with path.open(encoding="utf-8", newline="") as file:
            reader = csv.DictReader(file)
            if reader.fieldnames != list(COLUMNS):
                raise ValueError("Invalid ledger header.")
            return list(reader)
    except FileNotFoundError:
        return []


def issue(path: Path, count: int, recipients: list[str], secret: bytes) -> None:
    if count < 1 or len(recipients) > count:
        raise ValueError("Use a positive count and at most one recipient per key.")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = path.with_suffix(path.suffix + ".lock")
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as error:
        raise ValueError("Ledger is locked by another issuer. Check for an interrupted issue run.") from error
    os.close(descriptor)
    keys: list[str] = []
    try:
        existing = read_ledger(path)
        used = {row["key_id"] for row in existing}
        rows = []
        for index in range(count):
            while True:
                key_id = "".join(secrets.choice(ALPHABET) for _ in range(12))
                if key_id not in used:
                    used.add(key_id)
                    break
            keys.append(display_key(secret, key_id))
            rows.append((key_id, recipients[index] if index < len(recipients) else "", timestamp()))
        temporary = path.with_suffix(path.suffix + ".tmp")
        with os.fdopen(os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w",
                       encoding="utf-8", newline="") as file:
            try:
                writer = csv.writer(file)
                writer.writerow(COLUMNS)
                writer.writerows(tuple(row[column] for column in COLUMNS) for row in existing)
                writer.writerows(rows)
                file.flush()
                os.fsync(file.fileno())
            except BaseException:
                file.close()
                temporary.unlink()
                raise
        os.replace(temporary, path)
    finally:
        lock.unlink()
    for key in keys:
        print(key)


def d1(command: str, environment: str, key_id: str, local: bool) -> int:
    if not KEY_ID.fullmatch(key_id):
        raise ValueError("Invalid key ID.")
    statements = {
        "status": f"""SELECT '{key_id}' AS key_id,
            (SELECT activated_at FROM activations WHERE key_id = '{key_id}') AS activated_at,
            (SELECT revoked_at FROM revocations WHERE key_id = '{key_id}') AS revoked_at""",
        "reset": f"DELETE FROM activations WHERE key_id = '{key_id}'",
        "revoke": f"INSERT OR IGNORE INTO revocations VALUES ('{key_id}', '{timestamp()}')",
    }
    # Wrangler accepts SQL text here. The only interpolated input is an allowlisted ID.
    sql = " ".join(statements[command].split())
    options = ["rcms-activation-local", "--local"] if local else [
        f"rcms-activation-{environment}", "--remote", "--env", environment,
    ]
    prefix = [NPX, "--no-install", "wrangler"]
    if local and (state := os.environ.get("RCMS_LOCAL_D1_STATE")):
        prefix = ["node", str(WORKER / "node_modules/wrangler/bin/wrangler.js")]
        options += ["--persist-to", state]
    return subprocess.run(
        [*prefix, "d1", "execute", *options, "--command", sql, "--json"],
        cwd=WORKER,
        check=False,
    ).returncode


def main() -> int:
    parser = argparse.ArgumentParser(prog="rcms-admin", description=__doc__)
    parser.add_argument("--env", required=True, choices=("staging", "production"))
    commands = parser.add_subparsers(dest="command", required=True)
    issuer = commands.add_parser("issue")
    issuer.add_argument("--count", type=int, required=True)
    issuer.add_argument("--to", action="append", default=[])
    commands.add_parser("find").add_argument("text")
    for name, description in (
        ("key", "Regenerate a key from its ID."),
        ("status", "Show activation and revocation status."),
        ("reset", "Allow a replacement device and cut off the old device at its next renewal."),
        ("revoke", "Block activation and cut off the existing device at its next renewal."),
    ):
        command = commands.add_parser(name, help=description, description=description)
        command.add_argument("key_id")
        if name != "key":
            command.add_argument("--local", action="store_true", help="Use disposable local D1.")
    args = parser.parse_args()
    try:
        if args.command == "issue":
            issue(ledger_path(args.env), args.count, args.to, hmac_secret(args.env))
        elif args.command == "find":
            query = args.text.casefold()
            writer = csv.DictWriter(sys.stdout, fieldnames=COLUMNS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(
                row for row in read_ledger(ledger_path(args.env))
                if any(query in row[column].casefold() for column in COLUMNS)
            )
        elif args.command == "key":
            print(display_key(hmac_secret(args.env), key_id_from(args.key_id)))
        else:
            return d1(args.command, args.env, key_id_from(args.key_id), args.local)
    except (OSError, ValueError) as error:
        parser.exit(1, f"rcms-admin: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
