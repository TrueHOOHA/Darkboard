from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any


class TranscriptLog:
    """JSONL transcript files: path lookup, header creation and appends."""

    def __init__(self, data_dir: Path) -> None:
        self._directory = data_dir / "transcripts"
        self._directory.mkdir(parents=True, exist_ok=True)

    def path(self, match_id: str) -> Path:
        return self._directory / f"{match_id}.jsonl"

    def existing_file(self, match_id: str) -> Path | None:
        path = self.path(match_id)
        return path if path.exists() else None

    def header(self, match_id: str) -> Mapping[str, Any] | None:
        """Return the recorded metadata line, or None when it cannot be read."""
        path = self.path(match_id)
        if not path.exists():
            return None
        try:
            with path.open(encoding="utf-8") as transcript:
                payload = json.loads(transcript.readline())
        except (OSError, ValueError):
            return None
        return payload if isinstance(payload, Mapping) else None

    def ensure_header(self, match_id: str, metadata: Callable[[], Mapping[str, Any]]) -> None:
        path = self.path(match_id)
        if path.exists():
            return
        path.write_text(json.dumps(metadata(), ensure_ascii=False) + "\n", encoding="utf-8")

    def append(self, match_id: str, payload: Mapping[str, Any]) -> None:
        self.append_many(match_id, [payload])

    def append_many(self, match_id: str, payloads: Sequence[Mapping[str, Any]]) -> None:
        if not payloads:
            return
        path = self.path(match_id)
        with path.open("a", encoding="utf-8") as transcript:
            for payload in payloads:
                transcript.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def terminal_kinds(self, match_id: str) -> set[str]:
        path = self.path(match_id)
        if not path.exists():
            return set()
        kinds: set[str] = set()
        with path.open(encoding="utf-8") as transcript:
            for line in transcript:
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(payload, Mapping) and isinstance(payload.get("kind"), str):
                    kinds.add(payload["kind"])
        return kinds

    def ensure_terminal(
        self,
        match_id: str,
        status_event: Mapping[str, Any],
        result_summary: Mapping[str, Any],
    ) -> bool:
        """Append missing terminal lines in status-then-result order.

        Existing result lines are treated as immutable historical records; the
        method never rewrites or appends after a result line.
        """
        kinds = self.terminal_kinds(match_id)
        if "result" in kinds:
            return False
        payloads: list[Mapping[str, Any]] = []
        if "status" not in kinds:
            payloads.append(status_event)
        payloads.append(result_summary)
        self.append_many(match_id, payloads)
        return True
