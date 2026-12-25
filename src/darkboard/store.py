import json
import sqlite3
import threading
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from darkboard.match import MatchEvent, MatchResult, MatchStatus
from darkboard.rating import RatingEstimate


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
    rating_version_id: str | None
    purpose: str
    batch_id: str | None


@dataclass(frozen=True)
class RatingVersionRecord:
    id: str
    name: str
    status: str
    created_at: str
    finalized_at: str | None


@dataclass(frozen=True)
class EvaluationBatchRecord:
    id: str
    rating_version_id: str
    candidate_id: str
    status: str
    created_at: str
    completed_at: str | None


@dataclass(frozen=True)
class LeaderboardEntry:
    player_id: str
    name: str
    kind: str
    rating: float | None
    ci_low: float | None
    ci_high: float | None
    effective_games: int
    duplicate_games: int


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
                    rating_version_id TEXT,
                    purpose TEXT NOT NULL DEFAULT 'free',
                    batch_id TEXT,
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
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS rating_versions (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    finalized_at TEXT
                )
                """
            )
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS rating_version_members (
                    rating_version_id TEXT NOT NULL,
                    player_id TEXT NOT NULL,
                    PRIMARY KEY (rating_version_id, player_id),
                    FOREIGN KEY (rating_version_id) REFERENCES rating_versions(id),
                    FOREIGN KEY (player_id) REFERENCES players(id)
                )
                """
            )
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS reference_ratings (
                    rating_version_id TEXT NOT NULL,
                    player_id TEXT NOT NULL,
                    rating REAL,
                    ci_low REAL,
                    ci_high REAL,
                    effective_games INTEGER NOT NULL,
                    duplicate_games INTEGER NOT NULL,
                    PRIMARY KEY (rating_version_id, player_id)
                )
                """
            )
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS evaluation_batches (
                    id TEXT PRIMARY KEY,
                    rating_version_id TEXT NOT NULL,
                    candidate_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    FOREIGN KEY (rating_version_id) REFERENCES rating_versions(id),
                    FOREIGN KEY (candidate_id) REFERENCES players(id)
                )
                """
            )
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS candidate_ratings (
                    rating_version_id TEXT NOT NULL,
                    player_id TEXT NOT NULL,
                    rating REAL,
                    ci_low REAL,
                    ci_high REAL,
                    effective_games INTEGER NOT NULL,
                    duplicate_games INTEGER NOT NULL,
                    PRIMARY KEY (rating_version_id, player_id)
                )
                """
            )
            match_columns = {
                row["name"] for row in self._connection.execute("PRAGMA table_info(matches)")
            }
            for name, definition in (
                ("rating_version_id", "TEXT"),
                ("purpose", "TEXT NOT NULL DEFAULT 'free'"),
                ("batch_id", "TEXT"),
            ):
                if name not in match_columns:
                    self._connection.execute(f"ALTER TABLE matches ADD COLUMN {name} {definition}")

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

    def create_match(
        self,
        *,
        pair_id: str,
        white_id: str,
        black_id: str,
        rating_version_id: str | None = None,
        purpose: str = "free",
        batch_id: str | None = None,
    ) -> MatchRecord:
        match_id = uuid.uuid4().hex
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO matches (
                    id, pair_id, white_id, black_id, status, created_at,
                    rating_version_id, purpose, batch_id
                ) VALUES (?, ?, ?, ?, 'running', ?, ?, ?, ?)
                """,
                (
                    match_id,
                    pair_id,
                    white_id,
                    black_id,
                    now,
                    rating_version_id,
                    purpose,
                    batch_id,
                ),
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

    def create_rating_version(
        self, *, name: str, player_ids: Sequence[str]
    ) -> RatingVersionRecord:
        version = RatingVersionRecord(
            id=uuid.uuid4().hex,
            name=name,
            status="calibrating",
            created_at=datetime.now(UTC).isoformat(),
            finalized_at=None,
        )
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO rating_versions (id, name, status, created_at) VALUES (?, ?, ?, ?)",
                (version.id, version.name, version.status, version.created_at),
            )
            self._connection.executemany(
                "INSERT INTO rating_version_members (rating_version_id, player_id) VALUES (?, ?)",
                [(version.id, player_id) for player_id in player_ids],
            )
        return version

    def get_rating_version(self, version_id: str) -> RatingVersionRecord | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM rating_versions WHERE id = ?", (version_id,)
            ).fetchone()
        return RatingVersionRecord(**dict(row)) if row is not None else None

    def list_rating_versions(self) -> list[RatingVersionRecord]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM rating_versions ORDER BY created_at DESC, id DESC"
            ).fetchall()
        return [RatingVersionRecord(**dict(row)) for row in rows]

    def reference_members(self, version_id: str) -> list[PlayerRecord]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT p.* FROM rating_version_members m
                JOIN players p ON p.id = m.player_id
                WHERE m.rating_version_id = ? ORDER BY p.created_at, p.id
                """,
                (version_id,),
            ).fetchall()
        return [PlayerRecord(**dict(row)) for row in rows]

    def create_evaluation_batch(
        self, *, rating_version_id: str, candidate_id: str
    ) -> EvaluationBatchRecord:
        batch = EvaluationBatchRecord(
            id=uuid.uuid4().hex,
            rating_version_id=rating_version_id,
            candidate_id=candidate_id,
            status="running",
            created_at=datetime.now(UTC).isoformat(),
            completed_at=None,
        )
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO evaluation_batches (
                    id, rating_version_id, candidate_id, status, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    batch.id,
                    batch.rating_version_id,
                    batch.candidate_id,
                    batch.status,
                    batch.created_at,
                ),
            )
        return batch

    def get_evaluation_batch(self, batch_id: str) -> EvaluationBatchRecord | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM evaluation_batches WHERE id = ?", (batch_id,)
            ).fetchone()
        return EvaluationBatchRecord(**dict(row)) if row is not None else None

    def matches_for_version(self, version_id: str, purpose: str) -> list[MatchRecord]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT m.*, w.name AS white_name, b.name AS black_name
                FROM matches m
                JOIN players w ON w.id = m.white_id
                JOIN players b ON b.id = m.black_id
                WHERE m.rating_version_id = ? AND m.purpose = ?
                ORDER BY m.created_at, m.id
                """,
                (version_id, purpose),
            ).fetchall()
        return [self._match_from_row(row) for row in rows]

    def matches_for_batch(self, batch_id: str) -> list[MatchRecord]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT m.*, w.name AS white_name, b.name AS black_name
                FROM matches m
                JOIN players w ON w.id = m.white_id
                JOIN players b ON b.id = m.black_id
                WHERE m.batch_id = ? ORDER BY m.created_at, m.id
                """,
                (batch_id,),
            ).fetchall()
        return [self._match_from_row(row) for row in rows]

    def matches_for_candidate(self, version_id: str, candidate_id: str) -> list[MatchRecord]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT m.*, w.name AS white_name, b.name AS black_name
                FROM matches m
                JOIN players w ON w.id = m.white_id
                JOIN players b ON b.id = m.black_id
                WHERE m.rating_version_id = ? AND m.purpose = 'candidate'
                  AND (m.white_id = ? OR m.black_id = ?)
                ORDER BY m.created_at, m.id
                """,
                (version_id, candidate_id, candidate_id),
            ).fetchall()
        return [self._match_from_row(row) for row in rows]

    def save_reference_ratings(
        self, version_id: str, estimates: Mapping[str, RatingEstimate]
    ) -> None:
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connection:
            self._connection.executemany(
                """
                INSERT INTO reference_ratings (
                    rating_version_id, player_id, rating, ci_low, ci_high,
                    effective_games, duplicate_games
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (rating_version_id, player_id) DO UPDATE SET
                    rating = excluded.rating, ci_low = excluded.ci_low, ci_high = excluded.ci_high,
                    effective_games = excluded.effective_games,
                    duplicate_games = excluded.duplicate_games
                """,
                [
                    (
                        version_id,
                        player_id,
                        estimate.rating,
                        estimate.ci_low,
                        estimate.ci_high,
                        estimate.effective_games,
                        estimate.duplicate_games,
                    )
                    for player_id, estimate in estimates.items()
                ],
            )
            self._connection.execute(
                "UPDATE rating_versions SET status = 'ready', finalized_at = ? WHERE id = ?",
                (now, version_id),
            )

    def save_candidate_rating(self, batch_id: str, estimate: RatingEstimate) -> None:
        batch = self.get_evaluation_batch(batch_id)
        if batch is None:
            raise RuntimeError("evaluation batch disappeared")
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO candidate_ratings (
                    rating_version_id, player_id, rating, ci_low, ci_high,
                    effective_games, duplicate_games
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (rating_version_id, player_id) DO UPDATE SET
                    rating = excluded.rating, ci_low = excluded.ci_low, ci_high = excluded.ci_high,
                    effective_games = excluded.effective_games,
                    duplicate_games = excluded.duplicate_games
                """,
                (
                    batch.rating_version_id,
                    estimate.player_id,
                    estimate.rating,
                    estimate.ci_low,
                    estimate.ci_high,
                    estimate.effective_games,
                    estimate.duplicate_games,
                ),
            )
            self._connection.execute(
                "UPDATE evaluation_batches SET status = 'completed', completed_at = ? WHERE id = ?",
                (datetime.now(UTC).isoformat(), batch_id),
            )

    def reference_rating_map(self, version_id: str) -> dict[str, float]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT player_id, rating FROM reference_ratings
                WHERE rating_version_id = ? AND rating IS NOT NULL
                """,
                (version_id,),
            ).fetchall()
        return {row["player_id"]: float(row["rating"]) for row in rows}

    def leaderboard(self, version_id: str) -> list[LeaderboardEntry]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT r.player_id, p.name, 'reference' AS kind, r.rating,
                       r.ci_low, r.ci_high, r.effective_games, r.duplicate_games
                FROM reference_ratings r JOIN players p ON p.id = r.player_id
                WHERE r.rating_version_id = ?
                UNION ALL
                SELECT c.player_id, p.name, 'candidate' AS kind, c.rating,
                       c.ci_low, c.ci_high, c.effective_games, c.duplicate_games
                FROM candidate_ratings c JOIN players p ON p.id = c.player_id
                WHERE c.rating_version_id = ?
                """,
                (version_id, version_id),
            ).fetchall()
        entries = [LeaderboardEntry(**dict(row)) for row in rows]
        return sorted(
            entries,
            key=lambda entry: (
                entry.rating is None,
                -entry.rating if entry.rating is not None else 0,
                entry.name,
                entry.player_id,
            ),
        )

    def has_pending_rating_work(self) -> bool:
        with self._lock:
            calibrating = self._connection.execute(
                "SELECT 1 FROM rating_versions WHERE status = 'calibrating' LIMIT 1"
            ).fetchone()
            running = self._connection.execute(
                "SELECT 1 FROM evaluation_batches WHERE status = 'running' LIMIT 1"
            ).fetchone()
        return calibrating is not None or running is not None


def public_player(player: PlayerRecord) -> dict[str, Any]:
    return asdict(player)


def public_match(match: MatchRecord) -> dict[str, Any]:
    return asdict(match)
