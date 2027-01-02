from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Literal

from darkboard.domain import GameKind
from darkboard.game_rules import game_spec
from darkboard.rating import RatingEstimate
from darkboard.storage.database import Database, ensure_columns
from darkboard.storage.records import (
    EvaluationBatchRecord,
    LeaderboardEntry,
    PlayerRecord,
    RatingVersionRecord,
    player_from_row,
    rating_version_from_row,
)

_RatingTable = Literal["reference_ratings", "candidate_ratings"]


class RatingStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def migrate(self, connection: sqlite3.Connection) -> None:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS rating_versions (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                finalized_at TEXT,
                game_kind TEXT NOT NULL DEFAULT 'chess',
                UNIQUE (game_kind, name)
            )
            """
        )
        ensure_columns(
            connection,
            "rating_versions",
            (
                ("game_kind", f"TEXT NOT NULL DEFAULT '{GameKind.CHESS.value}'"),
                ("protocol_version", "TEXT"),
            ),
        )
        self._migrate_version_name_namespace(connection)
        connection.execute(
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
        connection.execute(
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
        connection.execute(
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
        connection.execute(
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

    @staticmethod
    def _migrate_version_name_namespace(connection: sqlite3.Connection) -> None:
        unique_columns: list[list[str]] = []
        for row in connection.execute("PRAGMA index_list(rating_versions)").fetchall():
            if not row["unique"]:
                continue
            columns = [
                info["name"]
                for info in connection.execute(f"PRAGMA index_info('{row['name']}')").fetchall()
            ]
            unique_columns.append(columns)
        if ["name"] in unique_columns:
            connection.execute(
                """
                CREATE TABLE rating_versions_migrated (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    finalized_at TEXT,
                    game_kind TEXT NOT NULL DEFAULT 'chess',
                    protocol_version TEXT,
                    UNIQUE (game_kind, name)
                )
                """
            )
            connection.execute(
                """
                INSERT INTO rating_versions_migrated (
                    id, name, status, created_at, finalized_at, game_kind
                )
                SELECT id, name, status, created_at, finalized_at, game_kind
                FROM rating_versions
                """
            )
            connection.execute("DROP TABLE rating_versions")
            connection.execute("ALTER TABLE rating_versions_migrated RENAME TO rating_versions")
            unique_columns = [["game_kind", "name"]]
        if ["game_kind", "name"] not in unique_columns:
            connection.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS ux_rating_versions_kind_name
                ON rating_versions (game_kind, name)
                """
            )

    def create_version(
        self,
        *,
        name: str,
        player_ids: Sequence[str],
        game_kind: GameKind | str = GameKind.CHESS,
    ) -> RatingVersionRecord:
        kind = GameKind.parse(game_kind)
        version = RatingVersionRecord(
            id=uuid.uuid4().hex,
            name=name,
            status="calibrating",
            created_at=datetime.now(UTC).isoformat(),
            finalized_at=None,
            game_kind=kind,
            protocol_version=game_spec(kind).protocol_version,
        )
        with self._database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO rating_versions (
                    id, name, status, created_at, game_kind, protocol_version
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    version.id,
                    version.name,
                    version.status,
                    version.created_at,
                    version.game_kind.value,
                    version.protocol_version,
                ),
            )
            connection.executemany(
                "INSERT INTO rating_version_members (rating_version_id, player_id) VALUES (?, ?)",
                [(version.id, player_id) for player_id in player_ids],
            )
        return version

    def get_version(self, version_id: str) -> RatingVersionRecord | None:
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT * FROM rating_versions WHERE id = ?", (version_id,)
            ).fetchone()
        return rating_version_from_row(row) if row is not None else None

    def list_versions(self) -> list[RatingVersionRecord]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM rating_versions ORDER BY created_at DESC, id DESC"
            ).fetchall()
        return [rating_version_from_row(row) for row in rows]

    def reference_members(self, version_id: str) -> list[PlayerRecord]:
        with self._database.read() as connection:
            rows = connection.execute(
                """
                SELECT p.* FROM rating_version_members m
                JOIN players p ON p.id = m.player_id
                WHERE m.rating_version_id = ? ORDER BY p.created_at, p.id
                """,
                (version_id,),
            ).fetchall()
        return [player_from_row(row) for row in rows]

    def create_batch(self, *, rating_version_id: str, candidate_id: str) -> EvaluationBatchRecord:
        batch = EvaluationBatchRecord(
            id=uuid.uuid4().hex,
            rating_version_id=rating_version_id,
            candidate_id=candidate_id,
            status="running",
            created_at=datetime.now(UTC).isoformat(),
            completed_at=None,
        )
        with self._database.transaction() as connection:
            connection.execute(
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

    def get_batch(self, batch_id: str) -> EvaluationBatchRecord | None:
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT * FROM evaluation_batches WHERE id = ?", (batch_id,)
            ).fetchone()
        return EvaluationBatchRecord(**dict(row)) if row is not None else None

    def list_running_batches(self) -> list[EvaluationBatchRecord]:
        with self._database.read() as connection:
            rows = connection.execute(
                """
                SELECT * FROM evaluation_batches
                WHERE status = 'running' ORDER BY created_at, id
                """
            ).fetchall()
        return [EvaluationBatchRecord(**dict(row)) for row in rows]

    def _upsert_ratings_locked(
        self,
        connection: sqlite3.Connection,
        *,
        table: _RatingTable,
        version_id: str,
        estimates: Iterable[tuple[str, RatingEstimate]],
    ) -> None:
        rows = [
            (
                version_id,
                player_id,
                estimate.rating,
                estimate.ci_low,
                estimate.ci_high,
                estimate.effective_games,
                estimate.duplicate_games,
            )
            for player_id, estimate in estimates
        ]
        connection.executemany(
            f"""
            INSERT INTO {table} (
                rating_version_id, player_id, rating, ci_low, ci_high,
                effective_games, duplicate_games
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (rating_version_id, player_id) DO UPDATE SET
                rating = excluded.rating, ci_low = excluded.ci_low, ci_high = excluded.ci_high,
                effective_games = excluded.effective_games,
                duplicate_games = excluded.duplicate_games
            """,
            rows,
        )

    def save_reference_ratings(
        self, version_id: str, estimates: Mapping[str, RatingEstimate]
    ) -> None:
        now = datetime.now(UTC).isoformat()
        with self._database.transaction() as connection:
            self._upsert_ratings_locked(
                connection,
                table="reference_ratings",
                version_id=version_id,
                estimates=estimates.items(),
            )
            connection.execute(
                "UPDATE rating_versions SET status = 'ready', finalized_at = ? WHERE id = ?",
                (now, version_id),
            )

    def save_candidate_rating(
        self,
        *,
        rating_version_id: str,
        candidate_id: str,
        estimate: RatingEstimate,
    ) -> None:
        if estimate.player_id != candidate_id:
            raise ValueError("candidate rating estimate does not match candidate id")
        with self._database.transaction() as connection:
            self._upsert_ratings_locked(
                connection,
                table="candidate_ratings",
                version_id=rating_version_id,
                estimates=((candidate_id, estimate),),
            )

    def complete_batch(self, batch_id: str) -> None:
        with self._database.transaction() as connection:
            connection.execute(
                "UPDATE evaluation_batches SET status = 'completed', completed_at = ? "
                "WHERE id = ? AND status = 'running'",
                (datetime.now(UTC).isoformat(), batch_id),
            )

    def reference_rating_map(self, version_id: str) -> dict[str, float]:
        with self._database.read() as connection:
            rows = connection.execute(
                """
                SELECT player_id, rating FROM reference_ratings
                WHERE rating_version_id = ? AND rating IS NOT NULL
                """,
                (version_id,),
            ).fetchall()
        return {row["player_id"]: float(row["rating"]) for row in rows}

    def leaderboard(self, version_id: str) -> list[LeaderboardEntry]:
        with self._database.read() as connection:
            rows = connection.execute(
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

    def has_pending_work(self) -> bool:
        with self._database.read() as connection:
            calibrating = connection.execute(
                "SELECT 1 FROM rating_versions WHERE status = 'calibrating' LIMIT 1"
            ).fetchone()
            running = connection.execute(
                "SELECT 1 FROM evaluation_batches WHERE status = 'running' LIMIT 1"
            ).fetchone()
        return calibrating is not None or running is not None
