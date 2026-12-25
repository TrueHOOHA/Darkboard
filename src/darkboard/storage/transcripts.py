from __future__ import annotations

import json
from collections.abc import Callable, Mapping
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

    def ensure_header(self, match_id: str, metadata: Callable[[], Mapping[str, Any]]) -> None:
        path = self.path(match_id)
        if path.exists():
            return
        path.write_text(json.dumps(metadata(), ensure_ascii=False) + "\n", encoding="utf-8")

    def append(self, match_id: str, payload: Mapping[str, Any]) -> None:
        path = self.path(match_id)
        with path.open("a", encoding="utf-8") as transcript:
            transcript.write(json.dumps(payload, ensure_ascii=False) + "\n")
