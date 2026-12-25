from __future__ import annotations

import sqlite3
from pathlib import Path

from darkboard.storage.database import Database
from darkboard.storage.match_store import MatchStore
from darkboard.storage.player_store import PlayerStore
from darkboard.storage.rating_store import RatingStore
from darkboard.storage.transcripts import TranscriptLog


class Store:
    """Composition root for Darkboard persistence."""

    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self._database = Database(data_dir / "darkboard.db")
        transcripts = TranscriptLog(data_dir)
        self.players = PlayerStore(self._database)
        self.matches = MatchStore(self._database, transcripts)
        self.ratings = RatingStore(self._database)

        def migrate(connection: sqlite3.Connection) -> None:
            self.players.migrate(connection)
            self.matches.migrate(connection)
            self.ratings.migrate(connection)

        self._database.migrate(migrate)

    def close(self) -> None:
        self._database.close()
