"""Run the upstream strict typing command with the downstream package included."""

import json
import subprocess
from datetime import datetime, UTC
from pathlib import Path

from scripts.verification_evidence import typing_command


def main() -> int:
    build_root = Path("build/qt6-verification").resolve()
    command = [*typing_command(build_root), "activation"]
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    evidence = Path("artifacts/verification/typing") / stamp
    evidence.mkdir(parents=True)
    result = subprocess.run(command, capture_output=True, check=False)
    (evidence / "stdout.log").write_bytes(result.stdout)
    (evidence / "stderr.log").write_bytes(result.stderr)
    (evidence / "command.json").write_text(json.dumps({
        "command": command,
        "platform": "win32",
        "exit_code": result.returncode,
    }, indent=2), encoding="utf-8")
    print(result.stdout.decode(errors="replace"), end="")
    print(result.stderr.decode(errors="replace"), end="")
    print(evidence)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
