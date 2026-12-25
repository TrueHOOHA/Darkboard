from __future__ import annotations

import sqlite3
import uuid
from datetime import UTC, datetime

from darkboard.storage.database import Database
from darkboard.storage.records import PlayerRecord, player_from_row


class PlayerStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def migrate(self, connection: sqlite3.Connection) -> None:
        connection.execute(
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

    def create(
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
        with self._database.transaction() as connection:
            connection.execute(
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

    def get(self, player_id: str) -> PlayerRecord | None:
        with self._database.read() as connection:
            row = connection.execute("SELECT * FROM players WHERE id = ?", (player_id,)).fetchone()
        return player_from_row(row) if row is not None else None

    def list_all(self) -> list[PlayerRecord]:
        with self._database.read() as connection:
            rows = connection.execute("SELECT * FROM players ORDER BY created_at, id").fetchall()
        return [player_from_row(row) for row in rows]
