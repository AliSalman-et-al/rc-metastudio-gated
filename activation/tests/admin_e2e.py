"""Drive two downloaded copies of the CLI against disposable Wrangler state."""

import csv
import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "activation/admin/rcms-admin.py"
OWNER = ROOT / "activation/scripts/owner_admins.py"


def cli(script: Path, env: dict[str, str], *args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [env.get("RCMS_ADMIN_TEST_PYTHON", sys.executable), str(script), *args], input=stdin, env=env, cwd=ROOT,
        encoding="utf-8", capture_output=True, timeout=40,
    )


def machine(script: Path, env: dict[str, str], *args: str, code: int = 0) -> Any:
    result = cli(script, env, "--json", "--no-input", "--yes", *args)
    assert result.returncode == code, (args, result.returncode, result.stdout, result.stderr)
    parsed = json.loads(result.stdout)
    if code:
        assert parsed["code"] == code and result.stderr.strip(), parsed
        assert "Traceback" not in result.stderr
    return parsed


def owner(env: dict[str, str], *args: str) -> str:
    result = cli(OWNER, env, "--local", *args)
    assert result.returncode == 0, result.stderr
    return result.stdout


def students(base_url: str, env: dict[str, str], scratch: Path, evidence: Path) -> tuple[Path, list[str]]:
    env = {k: v for k, v in env.items() if k not in ("RCMS_ADMIN_TOKEN", "RCMS_ADMIN_URL")}
    names = ("First Admin", "Second Admin")
    scripts: list[Path] = []
    tokens: list[str] = []
    for number, name in enumerate(names):
        output = owner(env, "add", name)
        token = next(line.split("=", 1)[1] for line in output.splitlines() if line.startswith("RCMS_ADMIN_TOKEN="))
        assert len(token) == 64 and output.count(token) == 1
        directory = scratch / f"laptop-{number}"
        directory.mkdir()
        script = directory / CLI.name
        shutil.copyfile(CLI, script)
        if number == 0:
            setup = cli(script, {**env, "RCMS_ADMIN_URL": base_url}, "setup", stdin=f"RCMS_ADMIN_TOKEN={token}\n")
        else:
            setup = cli(script, {**env, "RCMS_ADMIN_URL": base_url}, stdin=f"\nRCMS_ADMIN_TOKEN={token}\n9\n")
            assert "Set up your admin token now?" in setup.stdout
        assert setup.returncode == 0 and token not in setup.stdout + setup.stderr, setup.stderr
        assert machine(script, env, "whoami")["name"] == name
        scripts.append(script)
        tokens.append(token)
    first_cli, second_cli = scripts
    assert all(name in owner(env, "list") for name in names)
    assert machine(first_cli, {**env, "RCMS_ADMIN_TOKEN": tokens[1]}, "whoami")["name"] == names[1]
    config = first_cli.with_name(".env")
    config.write_text("# Local config\n" + config.read_text(encoding="utf-8").replace(
        f"RCMS_ADMIN_URL={base_url}", f'RCMS_ADMIN_URL="{base_url}"'), encoding="utf-8-sig")
    assert machine(first_cli, env, "whoami")["name"] == names[0]
    machine(first_cli, {**env, "RCMS_ADMIN_TOKEN": "0" * 64}, "whoami", code=3)
    machine(first_cli, {**env, "RCMS_ADMIN_URL": "http://example.test"}, "whoami", code=2)
    assert machine(first_cli, env, "list") == {"rows": []}
    machine(first_cli, env, "list", "--workshop", "", code=2)
    first = machine(first_cli, env, "issue", "--name", "Ada Student", "--email", "ada@example.test",
                    "--workshop", "March 2026")
    assert first["status"] == "new" and first["issued_by"] == names[0]
    assert machine(first_cli, env, "find", "ada student")["rows"][0]["key_id"] == first["key_id"]
    for ident in ("ada@example.test", first["key_id"], first["key_id"][:4] + "-" + first["key_id"][4:], first["key"]):
        assert machine(first_cli, env, "show-key", ident)["key"] == first["key"]
    machine(first_cli, env, "show-key", "unknown@example.test", code=4)

    source = scratch / "students.csv"
    source.write_text("NaMe,EMAIL,Phone,Workshop\nGrace Student,grace@example.test,0300 1234567,March 2026\n\n,,,\n"
                      "Lin Student,lin@example.test,,March 2026\n", encoding="utf-8-sig")
    output = source.with_name("students-keys.csv")
    bulk = cli(first_cli, env, "--json", "--no-input", "issue", "--csv", str(source))
    assert bulk.returncode == 0, bulk.stderr
    assert "Issued keys for 2 student(s): 2 new, 0 existing." in bulk.stderr
    batch = json.loads(bulk.stdout)
    assert (batch["total"], batch["new"], batch["existing"]) == (2, 2, 0)
    assert all(set(row) == {"key_id", "name", "email", "workshop", "key", "status", "issued_at", "issued_by"}
               for row in batch["rows"])
    assert [row["status"] for row in batch["rows"]] == ["new", "new"]
    shutil.copyfile(source, evidence / "students-input.csv")
    shutil.copyfile(output, evidence / "students-keys.csv")
    machine(first_cli, env, "issue", "--csv", str(source), "--out", str(source), code=2)
    retry_path = scratch / "retry.csv"
    again = machine(first_cli, env, "issue", "--csv", str(source), "--out", str(retry_path))
    assert (again["total"], again["new"], again["existing"]) == (2, 0, 2)
    assert [(row["key"], row["status"]) for row in again["rows"]] == [
        (row["key"], "existing") for row in batch["rows"]
    ]
    shutil.copyfile(retry_path, evidence / "students-keys-rerun.csv")
    assert retry_path.read_bytes().startswith(b"\xef\xbb\xbfname,email,workshop,key,status\r\n")
    with retry_path.open(encoding="utf-8-sig", newline="") as file:
        assert [row["status"] for row in csv.DictReader(file)] == ["existing", "existing"]
    declined = cli(first_cli, env, "--json", "--no-input", "issue", "--csv", str(source))
    assert declined.returncode == 2 and json.loads(declined.stdout)["code"] == 2
    bad = scratch / "bad.csv"
    bad.write_text("name,email,workshop\nValid,valid@example.test,March 2026\n"
                   "Invalid,not-an-email,March 2026\n,empty@example.test,March 2026\n", encoding="utf-8")
    shutil.copyfile(bad, evidence / "students-invalid.csv")
    invalid = machine(first_cli, env, "issue", "--csv", str(bad), code=2)
    assert "Line 3" in invalid["error"] and "Line 4" in invalid["error"]
    assert machine(first_cli, env, "find", "valid@example.test") == {"rows": []}
    assert not bad.with_name("bad-keys.csv").exists()

    args = ("issue", "--name", "Shared Student", "--email", "shared@example.test", "--workshop", "April 2026")
    with ThreadPoolExecutor(max_workers=2) as pool:
        issued = list(pool.map(lambda script: machine(script, env, *args), scripts))
    assert {row["status"] for row in issued} == {"new", "existing"}
    assert issued[0]["key"] == issued[1]["key"]
    assert len(machine(first_cli, env, "list", "--workshop", "April 2026")["rows"]) == 1
    machine(first_cli, env, "issue", "--name", "Ada Student", "--email", "ada@example.test", "--workshop", "May 2026")
    assert len(machine(first_cli, env, "show-key", "ada@example.test", code=6)["candidates"]) == 2
    for path in ("admins/list", "admins/add", "admins/remove", "whoami"):
        headers = {"Authorization": "Bearer " + tokens[0]} if path != "whoami" else {}
        try:
            urlopen(Request(base_url + "/v1/admin/" + path, headers=headers), timeout=10)
        except HTTPError as error:
            assert error.code == (401 if path == "whoami" else 404)
            assert error.headers["Cache-Control"] == "no-store"
        else:
            raise AssertionError(f"Unexpected success from {path}")
    owner(env, "remove", names[1])
    removed = machine(second_cli, env, "whoami", code=3)
    assert "ask the owner for a new token, then run setup" in removed["error"]
    assert names[1] not in owner(env, "list")
    events = machine(first_cli, env, "activity", "--limit", "100")["rows"]
    issued_actions = {(row["actor"], row["action"]) for row in events if row["target"] == issued[0]["key_id"]}
    assert issued_actions in (
        {(names[0], "issue"), (names[1], "issue_existing")},
        {(names[1], "issue"), (names[0], "issue_existing")},
    )
    assert {"admin_add", "admin_remove", "admin_list"} <= {row["action"] for row in events if row["actor"] == "owner"}
    (evidence / "activity.json").write_text(json.dumps(events, indent=2) + "\n", encoding="utf-8")

    large = scratch / "large.csv"
    large.write_text("name,email,workshop\n" + "".join(
        f"Test Student {index},chunk-{index}@example.test,Chunk workshop\n" for index in range(201)
    ), encoding="utf-8")
    large_batch = machine(first_cli, env, "issue", "--csv", str(large))
    assert len(large_batch["rows"]) == 201 and {row["status"] for row in large_batch["rows"]} == {"new"}
    assert len({row["key"] for row in large_batch["rows"]}) == 201
    assert len(machine(first_cli, env, "list", "--workshop", "Chunk workshop")["rows"]) == 201
    print("A 201-row CSV issued in two requests, and listing returned all 201 keys across three pages.")

    declined = cli(first_cli, env, "--json", "revoke", first["key_id"], stdin="y\n")
    assert declined.returncode == 0 and json.loads(declined.stdout) == {"cancelled": True}
    assert "Type 'revoke' to confirm" in declined.stderr
    assert not machine(first_cli, env, "show-key", first["key_id"])["revoked_at"]

    guided_evidence(base_url, env, scratch, evidence)
    print("Admin E2E passed: full token-line setup, owner lifecycle, JSON shapes/exits, CSV validation and replay, "
          "concurrent issuance, audit, ambiguous lookup, typed revoke confirmation and guided menu.")
    return first_cli, [first["key"], *(row["key"] for row in batch["rows"])]



def guided_evidence(base_url: str, env: dict[str, str], scratch: Path, evidence: Path) -> None:
    directory = scratch / "guided-laptop"
    directory.mkdir()
    script = directory / CLI.name
    shutil.copyfile(CLI, script)
    token_line = next(line for line in owner(env, "add", "Guided Admin").splitlines()
                      if line.startswith("RCMS_ADMIN_TOKEN="))
    source = directory / "guided-students.csv"
    source.write_text("name,email,workshop\nTess Student,tess@example.test,July 2026\n"
                      "Sam Student,sam@example.test,June 2026\n", encoding="utf-8")
    shutil.copyfile(source, evidence / source.name)
    menu = "Choose 1-9: "
    identifier = "Student email, key ID, or full key: "
    email = "guided@example.test"
    steps = (
        ("Set up your admin token now? [Y/n] ", ""),
        ("Token: ", token_line),
        (menu, "1"), ("Choose 1 or 2 (Enter to cancel): ", "1"),
        ("Student name (e.g. Ada Student): ", "Guided Student"),
        ("Student email (e.g. ada@example.com): ", "wrong-email"),
        ("Student email (e.g. ada@example.com): ", email),
        ("Workshop (e.g. March 2026): ", "June 2026"),
        (menu, "1"), ("Choose 1 or 2 (Enter to cancel): ", "2"),
        ("CSV file path: ", f'& "{source}"'), ("Proceed with issuing keys? [Y/n] ", ""),
        (menu, "2"), ("Search by name, email, workshop, or key ID: ", email),
        (menu, "3"), (identifier, email),
        (menu, "4"), (identifier, email), ("Move this student to a new computer? [y/N] ", "y"),
        (menu, "5"), (identifier, email), ("Type 'revoke' to confirm (or press Enter to cancel): ", "revoke"),
        (menu, "6"), ("Workshop (Enter for all): ", "June 2026"),
        (menu, "7"), (menu, "9"),
    )
    command = [env.get("RCMS_ADMIN_TEST_PYTHON", sys.executable), "-u", str(script)]
    result = subprocess.run(
        command, input="".join(answer + "\n" for _, answer in steps), env={**env, "RCMS_ADMIN_URL": base_url},
        cwd=ROOT, encoding="utf-8", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=40,
    )
    assert result.returncode == 0 and token_line.split("=", 1)[1] not in result.stdout, result.stdout
    for expected in (
        "No saved admin token was found next to this script.", "Signed in as Guided Admin.",
        "--- Copy email below ---", "Enter an email like", "Ready to issue keys for 2 student(s)",
        "Workshops: July 2026, June 2026", "Issued keys for 2 student(s): 2 new, 0 existing.",
        "Key:      RCMS-", "Reset complete.", "Key revoked.", "revoked", "Showing 20 events.", "Goodbye.",
    ):
        assert expected in result.stdout, (expected, result.stdout)
    assert (directory / "guided-students-keys.csv").is_file()
    shown_input = ["RCMS_ADMIN_TOKEN=[hidden]" if answer == token_line else answer for _, answer in steps]
    (evidence / "guided-stdin.txt").write_text("\n".join(shown_input) + "\n", encoding="utf-8")
    transcript = ["[Scripted inputs are echoed at their prompts. The token stays hidden.]\n"]
    remaining = result.stdout
    for (prompt, _), shown in zip(steps, shown_input, strict=True):
        through_prompt, found, remaining = remaining.partition(prompt)
        assert found, (prompt, remaining)
        transcript.append(through_prompt + found + shown + "\n")
    transcript.append(remaining)
    (evidence / "guided-transcript.txt").write_text("".join(transcript), encoding="utf-8")

def check_throttle(script: Path, env: dict[str, str], base: str) -> None:
    url = base + "/v1/admin/whoami"
    # A request with no matching token still counts against the source IP budget.
    for _ in range(250):
        try:
            with urlopen(url, timeout=10):
                raise AssertionError("An unauthenticated request succeeded.")
        except HTTPError as error:
            with error:
                assert error.headers["Cache-Control"] == "no-store"
                if error.code == 429:
                    break
                assert error.code == 401
    else:
        raise AssertionError("The admin rate limit did not return HTTP 429.")
    limited = machine(script, env, "whoami", code=5)
    assert "Wait a minute and try again" in limited["error"]
    print("The local admin IP rate limit returned HTTP 429 with no-store. The CLI returned JSON exit 5 and retry guidance.")
