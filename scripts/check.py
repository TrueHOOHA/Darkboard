from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(name: str, command: list[str]) -> int:
    print(f"==> {name}", flush=True)
    return subprocess.run(command, cwd=ROOT, check=False).returncode


def _line_endings_failure() -> str | None:
    result = subprocess.run(
        ["git", "ls-files", "--eol"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    offenders = [
        line.split("\t", 1)[-1]
        for line in result.stdout.splitlines()
        if "w/crlf" in line or "w/mixed" in line
    ]
    if not offenders:
        return None
    return "CRLF line endings found in: " + ", ".join(offenders)


def main() -> int:
    line_endings = _line_endings_failure()
    if line_endings is not None:
        print(f"check failed: {line_endings}", file=sys.stderr)
        return 1
    steps = [
        ("ruff check", [sys.executable, "-m", "ruff", "check", "."]),
        ("ruff format --check", [sys.executable, "-m", "ruff", "format", "--check", "."]),
        ("mypy", [sys.executable, "-m", "mypy"]),
        ("pytest", [sys.executable, "-m", "pytest", "-q"]),
    ]
    for name, command in steps:
        code = _run(name, command)
        if code != 0:
            print(f"check failed: {name}", file=sys.stderr)
            return code
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
