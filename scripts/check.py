from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_SENSITIVE_PATTERNS = (
    (
        "private network address",
        re.compile(
            r"\b(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}"
            r"|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})\b"
        ),
    ),
    ("API key-like token", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
)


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


def _looks_like_api_key(token: str) -> bool:
    rest = token[3:]
    return any(character.isupper() for character in rest) and any(
        character.isdigit() for character in rest
    )


def _sensitive_data_failure() -> str | None:
    result = subprocess.run(
        ["git", "ls-files"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    findings: list[str] = []
    for relative in result.stdout.splitlines():
        try:
            text = (ROOT / relative).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for line_number, line in enumerate(text.splitlines(), start=1):
            for label, pattern in _SENSITIVE_PATTERNS:
                for match in pattern.finditer(line):
                    if label == "API key-like token" and not _looks_like_api_key(match.group(0)):
                        continue
                    findings.append(f"{relative}:{line_number}: {label}")
    if not findings:
        return None
    return "sensitive data found: " + "; ".join(sorted(set(findings)))


def main() -> int:
    line_endings = _line_endings_failure()
    if line_endings is not None:
        print(f"check failed: {line_endings}", file=sys.stderr)
        return 1
    sensitive = _sensitive_data_failure()
    if sensitive is not None:
        print(f"check failed: {sensitive}", file=sys.stderr)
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
