from __future__ import annotations

from pathlib import Path

from darkboard.rating import DEFAULT_GAME_KIND
from darkboard.storage.database import Database
from darkboard.storage.match_store import MatchStore
from darkboard.storage.player_store import PlayerStore
from darkboard.storage.rating_store import RatingStore
from darkboard.storage.records import (
    EvaluationBatchRecord,
    LeaderboardEntry,
    MatchOrigin,
    MatchRecord,
    PlayerRecord,
    RatingVersionRecord,
    build_match_metadata,
    player_config_snapshot,
    public_match,
    public_player,
)
from darkboard.storage.transcripts import TranscriptLog

__all__ = [
    "DEFAULT_GAME_KIND",
    "EvaluationBatchRecord",
    "LeaderboardEntry",
    "MatchOrigin",
    "MatchRecord",
    "PlayerRecord",
    "RatingVersionRecord",
    "Store",
    "build_match_metadata",
    "player_config_snapshot",
    "public_match",
    "public_player",
]


class Store:
    """Composition root for Darkboard persistence."""

    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir = data_dir
        self._database = Database(data_dir / "darkboard.db")
        transcripts = TranscriptLog(data_dir)
        self.players = PlayerStore(self._database)
        self.matches = MatchStore(self._database, transcripts)
        self.ratings = RatingStore(self._database)
        with self._database.transaction() as connection:
            self.players.migrate(connection)
            self.matches.migrate(connection)
            self.ratings.migrate(connection)

    def close(self) -> None:
        self._database.close()
