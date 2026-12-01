"""Manage admin access using the Cloudflare owner's Wrangler login."""

import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

WORKER = Path(__file__).resolve().parents[1] / "worker"
NOW = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"
LIST_NAMES = "SELECT name FROM admins WHERE removed_at IS NULL ORDER BY name;"


def execute(environment: str | None, sql: str, *, roster: bool = False) -> list[dict[str, Any]]:
    options = ["rcms-activation-local", "--local"]
    if environment:
        options = [f"rcms-activation-{environment}", "--remote", "--env", environment]
    elif state := os.environ.get("RCMS_LOCAL_D1_STATE"):
        options += ["--persist-to", state]
    npx = "npx.cmd" if sys.platform == "win32" else "npx"
    with TemporaryDirectory(prefix="rcms-owner-") as temporary:
        path = Path(temporary) / "admin.sql"
        command = [npx, "--no-install", "wrangler", "d1", "execute", *options, "--json", "--yes"]
        if roster and environment:
            # Remote file ingestion returns counts only. Read back names with a fixed, credential-free query.
            command += ["--command", LIST_NAMES]
        else:
            path.write_text(sql, encoding="utf-8")
            command += ["--file", str(path)]
        result = subprocess.run(
            command, cwd=WORKER, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=120,
            env={**os.environ, "WRANGLER_LOG_PATH": str(path.with_suffix(".log")), "WRANGLER_SEND_METRICS": "false"},
        )
    # Wrangler diagnostics may contain SQL. Emit only fixed messages and public result fields.
    if result.returncode != 0:
        raise RuntimeError("D1 rejected the command. Check your Wrangler login, migrations, and admin name.")
    output = result.stdout
    if environment and not roster:
        # Remote file ingestion writes progress to stdout before its JSON array.
        _, progress_separator, payload = output.partition(b"\n[\n")
        if progress_separator:
            output = b"[\n" + payload
    return json.loads(output)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    location = parser.add_mutually_exclusive_group(required=True)
    location.add_argument("--local", action="store_true")
    location.add_argument("--env", choices=("staging", "production"))
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("add", "remove"):
        commands.add_parser(command).add_argument("name")
    commands.add_parser("list")
    args = parser.parse_args()
    try:
        if args.command == "list":
            execute(args.env, f"INSERT INTO audit (action, at) VALUES ('admin_list', {NOW});")
            query = execute(args.env, LIST_NAMES, roster=True)
            print("\n".join(row["name"] for row in query[0]["results"]) or "No active admins.")
            return 0

        name = args.name.strip()
        if not name or len(name) > 100 or name.casefold() == "owner" or re.search(r"[\x00-\x1f\x7f-\x9f]", name):
            parser.error("Enter an admin name of 1 to 100 characters. The name 'owner' is reserved.")
        literal = "'" + name.replace("'", "''") + "'"
        if args.command == "add":
            token = secrets.token_hex(32)
            digest = hashlib.sha256(token.encode("ascii")).hexdigest()
            execute(
                args.env,
                f"INSERT INTO admins (name, token_hash, created_at) VALUES ({literal}, '{digest}', {NOW});",
            )
            print(f"Added {name}. Send this .env line privately. This is the only time it is shown.\n"
                  f"RCMS_ADMIN_TOKEN={token}")
            return 0

        mutation = execute(
            args.env,
            f"UPDATE admins SET token_hash = NULL, removed_at = {NOW} "
            f"WHERE name = {literal} AND removed_at IS NULL RETURNING name;",
        )[0]
        removed = mutation["meta"]["rows_written"] > 0 if args.env else bool(mutation["results"])
        if not removed:
            print("No active admin has that name. Run list to check it.", file=sys.stderr)
            return 4
        print(f"Removed {name}.")
        return 0
    except RuntimeError as error:
        print(error, file=sys.stderr)
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.TimeoutExpired):
        print("Could not complete the D1 command. Check Wrangler and run list before retrying.", file=sys.stderr)
    return 5


if __name__ == "__main__":
    raise SystemExit(main())
