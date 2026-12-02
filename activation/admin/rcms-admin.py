"""Issue and manage RC MetaStudio license keys. Requires Python 3.10 or later."""

from __future__ import annotations

import argparse
import csv
import getpass
import json
import os
import re
import shutil
import ssl
import sys
import tempfile
import unicodedata
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

if sys.version_info < (3, 10):
    print("This tool requires Python 3.10 or newer. Please update Python from python.org.", file=sys.stderr)
    if sys.stdin.isatty() and sys.stderr.isatty():
        try:
            input("Press Enter to close...")
        except (EOFError, KeyboardInterrupt):
            pass
    raise SystemExit(2)


# The deployed Worker origin and student download link.
PRODUCTION_URL = "https://rcms-activation.dev-rconsultancy.workers.dev"
DOWNLOAD_URL = "https://drive.google.com/drive/folders/18JpGM1Iyk2NNt49QoPePcm_pMQv_sJ48"
EMAIL_BODY = """Hi {name},

Your RC MetaStudio license key is:
{key}

1. Download RC MetaStudio from this link:
   {download_url}
2. Open RC MetaStudio and paste this key when asked to activate.

Each key activates one computer. If you move to a new computer or need help, email contactresearchconsultancy@gmail.com.
"""
AUTH_HELP = "Your token is missing, invalid, or removed. Please ask the owner for a new token, then run setup."
IDENTIFIER_HELP = (
    "Enter an email like ada@example.com, a 12-character key ID, or a full RCMS key. "
    "Use 'find' (option 2) if you only know the student's name."
)
REVOKED_HELP = (
    "This key is revoked and cannot be moved to a new computer. Issue a new key if the student needs access."
)
ENV_FILE = Path(__file__).resolve().with_name(".env")
TOKEN = "RCMS_ADMIN_TOKEN"
URL = "RCMS_ADMIN_URL"
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_{}|~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
COLUMNS = ("name", "email", "workshop")
Row = dict[str, Any]


class AdminError(Exception):
    def __init__(self, code: int, message: str, candidates: list[Row] | None = None):
        super().__init__(message)
        self.code = code
        self.candidates = candidates


class Cancelled(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def __init__(self, **kwargs: Any):
        if sys.version_info >= (3, 14):
            kwargs["color"] = False
        super().__init__(**kwargs)

    def error(self, message: str) -> NoReturn:
        raise AdminError(2, f"{message}. Run with --help for usage.")

    def print_help(self, file: Any = None) -> None:
        if file is None and "--json" in sys.argv[1:]:
            print(json.dumps({"help": self.format_help()}))
        else:
            super().print_help(file)


class NoRedirect(HTTPRedirectHandler):
    # Never forward the bearer token to a redirect destination.
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def normalize_token(raw: str) -> str:
    value = raw.strip()
    if value.upper().startswith(TOKEN + "="):
        value = value.split("=", 1)[1].strip()
    return unquote(value)


def clean_user_path(raw: str) -> str:
    value = unquote(raw.strip().removeprefix("& ").strip())
    if os.name != "nt":
        value = re.sub(r"""\\([ '"()&;\\])""", r"\1", value)
    return value


def check_configured_url(url: str) -> None:
    if url.rstrip("/").lower() == "https://rcms-activation.replace-me.workers.dev":
        raise AdminError(5, "This script is missing the server URL. Ask the owner for an updated copy of "
                            "rcms-admin.py (or set RCMS_ADMIN_URL in .env).")


def read_settings() -> tuple[str, str]:
    settings: dict[str, str] = {}
    try:
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.partition("=")
            if separator and key.strip() in (TOKEN, URL):
                settings[key.strip()] = unquote(value.strip())
    except FileNotFoundError:
        pass
    return os.environ.get(TOKEN, settings.get(TOKEN, "")), os.environ.get(URL, settings.get(URL, PRODUCTION_URL))


class Client:
    def __init__(self, token: str, url: str):
        if not token:
            raise AdminError(3, "No admin token is configured. Run setup first (or set RCMS_ADMIN_TOKEN).")
        if not re.fullmatch(r"[a-fA-F0-9]{64}", token):
            raise AdminError(3, AUTH_HELP)
        check_configured_url(url)
        try:
            origin = urlsplit(url)
            valid_port = origin.port is None or origin.port > 0
        except ValueError:
            raise AdminError(2, "Check RCMS_ADMIN_URL. Enter the HTTPS address supplied by the owner.") from None
        if (not origin.hostname or not valid_port or origin.username is not None or origin.path not in ("", "/")
                or origin.query or origin.fragment or any(character.isspace() for character in url)
                or (origin.scheme != "https" and
                    (origin.scheme != "http" or origin.hostname not in ("127.0.0.1", "::1")))):
            raise AdminError(2, "Check RCMS_ADMIN_URL. Enter an HTTPS origin, or use HTTP on 127.0.0.1 or ::1 for testing.")
        self.url = url.rstrip("/")
        self.token = token
        self.opener = build_opener(NoRedirect())

    def call(self, route: str, **data: Any) -> Row:
        request = Request(self.url + "/v1/admin/" + route, headers={
            "Authorization": "Bearer " + self.token,
            "Content-Type": "application/json",
            "User-Agent": "RCMetaStudio-Admin",
        }, data=None if route == "whoami" else json.dumps(data, ensure_ascii=False).encode("utf-8"))
        try:
            with self.opener.open(request, timeout=20) as reply:
                result = json.load(reply)
                if not isinstance(result, dict):
                    raise ValueError("Invalid response")
                return result
        except HTTPError as error:
            with error:
                try:
                    body = json.load(error)
                except (OSError, ValueError):
                    body = None
                kind = body.get("error") if isinstance(body, dict) else None
                key_route = route in {"keys/resolve", "keys/show", "keys/reset", "keys/revoke"}
                errors = {
                    400: (2, IDENTIFIER_HELP if kind == "invalid_identifier" else
                          "The service rejected the input. Check the fields and try again."),
                    401: (3, AUTH_HELP),
                    404: (4, "No key was found for that email or key ID. Check the spelling or use Find a student to search.")
                         if key_route else
                         (5, "The service endpoint was not found. Check RCMS_ADMIN_URL or ask the owner for help."),
                    409: (6, REVOKED_HELP if kind == "revoked" else
                          "The request conflicts with the current records. Check the student's keys and retry."),
                    429: (5, "Too many requests. Wait a minute and try again."),
                }
                code, message = errors.get(error.code, (5, "The service is unavailable. Check the URL and try again later."))
            raise AdminError(code, message) from None
        except (URLError, TimeoutError, ssl.SSLError) as error:
            reason = error.reason if isinstance(error, URLError) else error
            if isinstance(reason, ssl.SSLCertVerificationError):
                if sys.platform == "darwin":
                    raise AdminError(5, "The HTTPS certificate could not be verified. In your Python folder in "
                                     "Applications, run Install Certificates.command, then retry.") from None
                raise AdminError(5, "The HTTPS certificate could not be verified. Check your system certificates "
                                 "or ask the owner to check the service URL.") from None
            raise AdminError(5, "Could not reach the service. Check your internet connection and URL, then try again.") from None
        except (OSError, ValueError):
            raise AdminError(5, "Could not read the service response. Check the URL and try again.") from None

    def collect(self, route: str, **data: Any) -> list[Row]:
        rows: list[Row] = []
        while True:
            page = self.call(route, **data)
            rows.extend(page["rows"])
            if page["next"] is None:
                return rows
            data["after"] = page["next"]


def read_answer(prompt: str) -> str:
    print(prompt, end="", file=sys.stderr, flush=True)
    line = sys.stdin.readline()
    if not line:
        raise EOFError
    return line.strip()


def pause_if_tty(prompt: str = "Press Enter to return to the menu...") -> None:
    if sys.stdin.isatty():
        try:
            input("\n" + prompt)
        except (EOFError, KeyboardInterrupt):
            pass


def setup(no_input: bool, *, allow_cancel: bool = False) -> Row:
    if no_input:
        raise AdminError(2, "Setup requires a token prompt. Run setup without --no-input or set RCMS_ADMIN_TOKEN.")
    _, url = read_settings()
    check_configured_url(url)
    if sys.stdin.isatty():
        print("Paste the token (or the full RCMS_ADMIN_TOKEN=... line) from the owner.", file=sys.stderr)
        ending = " (or Enter on a blank line to cancel)." if allow_cancel else "."
        print("Characters stay hidden as you paste. Press Enter when done" + ending, file=sys.stderr)
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                token = getpass.getpass("Token: ")
            except getpass.GetPassWarning:
                raise AdminError(2, "This terminal cannot hide typing. Open PowerShell or Terminal and run setup again.") from None
    else:
        token = read_answer("Token: ")
    token = normalize_token(token)
    if not token:
        if allow_cancel:
            return {"cancelled": True}
        raise AdminError(2, "No token entered. Paste the token from the owner and try again.")
    if not re.fullmatch(r"[a-fA-F0-9]{64}", token):
        raise AdminError(3, "That does not look like a valid token (expected 64 letters/digits, or the "
                            "RCMS_ADMIN_TOKEN=... line). Copy the full token again and retry.")
    client = Client(token, url)
    result = client.call("whoami")
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=ENV_FILE.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(f"{TOKEN}={token}\n")
            if client.url != PRODUCTION_URL:
                file.write(f"{URL}={client.url}\n")
        temporary.replace(ENV_FILE)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)
    if os.environ.get(TOKEN, token) != token:
        print("The environment still takes precedence. Clear RCMS_ADMIN_TOKEN to use the saved token.", file=sys.stderr)
    return {**result, "env_path": str(ENV_FILE)}


def check_field(field: str, value: str) -> str:
    value = value.strip()
    limit = {"name": 100, "email": 254, "workshop": 80}[field]
    if not value or len(value) > limit or re.search(r"[\x00-\x1f\x7f-\x9f]", value):
        raise AdminError(2, f"Enter a {field} with 1 to {limit} characters and no line breaks or control characters.")
    if field == "email" and not EMAIL.fullmatch(value):
        raise AdminError(2, "Enter an email like ada@example.com.")
    return value.lower() if field == "email" else value


def read_students(source: Path) -> list[dict[str, str]]:
    try:
        with source.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.reader(file, strict=True)
            header = [field.strip().lower() for field in next(reader, ())]
            # Extra columns (phone, affiliation...) are ignored so a sign-up sheet can be used as is.
            if any(header.count(field) != 1 for field in COLUMNS):
                raise AdminError(2, "Line 1 needs the headers name, email and workshop, each once. Fix the header and retry.")
            students: list[dict[str, str]] = []
            problems: list[str] = []
            line = reader.line_num + 1
            try:
                for values in reader:
                    if not any(value.strip() for value in values):
                        line = reader.line_num + 1
                        continue
                    if len(values) != len(header):
                        problems.append(f"Line {line}: expected {len(header)} columns, like the header row.")
                    else:
                        row: dict[str, str] = {}
                        for field, value in zip(header, values):
                            if field not in COLUMNS:
                                continue
                            try:
                                row[field] = check_field(field, value)
                            except AdminError as error:
                                problems.append(f"Line {line}: {error}")
                        students.append(row)
                    line = reader.line_num + 1
            except csv.Error:
                problems.append(f"Line {line}: invalid CSV. Check the quotes and commas from this line onward.")
    except (UnicodeError, csv.Error):
        raise AdminError(2, "Save the file as CSV UTF-8 with name,email,workshop headers and try again.") from None
    if problems:
        raise AdminError(2, "\n".join(problems) + "\nFix these rows and retry. No keys were issued.")
    if not students:
        raise AdminError(2, "Add at least one student row and try again.")
    return students


def display_cell(value: str, width: int) -> str:
    sizes = [0 if unicodedata.combining(char) else 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
             for char in value]
    if sum(sizes) <= width:
        return value + " " * (width - sum(sizes))
    if width < 4:
        return "." * width
    used = 0
    for index, size in enumerate(sizes):
        if used + size > width - 3:
            return value[:index] + "..." + " " * (width - used - 3)
        used += size
    return value


def key_status(row: Row) -> str:
    return "revoked" if row.get("revoked_at") else "active" if row.get("activated_at") else "unused"


def show_table(rows: list[Row], command: str, *, output: Any = None) -> None:
    if not rows:
        empty = {"find": "No matching students found.", "activity": "No recent activity.", "list": "No keys found."}
        print(empty[command], file=output)
        return
    activity = command == "activity"
    columns = (("at", "Time (UTC)", 16), ("actor", "Admin", 20), ("action", "Action", 16), ("target", "Target", 22)
               ) if activity else (
        ("key_id", "Key ID", 12), ("name", "Name", 16), ("email", "Email", 25),
        ("workshop", "Workshop", 14), ("status", "Status", 7),
    )
    print(" ".join(label.ljust(width) for _, label, width in columns).rstrip(), file=output)
    print(" ".join("-" * width for _, _, width in columns), file=output)
    for row in rows:
        values = {**row, "at": str(row.get("at") or "")[:16].replace("T", " "), "status": key_status(row)}
        print(" ".join(display_cell(str(values.get(name) or ""), width) for name, _, width in columns).rstrip(),
              file=output)
    count = len(rows)
    if activity:
        print(f"\nShowing {count} {'event' if count == 1 else 'events'}.", file=output)
    else:
        print(f"\n{count} {'key' if count == 1 else 'keys'}.", file=output)


def describe(row: Row, output: Any = None) -> None:
    status = {
        "active": "active (bound to a computer)",
        "unused": "unused (not linked to a computer)",
        "revoked": "revoked (permanently disabled)",
    }[key_status(row)]
    print(f"Student:  {row['name']}\nEmail:    {row['email']}\nWorkshop: {row['workshop']}\n"
          f"Key ID:   {row['key_id']}\nStatus:   {status}", file=output)


def resolve(client: Client, identifier: str, options: argparse.Namespace) -> Row:
    rows: list[Row] = client.call("keys/resolve", identifier=identifier_text(identifier))["rows"]
    if len(rows) == 1:
        return rows[0]
    if options.no_input:
        raise AdminError(6, "Several keys match. Run the command again with a key ID.", rows)
    for index, row in enumerate(rows, 1):
        print(f"\n{index}. [{key_status(row).upper()}]", file=sys.stderr)
        describe(row, sys.stderr)
    while True:
        choice = read_answer("Choose a key number or press Enter to cancel: ")
        if not choice:
            return {}
        if choice.isascii() and choice.isdigit() and len(choice) <= len(str(len(rows))) and 1 <= int(choice) <= len(rows):
            return rows[int(choice) - 1]
        print(f"Enter a number from 1 to {len(rows)}, or press Enter to cancel.", file=sys.stderr)


def confirm(text: str, options: argparse.Namespace) -> bool:
    if options.yes:
        return True
    if options.no_input:
        raise AdminError(2, f"{text} Confirmation is required. Rerun interactively or pass --yes.")
    return read_answer(text + " [y/N] ").lower() in ("y", "yes")


def issue_csv(client: Client, source: Path, output: Path, options: argparse.Namespace, *, guided: bool) -> Row:
    if source.is_dir():
        raise IsADirectoryError(0, "Expected a CSV file", source)
    students = read_students(source)
    if source.resolve() == output.resolve() or (output.exists() and source.samefile(output)):
        raise AdminError(2, "Choose a different path for --out so the input CSV stays intact.")
    if guided:
        print(f"Ready to issue keys for {len(students)} student(s) from {source.name}.")
        print("Workshops: " + ", ".join(sorted({student["workshop"] for student in students})))
        print(f"Output file: {output.resolve()}")
        if read_answer("Proceed with issuing keys? [Y/n] ").lower() not in ("", "y", "yes"):
            return {"cancelled": True}
    replace = output.exists()
    if replace and not confirm(f"Replace {output}?", options):
        return {"cancelled": True}
    rows: list[Row] = []
    temporary: Path | None = None
    try:
        # The BOM makes Excel read the file as UTF-8 instead of the ANSI code page, keeping non-ASCII names intact.
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="", dir=output.parent, delete=False) as file:
            temporary = Path(file.name)
            fields = (*COLUMNS, "key", "status")
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()
            for start in range(0, len(students), 200):
                chunk = students[start:start + 200]
                issued = client.call("keys/issue", students=chunk)["rows"]
                for student, row in zip(chunk, issued, strict=True):
                    record = {**student, "key": row["key"], "status": row["status"]}
                    writer.writerow(record)
                    rows.append(row)
        if replace:
            temporary.replace(output)
        else:
            # A file created after the confirmation check still needs explicit approval.
            with open(output, "xb", opener=_private_opener) as destination:
                try:
                    with temporary.open("rb") as data:
                        shutil.copyfileobj(data, destination)
                except OSError:
                    destination.close()
                    output.unlink(missing_ok=True)
                    raise
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)
    new = sum(row["status"] == "new" for row in rows)
    return {"output": str(output.resolve()), "rows": rows, "total": len(rows), "new": new, "existing": len(rows) - new}


def _private_opener(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)


def run(client: Client, args: argparse.Namespace, *, guided: bool = False) -> Row:
    command = args.command
    if command == "whoami":
        return client.call("whoami")
    if command == "issue":
        if args.out is not None and not args.out.strip():
            raise AdminError(2, "Enter a non-empty output path for --out.")
        if args.csv is not None:
            if any(value is not None for value in (args.name, args.email, args.workshop)):
                raise AdminError(2, "Use --csv by itself or give --name, --email and --workshop for one student.")
            if not args.csv.strip():
                raise AdminError(2, "Enter a non-empty path to the input CSV.")
            source = Path(args.csv).expanduser()
            output = Path(args.out).expanduser() if args.out else source.with_name(source.stem + "-keys.csv")
            return issue_csv(client, source, output, args, guided=guided)
        if args.out is not None or any(value is None for value in (args.name, args.email, args.workshop)):
            raise AdminError(2, "Use --name, --email and --workshop, or use --csv with optional --out.")
        student = {field: check_field(field, getattr(args, field)) for field in COLUMNS}
        return client.call("keys/issue", students=[student])["rows"][0]
    if command == "find":
        return {"rows": client.collect("keys/find", text=search_text(args.text.strip()))}
    if command == "list":
        query = {} if args.workshop is None else {"workshop": check_field("workshop", args.workshop)}
        return {"rows": client.collect("keys/list", **query)}
    if command == "activity":
        if not 1 <= args.limit <= 200:
            raise AdminError(2, "Set --limit to a number from 1 to 200 and try again.")
        return client.call("activity", limit=args.limit)

    row = resolve(client, args.identifier, args)
    if not row:
        return {"cancelled": True}
    key_id = row["key_id"]
    if command == "show-key":
        return client.call("keys/show", key_id=key_id)
    if command == "reset":
        question = "Move this student to a new computer?"
        if key_status(row) == "revoked":
            raise AdminError(6, REVOKED_HELP)
        if not (args.no_input or args.yes):
            describe(row, sys.stderr)
            print("This unlinks the student's current computer so they can activate a new one with the same key.",
                  file=sys.stderr)
        if not confirm(question, args):
            return {"cancelled": True}
    if command == "revoke":
        if not args.no_input and key_status(row) == "revoked":
            describe(row, sys.stderr)
            print("This key is already revoked.", file=sys.stderr)
            return {"cancelled": True}
        if not args.yes:
            if args.no_input:
                raise AdminError(2, f"Confirmation is required to permanently revoke key {key_id}. "
                                    "Rerun interactively or pass --yes.")
            describe(row, sys.stderr)
            print("WARNING: Revoking cannot be undone. The student's computer will lose access at its next renewal.",
                  file=sys.stderr)
            if read_answer("Type 'revoke' to confirm (or press Enter to cancel): ") != "revoke":
                return {"cancelled": True}
    client.call("keys/" + command, key_id=key_id)
    return {"key_id": key_id, "action": command, **{field: row[field] for field in COLUMNS}}


def render(command: str, result: Row, machine: bool) -> None:
    if command == "issue" and "output" in result:
        output = sys.stderr if machine else sys.stdout
        print(f"Issued keys for {result['total']} student(s): {result['new']} new, {result['existing']} existing.\n"
              f"Saved to: {result['output']}\n"
              "Keep this file private and do not share it with students.\n\n"
              "Next step: Email each student only their own key (copy-paste or mail merge\n"
              "using the name, email, and key columns from the saved CSV).", file=output)
        if "[" in DOWNLOAD_URL:
            print("Reminder: Replace the download link placeholder before emailing students.", file=output)
    if machine:
        print(json.dumps(result))
    elif result.get("cancelled"):
        print("Cancelled.")
    elif command in ("find", "list", "activity"):
        show_table(result["rows"], command)
    elif command == "issue" and "output" not in result:
        if result["status"] == "existing":
            print("Note: This student already has a key for this workshop. Showing their existing key below.")
        if "[" in DOWNLOAD_URL:
            print("Note: Replace the download link placeholder before sending.")
        body = EMAIL_BODY.format(name=result["name"], key=result["key"], download_url=DOWNLOAD_URL)
        print(f"To: {result['email']}\n--- Copy email below ---\nSubject: Your RC MetaStudio license key\n\n"
              f"{body}--- End of email ---")
    elif command == "show-key":
        describe(result)
        print(f"Key:      {result['key']}")
        if key_status(result) == "revoked":
            print("\nWARNING: This key is revoked and will not activate RC MetaStudio.")
    elif command == "whoami":
        print(f"Signed in as {result['name']}.")
    elif command == "setup":
        print(f"Signed in as {result['name']}. Token saved to {result['env_path']}.")
    elif command == "reset":
        print("Reset complete. The student can activate their new computer with the same key.")
    elif command == "revoke":
        print("Key revoked. The old computer loses access when it next renews.")


MENU = """1. Issue keys
2. Find a student
3. Show a student's key again
4. Move a student to a new computer
5. Revoke a key
6. List keys
7. Recent activity (last 20)
8. Set up / change my token
9. Quit"""


def ask(prompt: str, validate: Callable[[str], str], *, allow_cancel: bool = False) -> str:
    while True:
        try:
            value = input(prompt).strip()
            if allow_cancel and not value:
                raise Cancelled
            return validate(value)
        except KeyboardInterrupt:
            raise Cancelled from None
        except AdminError as error:
            print(error, file=sys.stderr)


def required(value: str) -> str:
    if not value:
        raise AdminError(2, "Enter a value to continue.")
    return value


def search_text(value: str) -> str:
    if len(required(value)) > 254:
        raise AdminError(2, "Shorten the search to 254 characters or fewer.")
    return value


def identifier_text(value: str) -> str:
    value = value.strip()
    if len(value) <= 254 and EMAIL.fullmatch(value):
        return value.lower()
    symbols = re.sub(r"[- \t\r\n\u00a0\u2010-\u2015\u2212]", "", value)
    alphabet = r"[A-HJ-NP-Z2-9]"
    if symbols.isascii() and re.fullmatch(rf"(?:{alphabet}{{12}}|RCMS{alphabet}{{28}})", symbols.upper()):
        return symbols.upper()
    raise AdminError(2, IDENTIFIER_HELP)


def file_error(error: OSError) -> str:
    filename = error.filename
    if isinstance(error, FileNotFoundError):
        return f"File not found: {filename}. Check the file name and path, then retry."
    if isinstance(error, PermissionError):
        return f"Permission denied for {filename}. Close it if it is open in Excel and retry."
    if isinstance(error, IsADirectoryError):
        return f"{filename} is a folder, not a CSV file. Choose a .csv file and retry."
    if isinstance(error, FileExistsError):
        return f"File already exists: {filename}. Retry and confirm replacing it, or choose another path."
    return "Could not read or write the file. Check the path and permissions, then retry."


def issue_method(value: str) -> str:
    if value not in ("1", "2"):
        raise AdminError(2, "Enter 1 for one student or 2 for a CSV file.")
    return value


def guided_args(command: str, options: argparse.Namespace) -> argparse.Namespace:
    args = argparse.Namespace(**vars(options))
    args.command = command
    if command in ("issue", "find", "show-key", "reset", "revoke"):
        print("(Press Enter on a blank line to cancel.)")
    if command == "issue":
        print("Issue keys for:\n  1. One student\n  2. Bulk CSV file")
        method = ask("Choose 1 or 2 (Enter to cancel): ", issue_method, allow_cancel=True)
        args.csv = args.out = args.name = args.email = args.workshop = None
        if method == "1":
            prompts = {"name": "Student name (e.g. Ada Student): ",
                       "email": "Student email (e.g. ada@example.com): ",
                       "workshop": "Workshop (e.g. March 2026): "}
            for field, prompt in prompts.items():
                setattr(args, field, ask(prompt, lambda value: check_field(field, value), allow_cancel=True))
        else:
            print("Tip: You can drag the CSV file into this window (or right-click -> Copy as path on Windows).")
            args.csv = ask("CSV file path: ", lambda value: required(clean_user_path(value)), allow_cancel=True)
    elif command == "find":
        args.text = ask("Search by name, email, workshop, or key ID: ", search_text, allow_cancel=True)
    elif command in ("show-key", "reset", "revoke"):
        args.identifier = ask("Student email, key ID, or full key: ", identifier_text, allow_cancel=True)
    elif command == "list":
        args.workshop = ask("Workshop (Enter for all): ",
                            lambda value: check_field("workshop", value) if value else "") or None
    elif command == "activity":
        args.limit = 20
    return args


def guided(options: argparse.Namespace) -> None:
    actions = {"1": "issue", "2": "find", "3": "show-key", "4": "reset", "5": "revoke", "6": "list", "7": "activity"}
    client: Client | None = None
    name = ""
    while True:
        if client is None:
            token, url = read_settings()
            try:
                candidate = Client(token, url)
                name = candidate.call("whoami")["name"]
                client = candidate
            except AdminError as error:
                if error.code != 3:
                    raise
                if TOKEN in os.environ:
                    raise AdminError(3, f"{error} Clear RCMS_ADMIN_TOKEN before using a saved token.") from None
                if token:
                    print(error, file=sys.stderr)
                else:
                    print("RC MetaStudio License Admin\n---------------------------\n"
                          "No saved admin token was found next to this script.")
                try:
                    if input("Set up your admin token now? [Y/n] ").strip().lower() in ("n", "no"):
                        return
                except (EOFError, KeyboardInterrupt):
                    print("\nGoodbye.")
                    return
        if client is None:
            choice = "8"
        else:
            rule = "=" * 60
            print(f"\n{rule}\nRC MetaStudio License Admin  |  Signed in as {name}\n{rule}\n{MENU}")
            try:
                choice = input("Choose 1-9: ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nGoodbye.")
                return
            print()
        if choice == "9":
            print("Goodbye.")
            return
        try:
            if choice == "8":
                result = setup(False, allow_cancel=True)
                if result.get("cancelled"):
                    print("\nCancelled.")
                else:
                    print(f"\nToken saved to {result['env_path']}. Signed in as {result['name']}.")
                    token, url = read_settings()
                    # Setup verified the saved token. An overriding token retains its verified session and name.
                    if client is None or TOKEN not in os.environ:
                        client = Client(token, url)
                        name = result["name"]
            elif choice in actions and client is not None:
                command = actions[choice]
                result = run(client, guided_args(command, options), guided=True)
                print()
                render(command, result, False)
            else:
                print("Enter a number from 1 to 9.")
                continue
        except (Cancelled, EOFError, KeyboardInterrupt):
            print("\nCancelled.")
        except AdminError as error:
            if client is None and error.code == 5:
                raise
            print(f"\n{error}", file=sys.stderr)
            if error.code == 3 and choice != "8":
                client = None
        except OSError as error:
            print(f"\n{file_error(error)}", file=sys.stderr)
        pause_if_tty()


EPILOG = """Run with no subcommand to open the interactive menu.

Environment / config:
  RCMS_ADMIN_TOKEN  64-hex admin token (overrides .env next to this script)
  RCMS_ADMIN_URL    Worker HTTPS origin (overrides default URL / .env)

JSON output (--json):
  Success writes one JSON object to stdout; diagnostics go to stderr.
  List commands (find, list, activity) return {"rows": [...]}.
  Errors write {"code": <int>, "error": "<msg>"} (+ "candidates" on exit 6).

Exit codes:
  0  Success (or interactive confirmation declined)
  2  Usage, validation, file, or missing confirmation (--no-input) error
  3  Missing, invalid, or removed admin token
  4  Key not found
  5  Network, rate limit, or service error
  6  Conflict (e.g. revoked key) or ambiguous identifier"""


def parse() -> argparse.Namespace:
    # Shared flags can appear before or after the subcommand.
    flags = Parser(add_help=False)
    flags.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Write JSON to stdout.")
    flags.add_argument("--yes", action="store_true", default=argparse.SUPPRESS, help="Approve confirmations.")
    flags.add_argument("--no-input", action="store_true", default=argparse.SUPPRESS, help="Fail when a prompt is needed.")
    parser = Parser(description=__doc__, parents=[flags], formatter_class=argparse.RawDescriptionHelpFormatter,
                    epilog=EPILOG)
    sub = parser.add_subparsers(dest="command")

    issue = sub.add_parser("issue", parents=[flags], help="Issue a key for one student or bulk-issue from a CSV.")
    issue.add_argument("--name", help="Student full name (1-100 chars). Use with --email and --workshop.")
    issue.add_argument("--email", help="Student email address. Use with --name and --workshop.")
    issue.add_argument("--workshop", help="Workshop label, e.g. 'March 2026' (1-80 chars).")
    issue.add_argument("--csv", help="Path to UTF-8 CSV with headers name,email,workshop (other columns are ignored).")
    issue.add_argument("--out", help="Output CSV path (default: <input-stem>-keys.csv next to --csv).")
    find = sub.add_parser("find", parents=[flags], help="Search keys by name, email, workshop, or key ID.")
    find.add_argument("text", help="Case-insensitive substring to match (1-254 chars).")
    identifier = "Student email, 12-character key ID, or full RCMS key."
    show = sub.add_parser("show-key", parents=[flags], help="Show a student's full license key again.")
    show.add_argument("identifier", help=identifier)
    reset = sub.add_parser("reset", parents=[flags],
                           help="Unlink a key's current computer so the student can activate a new one.")
    revoke = sub.add_parser("revoke", parents=[flags], help="Permanently disable a license key (cannot be undone).")
    for action in (reset, revoke):
        action.add_argument("identifier", help=identifier + " Requires --yes with --no-input.")
    listing = sub.add_parser("list", parents=[flags], help="List all keys, or keys for one workshop.")
    listing.add_argument("--workshop", help="Filter to an exact workshop label (e.g. 'March 2026').")
    activity = sub.add_parser("activity", parents=[flags], help="Show recent admin and owner audit events.")
    activity.add_argument("--limit", type=int, default=20, help="Number of recent events to show, 1 to 200 (default: 20).")
    sub.add_parser("whoami", parents=[flags], help="Verify your token and print your signed-in admin name.")
    sub.add_parser("setup", parents=[flags], help="Prompt for your admin token, verify it, and save .env next to this script.")
    return parser.parse_args(namespace=argparse.Namespace(json=False, yes=False, no_input=False))


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(errors="replace")
            except (OSError, ValueError):
                pass
    machine = "--json" in sys.argv[1:]
    pause_on_error = False
    try:
        args = parse()
        if args.command is None:
            if args.json or args.no_input:
                raise AdminError(2, "Choose a subcommand. Run with --help to see the options.")
            pause_on_error = sys.stdin.isatty() and sys.stderr.isatty()
            guided(args)
        else:
            result = setup(args.no_input) if args.command == "setup" else run(Client(*read_settings()), args)
            render(args.command, result, args.json)
        return 0
    except (EOFError, KeyboardInterrupt):
        error = AdminError(2, "Input cancelled. Run the command again when ready.")
    except AdminError as problem:
        error = problem
    except OSError as problem:
        error = AdminError(2, file_error(problem))
    except UnicodeError:
        error = AdminError(2, "Could not read or write the file. Check the path and permissions, then retry.")
    except (KeyError, TypeError, ValueError):
        error = AdminError(5, "The service returned an unexpected result. Check the URL and retry.")
    if machine:
        result = {"code": error.code, "error": str(error)}
        if error.candidates is not None:
            result["candidates"] = error.candidates
        print(json.dumps(result))
    print(error, file=sys.stderr)
    if error.candidates is not None and not machine:
        show_table(error.candidates, "list", output=sys.stderr)
    if pause_on_error:
        pause_if_tty("Press Enter to close...")
    return error.code


if __name__ == "__main__":
    raise SystemExit(main())
