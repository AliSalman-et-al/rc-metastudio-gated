"""Issue and manage RC MetaStudio license keys. Requires Python 3.10 or later."""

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

# Set the deployed Worker origin and the student download link before distribution.
PRODUCTION_URL = "https://rcms-activation.REPLACE-ME.workers.dev"
DOWNLOAD_URL = "[insert the RC MetaStudio download link]"
EMAIL_BODY = """Hi {name},

Your RC MetaStudio license key is:
{key}

Download RC MetaStudio from {download_url}.
Each key activates one computer.

If you need help, email contactresearchconsultancy@gmail.com.
"""
AUTH_HELP = "Your token is missing, invalid, or removed. Please ask the owner for a new token, then run setup."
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


class Parser(argparse.ArgumentParser):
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


def read_settings() -> tuple[str, str]:
    settings: dict[str, str] = {}
    try:
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.partition("=")
            if separator and key.strip() in (TOKEN, URL):
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                settings[key.strip()] = value
    except FileNotFoundError:
        pass
    return os.environ.get(TOKEN, settings.get(TOKEN, "")), os.environ.get(URL, settings.get(URL, PRODUCTION_URL))


class Client:
    def __init__(self, token: str, url: str):
        if not re.fullmatch(r"[a-fA-F0-9]{64}", token):
            raise AdminError(3, AUTH_HELP)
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
        if url == PRODUCTION_URL and "REPLACE-ME" in url:
            raise AdminError(2, "Ask the owner for the Worker URL and put it in RCMS_ADMIN_URL in .env, then run setup.")
        self.url = url.rstrip("/")
        self.token = token
        self.opener = build_opener(NoRedirect())

    def call(self, route: str, **data: Any) -> Row:
        request = Request(self.url + "/v1/admin/" + route, headers={
            "Authorization": "Bearer " + self.token,
            "Content-Type": "application/json",
        }, data=None if route == "whoami" else json.dumps(data, ensure_ascii=False).encode("utf-8"))
        try:
            with self.opener.open(request, timeout=20) as reply:
                result = json.load(reply)
                if not isinstance(result, dict):
                    raise ValueError("Invalid response")
                return result
        except HTTPError as error:
            with error:
                errors = {
                    400: (2, "The service rejected the input. Check the fields and try again."),
                    401: (3, AUTH_HELP),
                    404: (4, "No matching key or command was found. Use find or check the server URL."),
                    409: (6, "The request conflicts with the current records. Use list to check them and retry."),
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


def setup(no_input: bool) -> Row:
    if no_input:
        raise AdminError(2, "Setup requires a token prompt. Run setup without --no-input or set RCMS_ADMIN_TOKEN.")
    _, url = read_settings()
    if sys.stdin.isatty():
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                token = getpass.getpass("Paste your token: ").strip()
            except getpass.GetPassWarning:
                raise AdminError(2, "This terminal cannot hide typing. Open PowerShell or Terminal and run setup again.") from None
    else:
        token = read_answer("Paste your token: ")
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
    return result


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
            if set(header) != set(COLUMNS) or len(header) != len(COLUMNS):
                raise AdminError(2, "Line 1 needs the three headers name,email,workshop. Fix the header and retry.")
            students: list[dict[str, str]] = []
            problems: list[str] = []
            line = reader.line_num + 1
            try:
                for values in reader:
                    if len(values) != len(header):
                        problems.append(f"Line {line}: expected three columns.")
                    else:
                        row: dict[str, str] = {}
                        for field, value in zip(header, values):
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
    used = 0
    for index, size in enumerate(sizes):
        if used + size >= width:
            return value[:index] + "…" + " " * (width - used - 1)
        used += size
    return value


def show_table(rows: list[Row], activity: bool = False, *, output: Any = None) -> None:
    if not rows:
        print("No matches.", file=output)
        return
    columns = (("at", 24), ("actor", 18), ("action", 17), ("target", 16)) if activity else (
        ("key_id", 12), ("name", 15), ("email", 24), ("workshop", 12), ("status", 7),
    )
    print(" ".join(name.ljust(width) for name, width in columns).rstrip(), file=output)
    for row in rows:
        values = {**row, "status": "revoked" if row.get("revoked_at") else "active" if row.get("activated_at") else "unused"}
        print(" ".join(display_cell(str(values.get(name) or ""), width) for name, width in columns).rstrip(),
              file=output)


def describe(row: Row, output: Any = None) -> None:
    print(f"Student: {row['name']}\nEmail: {row['email']}\nWorkshop: {row['workshop']}\nKey ID: {row['key_id']}",
          file=output)


def resolve(client: Client, identifier: str, options: argparse.Namespace) -> Row:
    if not identifier.strip():
        raise AdminError(2, "Enter the student's email, key ID, or full key. Use find to look it up.")
    rows: list[Row] = client.call("keys/resolve", identifier=identifier)["rows"]
    if len(rows) == 1:
        return rows[0]
    if options.no_input:
        raise AdminError(6, "Several keys match. Run the command again with a key ID.", rows)
    for index, row in enumerate(rows, 1):
        print(f"\n{index}. {'Revoked' if row['revoked_at'] else 'Available'}", file=sys.stderr)
        describe(row, sys.stderr)
    while True:
        choice = read_answer("Choose a key number or press Enter to cancel: ")
        if not choice:
            return {}
        if choice.isascii() and choice.isdigit() and len(choice) <= len(str(len(rows))) and 1 <= int(choice) <= len(rows):
            return rows[int(choice) - 1]
        print("Enter one of the numbers shown.", file=sys.stderr)


def confirm(text: str, options: argparse.Namespace) -> bool:
    if options.yes:
        return True
    if options.no_input:
        raise AdminError(2, "Confirmation is required. Rerun interactively or supply --yes.")
    return read_answer(text + " [y/N] ").lower() in ("y", "yes")


def issue_csv(client: Client, source: Path, output: Path, options: argparse.Namespace) -> Row:
    students = read_students(source)
    if source.resolve() == output.resolve() or (output.exists() and source.samefile(output)):
        raise AdminError(2, "Choose a different path for --out so the input CSV stays intact.")
    replace = output.exists()
    if replace and not confirm(f"Replace {output}?", options):
        return {"cancelled": True}
    rows: list[Row] = []
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=output.parent, delete=False) as file:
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
                    rows.append(record)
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
    return {"output": str(output.resolve()), "rows": rows}


def _private_opener(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)


def run(client: Client, args: argparse.Namespace) -> Any:
    command = args.command
    if command == "whoami":
        return client.call("whoami")
    if command == "issue":
        if args.csv:
            if any(value is not None for value in (args.name, args.email, args.workshop)):
                raise AdminError(2, "Use --csv by itself or give --name, --email and --workshop for one student.")
            source = Path(args.csv).expanduser()
            output = Path(args.out).expanduser() if args.out else source.with_name(source.stem + "-keys.csv")
            return issue_csv(client, source, output, args)
        if args.out is not None or any(value is None for value in (args.name, args.email, args.workshop)):
            raise AdminError(2, "Use --name, --email and --workshop, or use --csv with optional --out.")
        student = {field: check_field(field, getattr(args, field)) for field in COLUMNS}
        return client.call("keys/issue", students=[student])["rows"][0]
    if command == "find":
        return client.collect("keys/find", text=args.text)
    if command == "list":
        return client.collect("keys/list", **({"workshop": args.workshop} if args.workshop else {}))
    if command == "activity":
        if not 1 <= args.limit <= 200:
            raise AdminError(2, "Set --limit to a number from 1 to 200 and try again.")
        return client.call("activity", limit=args.limit)["rows"]

    row = resolve(client, args.identifier, args)
    if not row:
        return {"cancelled": True}
    if command != "show-key" and not args.yes:
        describe(row, sys.stderr)
        question = "Move this student to a new computer?" if command == "reset" else "Permanently revoke this key?"
        if not confirm(question, args):
            return {"cancelled": True}
    route = "show" if command == "show-key" else command
    return client.call("keys/" + route, key_id=row["key_id"])


def render(command: str, result: Any, machine: bool) -> None:
    if isinstance(result, dict) and "output" in result:
        print(f"Keys saved to {result['output']}. This file contains license keys. Keep it private.",
              file=sys.stderr if machine else sys.stdout)
    if machine:
        print(json.dumps(result))
    elif isinstance(result, list):
        show_table(result, command == "activity")
    elif result.get("cancelled"):
        print("Cancelled.")
    elif command == "issue" and "output" not in result:
        if result["status"] == "existing":
            print("This student already has a key for this workshop.")
        print("Subject: Your RC MetaStudio license key\n")
        print(EMAIL_BODY.format(name=result["name"], key=result["key"], download_url=DOWNLOAD_URL))
    elif command == "show-key":
        describe(result)
        print(result["key"])
    elif command in ("whoami", "setup"):
        print(f"Signed in as {result['name']}.")
    elif command == "reset":
        print("Reset complete. The student can activate their new computer with the same key.")
    elif command == "revoke":
        print("Key revoked. The old computer loses access when it next renews.")


MENU = """
1. Issue keys
2. Find a student
3. Show a student's key again
4. Move a student to a new computer
5. Revoke a key
6. List keys
7. Recent activity
8. Set up / change my token
9. Quit
"""


def ask(prompt: str, validate: Callable[[str], str]) -> str:
    while True:
        try:
            return validate(input(prompt).strip())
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
    if EMAIL.fullmatch(value):
        return check_field("email", value)
    symbols = re.sub(r"[- \t\r\n\u00a0\u2010-\u2015\u2212]", "", value).upper()
    alphabet = r"[A-HJ-NP-Z2-9]"
    if re.fullmatch(rf"(?:{alphabet}{{12}}|RCMS{alphabet}{{28}})", symbols):
        return symbols
    raise AdminError(2, "Enter an email like ada@example.com, a 12-character key ID, or a full RCMS key.")


def guided(options: argparse.Namespace) -> None:
    client: Client | None = None
    while True:
        if client is None:
            token, url = read_settings()
            try:
                candidate = Client(token, url)
                name = candidate.call("whoami")["name"]
                client = candidate
            except AdminError as error:
                if TOKEN in os.environ and error.code == 3:
                    raise AdminError(3, AUTH_HELP + " Clear RCMS_ADMIN_TOKEN before using a saved token.") from None
                if error.code != 3:
                    raise
                if token:
                    print(error, file=sys.stderr)
                if input("Set up your admin token now? [Y/n] ").strip().lower() in ("n", "no"):
                    return
                try:
                    setup(False)
                except AdminError as setup_error:
                    print(setup_error, file=sys.stderr)
                continue
        print(f"Signed in as {name}{MENU}")
        choice = input("Choose 1–9: ").strip()
        if choice == "9":
            print("Goodbye.")
            return
        try:
            if choice == "8":
                setup(False)
                client = None
                continue
            actions = {"1": "issue", "2": "find", "3": "show-key", "4": "reset", "5": "revoke", "6": "list", "7": "activity"}
            if choice not in actions:
                print("Enter a number from 1 to 9.")
                continue
            command = actions[choice]
            args = argparse.Namespace(**vars(options))
            args.command = command
            if choice == "1":
                method = input("Issue for 1. One student or 2. CSV file: ").strip()
                if method == "1":
                    args.csv = args.out = None
                    prompts = {"name": "Student name (e.g. Ada Student): ",
                               "email": "Student email (e.g. ada@example.com): ",
                               "workshop": "Workshop (e.g. March 2026): "}
                    for field, prompt in prompts.items():
                        setattr(args, field, ask(prompt, lambda value: check_field(field, value)))
                elif method == "2":
                    args.csv = ask("CSV path (e.g. students.csv): ", required).strip("\"'")
                    args.out = args.name = args.email = args.workshop = None
                else:
                    print("Enter 1 for one student or 2 for a CSV file.")
                    continue
            elif choice == "2":
                args.text = ask("Search by name, email, workshop, or key ID: ", search_text)
            elif choice in ("3", "4", "5"):
                args.identifier = ask("Student email, key ID, or full key: ", identifier_text)
            elif choice == "6":
                args.workshop = ask("Workshop (Enter for all): ", lambda value: check_field("workshop", value) if value else "")
            elif choice == "7":
                args.limit = 20
            render(command, run(client, args), False)
        except AdminError as error:
            print(error, file=sys.stderr)
            if error.code == 3:
                client = None
        except OSError:
            print("Could not read or write the file. Check the path and permissions, then retry.", file=sys.stderr)


def parse() -> argparse.Namespace:
    # Shared flags can appear before or after the subcommand.
    flags = Parser(add_help=False)
    flags.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Write JSON to stdout.")
    flags.add_argument("--yes", action="store_true", default=argparse.SUPPRESS, help="Approve confirmations.")
    flags.add_argument("--no-input", action="store_true", default=argparse.SUPPRESS, help="Fail when a prompt is needed.")
    parser = Parser(description=__doc__, parents=[flags])
    sub = parser.add_subparsers(dest="command")
    issue = sub.add_parser("issue", parents=[flags], help="Issue one key or issue from a CSV.")
    for flag in ("name", "email", "workshop", "csv", "out"):
        issue.add_argument("--" + flag)
    sub.add_parser("find", parents=[flags]).add_argument("text")
    for action in ("show-key", "reset", "revoke"):
        sub.add_parser(action, parents=[flags]).add_argument("identifier")
    sub.add_parser("list", parents=[flags]).add_argument("--workshop")
    sub.add_parser("activity", parents=[flags]).add_argument("--limit", type=int, default=20)
    sub.add_parser("whoami", parents=[flags])
    sub.add_parser("setup", parents=[flags])
    return parser.parse_args(namespace=argparse.Namespace(json=False, yes=False, no_input=False))


def main() -> int:
    machine = "--json" in sys.argv[1:]
    try:
        args = parse()
        if args.command is None:
            if args.json or args.no_input:
                raise AdminError(2, "Choose a subcommand. Run with --help to see the options.")
            guided(args)
        else:
            result = setup(args.no_input) if args.command == "setup" else run(Client(*read_settings()), args)
            render(args.command, result, args.json)
        return 0
    except (EOFError, KeyboardInterrupt):
        error = AdminError(2, "Input cancelled. Run the command again when ready.")
    except AdminError as problem:
        error = problem
    except (OSError, UnicodeError):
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
        show_table(error.candidates, output=sys.stderr)
    return error.code


if __name__ == "__main__":
    raise SystemExit(main())
