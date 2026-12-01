"""Launch the actual packaged executable with no automation arguments."""

import argparse
import os
import subprocess
import time
from pathlib import Path


def check_dialog(command: list[str], screenshot: Path, cwd: Path) -> None:
    screenshot = screenshot.resolve()
    if screenshot.exists():
        raise RuntimeError("Use a fresh screenshot path.")
    screenshot.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "RCMS_ACTIVATION_SCREENSHOT": str(screenshot)}
    with screenshot.with_suffix(".log").open("wb") as log:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        try:
            for _ in range(120):
                if process.poll() is not None:
                    raise RuntimeError(f"Application exited before activation dialog: {process.returncode}")
                if screenshot.exists():
                    data = screenshot.read_bytes()
                    if data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(bytes.fromhex("49454e44ae426082")):
                        print(f"Fresh launch displayed the activation dialog: {screenshot.name}")
                        return
                time.sleep(0.25)
            raise RuntimeError("Activation dialog was not observed within 30 seconds.")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("screenshot", type=Path)
    args = parser.parse_args()
    executable = args.executable.resolve()
    check_dialog([str(executable)], args.screenshot, executable.parent)


if __name__ == "__main__":
    main()
