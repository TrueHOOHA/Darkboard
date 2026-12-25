import json
import sqlite3
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from darkboard.match import MatchEvent, MatchResult, MatchStatus


@dataclass(frozen=True)
class PlayerRecord:
    id: str
    name: str
    provider: str
    model: str
    base_url: str
    temperature: float | None
    max_tokens: int
    script: str
    created_at: str


@dataclass(frozen=True)
class MatchRecord:
    id: str
    pair_id: str
    white_id: str
    black_id: str
    white_name: str
    black_name: str
    status: str
    outcome: str | None
    reason: str | None
    plies: int
    created_at: str
    finished_at: str | None
    fingerprint: str | None
    duplicate_of: str | None


class Store:
    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "transcripts").mkdir(parents=True, exist_ok=True)
        self.data_dir = data_dir
        self._connection = sqlite3.connect(data_dir / "darkboard.db", check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._connection:
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS players (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    base_url TEXT NOT NULL,
                    temperature REAL,
                    max_tokens INTEGER NOT NULL,
                    script TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS matches (
                    id TEXT PRIMARY KEY,
                    pair_id TEXT NOT NULL,
                    white_id TEXT NOT NULL,
                    black_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    outcome TEXT,
                    reason TEXT,
                    plies INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    finished_at TEXT,
                    fingerprint TEXT,
                    duplicate_of TEXT,
                    FOREIGN KEY (white_id) REFERENCES players(id),
                    FOREIGN KEY (black_id) REFERENCES players(id)
                )
                """
            )
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    match_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    content TEXT NOT NULL,
                    role TEXT,
                    move_uci TEXT,
                    san TEXT,
                    fen TEXT,
                    PRIMARY KEY (match_id, sequence),
                    FOREIGN KEY (match_id) REFERENCES matches(id)
                )
                """
            )

    def close(self) -> None:
        self._connection.close()

    def create_player(
        self,
        *,
        name: str,
        provider: str,
        model: str,
        base_url: str,
        temperature: float | None,
        max_tokens: int,
        script: str,
    ) -> PlayerRecord:
        player = PlayerRecord(
            id=uuid.uuid4().hex,
            name=name,
            provider=provider,
            model=model,
            base_url=base_url,
            temperature=temperature,
            max_tokens=max_tokens,
            script=script,
            created_at=datetime.now(UTC).isoformat(),
        )
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO players (
                    id, name, provider, model, base_url, temperature, max_tokens, script, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    player.id,
                    player.name,
                    player.provider,
                    player.model,
                    player.base_url,
                    player.temperature,
                    player.max_tokens,
                    player.script,
                    player.created_at,
                ),
            )
        return player

    def get_player(self, player_id: str) -> PlayerRecord | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM players WHERE id = ?", (player_id,)
            ).fetchone()
        return PlayerRecord(**dict(row)) if row is not None else None

    def list_players(self) -> list[PlayerRecord]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM players ORDER BY created_at, id"
            ).fetchall()
        return [PlayerRecord(**dict(row)) for row in rows]

    def create_match(self, *, pair_id: str, white_id: str, black_id: str) -> MatchRecord:
        match_id = uuid.uuid4().hex
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO matches (id, pair_id, white_id, black_id, status, created_at)
                VALUES (?, ?, ?, ?, 'running', ?)
                """,
                (match_id, pair_id, white_id, black_id, now),
            )
        match = self.get_match(match_id)
        if match is None:
            raise RuntimeError("created match could not be read")
        return match

    def get_match(self, match_id: str) -> MatchRecord | None:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT m.*, w.name AS white_name, b.name AS black_name
                FROM matches m
                JOIN players w ON w.id = m.white_id
                JOIN players b ON b.id = m.black_id
                WHERE m.id = ?
                """,
                (match_id,),
            ).fetchone()
        return self._match_from_row(row) if row is not None else None

    def list_matches(self) -> list[MatchRecord]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT m.*, w.name AS white_name, b.name AS black_name
                FROM matches m
                JOIN players w ON w.id = m.white_id
                JOIN players b ON b.id = m.black_id
                ORDER BY m.created_at DESC, m.id DESC
                """
            ).fetchall()
        return [self._match_from_row(row) for row in rows]

    @staticmethod
    def _match_from_row(row: sqlite3.Row) -> MatchRecord:
        values = dict(row)
        return MatchRecord(**{field: values[field] for field in MatchRecord.__dataclass_fields__})

    def append_event(self, match_id: str, event: MatchEvent) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO events (
                    match_id, sequence, kind, actor, content, role, move_uci, san, fen
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    match_id,
                    event.sequence,
                    event.kind,
                    event.actor,
                    event.content,
                    event.role,
                    event.move_uci,
                    event.san,
                    event.fen,
                ),
            )
        path = self.data_dir / "transcripts" / f"{match_id}.jsonl"
        with path.open("a", encoding="utf-8") as transcript:
            transcript.write(json.dumps(asdict(event), ensure_ascii=False) + "\n")

    def list_events(self, match_id: str) -> list[MatchEvent]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM events WHERE match_id = ? ORDER BY sequence", (match_id,)
            ).fetchall()
        return [
            MatchEvent(
                sequence=row["sequence"],
                kind=row["kind"],
                actor=row["actor"],
                content=row["content"],
                role=row["role"],
                move_uci=row["move_uci"],
                san=row["san"],
                fen=row["fen"],
            )
            for row in rows
        ]

    def finish_match(self, match_id: str, result: MatchResult, fingerprint: str) -> None:
        duplicate_of = None
        if result.status is MatchStatus.COMPLETED:
            match = self.get_match(match_id)
            if match is not None:
                with self._lock:
                    row = self._connection.execute(
                        """
                        SELECT id FROM matches
                        WHERE id != ? AND white_id = ? AND black_id = ? AND fingerprint = ?
                          AND status = 'completed'
                        ORDER BY created_at, id LIMIT 1
                        """,
                        (match_id, match.white_id, match.black_id, fingerprint),
                    ).fetchone()
                duplicate_of = row["id"] if row is not None else None
        with self._lock, self._connection:
            self._connection.execute(
                """
                UPDATE matches
                SET status = ?, outcome = ?, reason = ?, plies = ?, finished_at = ?,
                    fingerprint = ?, duplicate_of = ?
                WHERE id = ?
                """,
                (
                    result.status.value,
                    result.outcome.value if result.outcome is not None else None,
                    result.reason.value,
                    result.plies,
                    datetime.now(UTC).isoformat(),
                    fingerprint,
                    duplicate_of,
                    match_id,
                ),
            )
        summary = {
            "kind": "result",
            "status": result.status.value,
            "outcome": result.outcome.value if result.outcome is not None else None,
            "reason": result.reason.value,
            "plies": result.plies,
            "fingerprint": fingerprint,
            "duplicate_of": duplicate_of,
        }
        path = self.data_dir / "transcripts" / f"{match_id}.jsonl"
        with path.open("a", encoding="utf-8") as transcript:
            transcript.write(json.dumps(summary, ensure_ascii=False) + "\n")

    def invalidate_match(self, match_id: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                UPDATE matches
                SET status = 'invalid', outcome = NULL, reason = 'infrastructure',
                    finished_at = ?
                WHERE id = ? AND status = 'running'
                """,
                (datetime.now(UTC).isoformat(), match_id),
            )

    def invalidate_interrupted_matches(self) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                UPDATE matches
                SET status = 'invalid', outcome = NULL, reason = 'infrastructure',
                    finished_at = ?
                WHERE status = 'running'
                """,
                (datetime.now(UTC).isoformat(),),
            )


def public_player(player: PlayerRecord) -> dict[str, Any]:
    return asdict(player)


def public_match(match: MatchRecord) -> dict[str, Any]:
    return asdict(match)
