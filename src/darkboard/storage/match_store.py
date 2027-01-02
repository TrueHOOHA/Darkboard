from __future__ import annotations

import sqlite3
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from darkboard.domain import DuplicateIdentity, GameKind, MatchPurpose
from darkboard.evidence import choose_representative
from darkboard.match import (
    MatchEvent,
    MatchResult,
    MatchStatus,
    TerminationReason,
)
from darkboard.storage.database import Database, ensure_columns
from darkboard.storage.records import (
    CompletedPair,
    CompletedPairGame,
    MatchOrigin,
    MatchRecord,
    build_match_metadata,
    match_from_row,
    player_from_row,
)
from darkboard.storage.transcripts import TranscriptLog

_MATCH_SELECT = """
    SELECT m.*, w.name AS white_name, b.name AS black_name
    FROM matches m
    JOIN players w ON w.id = m.white_id
    JOIN players b ON b.id = m.black_id
"""
_MATCH_ORDER_ASC = "m.created_at, m.id"
_MATCH_ORDER_DESC = "m.created_at DESC, m.id DESC"


class MatchStore:
    def __init__(self, database: Database, transcripts: TranscriptLog) -> None:
        self._database = database
        self._transcripts = transcripts

    def migrate(self, connection: sqlite3.Connection) -> None:
        connection.execute(
            f"""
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
                purpose TEXT NOT NULL DEFAULT '{MatchPurpose.FREE.value}',
                batch_id TEXT,
                game_kind TEXT NOT NULL DEFAULT '{GameKind.CHESS.value}',
                FOREIGN KEY (white_id) REFERENCES players(id),
                FOREIGN KEY (black_id) REFERENCES players(id)
            )
            """
        )
        connection.execute(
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
                side_to_move TEXT,
                board_rows INTEGER,
                board_columns INTEGER,
                PRIMARY KEY (match_id, sequence),
                FOREIGN KEY (match_id) REFERENCES matches(id)
            )
            """
        )
        ensure_columns(
            connection,
            "matches",
            (
                ("rating_version_id", "TEXT"),
                ("purpose", f"TEXT NOT NULL DEFAULT '{MatchPurpose.FREE.value}'"),
                ("batch_id", "TEXT"),
                ("game_kind", f"TEXT NOT NULL DEFAULT '{GameKind.CHESS.value}'"),
            ),
        )
        ensure_columns(
            connection,
            "events",
            (
                ("side_to_move", "TEXT"),
                ("board_rows", "INTEGER"),
                ("board_columns", "INTEGER"),
            ),
        )

    def _select_matches_locked(
        self,
        connection: sqlite3.Connection,
        *,
        where: str = "",
        parameters: Sequence[Any] = (),
        order_by: str = _MATCH_ORDER_ASC,
    ) -> list[MatchRecord]:
        where_clause = f" WHERE {where}" if where else ""
        rows = connection.execute(
            f"{_MATCH_SELECT}{where_clause} ORDER BY {order_by}",
            tuple(parameters),
        ).fetchall()
        return [match_from_row(row) for row in rows]

    def _match_locked(self, connection: sqlite3.Connection, match_id: str) -> MatchRecord | None:
        matches = self._select_matches_locked(
            connection,
            where="m.id = ?",
            parameters=(match_id,),
        )
        return matches[0] if matches else None

    def _require_match_locked(self, connection: sqlite3.Connection, match_id: str) -> MatchRecord:
        match = self._match_locked(connection, match_id)
        if match is None:
            raise RuntimeError("match disappeared")
        return match

    def _metadata_for_match_locked(
        self, connection: sqlite3.Connection, match: MatchRecord
    ) -> dict[str, Any]:
        white_row = connection.execute(
            "SELECT * FROM players WHERE id = ?", (match.white_id,)
        ).fetchone()
        black_row = connection.execute(
            "SELECT * FROM players WHERE id = ?", (match.black_id,)
        ).fetchone()
        if white_row is None or black_row is None:
            raise RuntimeError("match players disappeared")
        return build_match_metadata(
            match,
            player_from_row(white_row),
            player_from_row(black_row),
        )

    def metadata(self, match: MatchRecord) -> dict[str, Any]:
        # The recorded header is the match's own metadata, including the
        # protocol version it was played under; recomputing it would relabel
        # matches played under a retired protocol.
        recorded = self._transcripts.header(match.id)
        if recorded is not None:
            return dict(recorded)
        with self._database.read() as connection:
            current = self._require_match_locked(connection, match.id)
            return self._metadata_for_match_locked(connection, current)

    def _ensure_transcript_header_locked(
        self, connection: sqlite3.Connection, match_id: str
    ) -> None:
        def metadata() -> dict[str, Any]:
            match = self._require_match_locked(connection, match_id)
            return self._metadata_for_match_locked(connection, match)

        self._transcripts.ensure_header(match_id, metadata)

    def transcript_file(self, match_id: str) -> Path | None:
        return self._transcripts.existing_file(match_id)

    @staticmethod
    def _event_from_row(row: sqlite3.Row) -> MatchEvent:
        return MatchEvent(
            sequence=row["sequence"],
            kind=row["kind"],
            actor=row["actor"],
            content=row["content"],
            role=row["role"],
            move_uci=row["move_uci"],
            san=row["san"],
            fen=row["fen"],
            side_to_move=row["side_to_move"],
            board_rows=row["board_rows"],
            board_columns=row["board_columns"],
        )

    def _insert_event_locked(
        self,
        connection: sqlite3.Connection,
        match_id: str,
        event: MatchEvent,
        *,
        append_transcript: bool = True,
    ) -> None:
        connection.execute(
            """
            INSERT INTO events (
                match_id, sequence, kind, actor, content, role, move_uci, san, fen,
                side_to_move, board_rows, board_columns
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                event.side_to_move,
                event.board_rows,
                event.board_columns,
            ),
        )
        if event.kind == "move":
            connection.execute(
                """
                UPDATE matches
                SET plies = (
                    SELECT COUNT(*) FROM events WHERE match_id = ? AND kind = 'move'
                )
                WHERE id = ?
                """,
                (match_id, match_id),
            )
        self._ensure_transcript_header_locked(connection, match_id)
        if append_transcript:
            self._transcripts.append(match_id, asdict(event))

    @staticmethod
    def _result_summary(
        *,
        status: str,
        outcome: str | None,
        reason: str,
        plies: int,
        fingerprint: str | None,
        duplicate_of: str | None,
    ) -> dict[str, Any]:
        return {
            "kind": "result",
            "status": status,
            "outcome": outcome,
            "reason": reason,
            "plies": plies,
            "fingerprint": fingerprint,
            "duplicate_of": duplicate_of,
        }

    def _recompute_duplicates_locked(
        self,
        connection: sqlite3.Connection,
        match_id: str,
        match: MatchRecord,
        fingerprint: str,
    ) -> str | None:
        identity = DuplicateIdentity.of(match, fingerprint)
        rows = connection.execute(
            """
            SELECT id, created_at FROM matches
            WHERE status = 'completed'
              AND rating_version_id IS ?
              AND purpose = ?
              AND game_kind = ?
              AND white_id = ?
              AND black_id = ?
              AND fingerprint = ?
            """,
            identity.sql_parameters(),
        ).fetchall()
        if not rows:
            return None
        representative_id, _ = choose_representative((row["id"], row["created_at"]) for row in rows)
        for row in rows:
            duplicate_of = None if row["id"] == representative_id else representative_id
            connection.execute(
                "UPDATE matches SET duplicate_of = ? WHERE id = ?",
                (duplicate_of, row["id"]),
            )
        return None if match_id == representative_id else representative_id

    def create(
        self,
        *,
        pair_id: str,
        white_id: str,
        black_id: str,
        origin: MatchOrigin,
    ) -> MatchRecord:
        match_id = uuid.uuid4().hex
        now = datetime.now(UTC).isoformat()
        with self._database.transaction() as connection:
            if origin.purpose is not MatchPurpose.FREE:
                version_row = connection.execute(
                    "SELECT game_kind FROM rating_versions WHERE id = ?",
                    (origin.rating_version_id,),
                ).fetchone()
                if version_row is None:
                    raise ValueError("rating version does not exist")
                version_kind = GameKind.parse(version_row["game_kind"])
                if origin.game_kind is not version_kind:
                    raise ValueError(
                        f"match game kind {origin.game_kind.value!r} does not match "
                        f"rating version game kind {version_kind.value!r}"
                    )
            connection.execute(
                """
                INSERT INTO matches (
                    id, pair_id, white_id, black_id, status, created_at,
                    rating_version_id, purpose, batch_id, game_kind
                ) VALUES (?, ?, ?, ?, 'running', ?, ?, ?, ?, ?)
                """,
                (
                    match_id,
                    pair_id,
                    white_id,
                    black_id,
                    now,
                    origin.rating_version_id,
                    origin.purpose.value,
                    origin.batch_id,
                    origin.game_kind.value,
                ),
            )
            self._ensure_transcript_header_locked(connection, match_id)
        match = self.get(match_id)
        if match is None:
            raise RuntimeError("created match could not be read")
        return match

    def get(self, match_id: str) -> MatchRecord | None:
        with self._database.read() as connection:
            return self._match_locked(connection, match_id)

    def list_all(self) -> list[MatchRecord]:
        with self._database.read() as connection:
            return self._select_matches_locked(connection, order_by=_MATCH_ORDER_DESC)

    def append_event(self, match_id: str, event: MatchEvent) -> None:
        if event.kind == "status":
            raise ValueError("terminal status events are written by finish or invalidate")
        with self._database.transaction() as connection:
            self._insert_event_locked(connection, match_id, event)

    def list_events(self, match_id: str) -> list[MatchEvent]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM events WHERE match_id = ? ORDER BY sequence", (match_id,)
            ).fetchall()
        return [self._event_from_row(row) for row in rows]

    def _terminal_status_event_locked(
        self, connection: sqlite3.Connection, match_id: str, content: str
    ) -> MatchEvent:
        status_row = connection.execute(
            """
            SELECT * FROM events
            WHERE match_id = ? AND kind = 'status'
            ORDER BY sequence DESC LIMIT 1
            """,
            (match_id,),
        ).fetchone()
        if status_row is not None:
            existing = self._event_from_row(status_row)
            if existing.content == content:
                return existing
        next_row = connection.execute(
            "SELECT COALESCE(MAX(sequence), 0) + 1 AS next FROM events WHERE match_id = ?",
            (match_id,),
        ).fetchone()
        sequence = int(next_row["next"]) if next_row is not None else 1
        event = MatchEvent(
            sequence=sequence,
            kind="status",
            actor="referee",
            content=content,
        )
        self._insert_event_locked(connection, match_id, event, append_transcript=False)
        return event

    def _record_summary(self, match: MatchRecord) -> dict[str, Any]:
        return self._result_summary(
            status=match.status,
            outcome=match.outcome,
            reason=match.reason or "",
            plies=match.plies,
            fingerprint=match.fingerprint,
            duplicate_of=match.duplicate_of,
        )

    def finish(self, match_id: str, result: MatchResult, fingerprint: str) -> MatchEvent | None:
        with self._database.transaction() as connection:
            match = self._require_match_locked(connection, match_id)
            if match.status != "running":
                return None
            outcome = result.outcome.value if result.outcome is not None else None
            content = f"{result.status.value}:{result.reason.value}"
            if result.terminal_event is not None:
                content = result.terminal_event.content
            event = self._terminal_status_event_locked(connection, match_id, content)
            connection.execute(
                """
                UPDATE matches
                SET status = ?, outcome = ?, reason = ?, plies = ?, finished_at = ?,
                    fingerprint = ?, duplicate_of = NULL
                WHERE id = ? AND status = 'running'
                """,
                (
                    result.status.value,
                    outcome,
                    result.reason.value,
                    result.plies,
                    datetime.now(UTC).isoformat(),
                    fingerprint,
                    match_id,
                ),
            )
            duplicate_of = None
            if result.status is MatchStatus.COMPLETED:
                duplicate_of = self._recompute_duplicates_locked(
                    connection, match_id, match, fingerprint
                )
            self._ensure_transcript_header_locked(connection, match_id)
            summary = self._result_summary(
                status=result.status.value,
                outcome=outcome,
                reason=result.reason.value,
                plies=result.plies,
                fingerprint=fingerprint,
                duplicate_of=duplicate_of,
            )
        self._transcripts.ensure_terminal(match_id, asdict(event), summary)
        return event

    def _invalidate_running_match_locked(
        self, connection: sqlite3.Connection, match_id: str
    ) -> tuple[MatchEvent, dict[str, Any]] | None:
        match = self._match_locked(connection, match_id)
        if match is None or match.status != "running":
            return None
        event = self._terminal_status_event_locked(
            connection,
            match_id,
            f"invalid:{TerminationReason.INFRASTRUCTURE.value}",
        )
        connection.execute(
            """
            UPDATE matches
            SET status = 'invalid', outcome = NULL, reason = 'infrastructure',
                finished_at = ?, duplicate_of = NULL
            WHERE id = ? AND status = 'running'
            """,
            (datetime.now(UTC).isoformat(), match_id),
        )
        self._ensure_transcript_header_locked(connection, match_id)
        summary = self._result_summary(
            status=MatchStatus.INVALID.value,
            outcome=None,
            reason=TerminationReason.INFRASTRUCTURE.value,
            plies=match.plies,
            fingerprint=match.fingerprint,
            duplicate_of=None,
        )
        return event, summary

    def invalidate(self, match_id: str) -> MatchEvent | None:
        with self._database.transaction() as connection:
            pending = self._invalidate_running_match_locked(connection, match_id)
        if pending is None:
            return None
        event, summary = pending
        self._transcripts.ensure_terminal(match_id, asdict(event), summary)
        return event

    def invalidate_interrupted(self) -> list[MatchEvent]:
        events: list[MatchEvent] = []
        pending: list[tuple[str, MatchEvent, dict[str, Any]]] = []
        with self._database.transaction() as connection:
            rows = connection.execute(
                "SELECT id FROM matches WHERE status = 'running' ORDER BY created_at, id"
            ).fetchall()
            for row in rows:
                result = self._invalidate_running_match_locked(connection, row["id"])
                if result is not None:
                    event, summary = result
                    events.append(event)
                    pending.append((row["id"], event, summary))
        for match_id, event, summary in pending:
            self._transcripts.ensure_terminal(match_id, asdict(event), summary)
        return events

    def recover_terminal_transcripts(self) -> int:
        """Repair committed terminal matches whose JSONL terminal lines are missing."""
        with self._database.read() as connection:
            matches = self._select_matches_locked(
                connection,
                where="m.status != 'running'",
            )
            pending: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
            for match in matches:
                if self._transcripts.existing_file(match.id) is None:
                    continue
                status_row = connection.execute(
                    """
                    SELECT * FROM events
                    WHERE match_id = ? AND kind = 'status'
                    ORDER BY sequence DESC LIMIT 1
                    """,
                    (match.id,),
                ).fetchone()
                if status_row is None:
                    continue
                event = self._event_from_row(status_row)
                pending.append((match.id, asdict(event), self._record_summary(match)))
        repaired = 0
        for match_id, status_payload, summary in pending:
            if self._transcripts.ensure_terminal(match_id, status_payload, summary):
                repaired += 1
        return repaired

    def for_version(self, version_id: str, purpose: MatchPurpose | str) -> list[MatchRecord]:
        resolved_purpose = MatchPurpose.parse(purpose)
        with self._database.read() as connection:
            return self._select_matches_locked(
                connection,
                where="m.rating_version_id = ? AND m.purpose = ?",
                parameters=(version_id, resolved_purpose.value),
            )

    def for_batch(self, batch_id: str) -> list[MatchRecord]:
        with self._database.read() as connection:
            return self._select_matches_locked(
                connection,
                where="m.batch_id = ?",
                parameters=(batch_id,),
            )

    def for_candidate(self, version_id: str, candidate_id: str) -> list[MatchRecord]:
        with self._database.read() as connection:
            return self._select_matches_locked(
                connection,
                where=(
                    "m.rating_version_id = ? AND m.purpose = ? "
                    "AND (m.white_id = ? OR m.black_id = ?)"
                ),
                parameters=(
                    version_id,
                    MatchPurpose.CANDIDATE.value,
                    candidate_id,
                    candidate_id,
                ),
            )

    def completed_pairs(
        self,
        *,
        game_kind: GameKind | str,
        rating_version_id: str | None = None,
        purpose: MatchPurpose | str | None = None,
        player_ids: Sequence[str] | None = None,
    ) -> list[CompletedPair]:
        kind = GameKind.parse(game_kind)
        conditions = ["m.game_kind = ?", "m.white_id != m.black_id"]
        parameters: list[Any] = [kind.value]
        if rating_version_id is not None:
            conditions.append("m.rating_version_id = ?")
            parameters.append(rating_version_id)
        if purpose is not None:
            resolved_purpose = MatchPurpose.parse(purpose)
            conditions.append("m.purpose = ?")
            parameters.append(resolved_purpose.value)
        if player_ids is not None:
            ids = list(dict.fromkeys(player_ids))
            if not ids:
                return []
            placeholders = ", ".join("?" for _ in ids)
            conditions.append(f"m.white_id IN ({placeholders}) AND m.black_id IN ({placeholders})")
            parameters.extend(ids)
            parameters.extend(ids)
        with self._database.read() as connection:
            matches = self._select_matches_locked(
                connection,
                where=" AND ".join(conditions),
                parameters=parameters,
            )
            grouped: dict[str, list[MatchRecord]] = defaultdict(list)
            for match in matches:
                grouped[match.pair_id].append(match)
            pairs: list[CompletedPair] = []
            for pair_id in sorted(grouped):
                pair_matches = grouped[pair_id]
                if len(pair_matches) != 2:
                    continue
                if any(match.status != "completed" for match in pair_matches):
                    continue
                first, second = pair_matches
                if (first.white_id, first.black_id) != (second.black_id, second.white_id):
                    continue
                rows = connection.execute(
                    "SELECT match_id, move_uci FROM events "
                    "WHERE kind = 'move' AND move_uci IS NOT NULL AND match_id IN (?, ?) "
                    "ORDER BY match_id, sequence",
                    (first.id, second.id),
                ).fetchall()
                moves: dict[str, list[str]] = defaultdict(list)
                for row in rows:
                    moves[row["match_id"]].append(row["move_uci"])
                ordered = sorted(pair_matches, key=lambda item: item.white_id)
                pairs.append(
                    CompletedPair(
                        pair_id=pair_id,
                        games=tuple(
                            CompletedPairGame(
                                match=match,
                                moves=tuple(moves.get(match.id, ())),
                            )
                            for match in ordered
                        ),
                    )
                )
        return pairs

    def effective_match_count(self, version_id: str) -> int:
        with self._database.read() as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS count FROM matches
                WHERE rating_version_id = ? AND status = 'completed' AND duplicate_of IS NULL
                """,
                (version_id,),
            ).fetchone()
        return int(row["count"]) if row is not None else 0
