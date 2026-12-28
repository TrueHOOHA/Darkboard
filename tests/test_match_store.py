from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from darkboard.domain import Outcome, TerminationReason
from darkboard.match import MatchEvent, MatchResult, MatchStatus
from darkboard.storage.records import MatchOrigin
from darkboard.store import Store


def make_store(tmp_path: Path) -> Store:
    store = Store(tmp_path / "var")
    return store


def make_players(store: Store):
    white = store.players.create(
        name="White",
        provider="mock",
        model="scripted-v1",
        base_url="https://api.openai.com/v1",
        temperature=0.0,
        max_tokens=256,
        script="resign",
    )
    black = store.players.create(
        name="Black",
        provider="mock",
        model="scripted-v1",
        base_url="https://api.openai.com/v1",
        temperature=0.0,
        max_tokens=256,
        script="e2e4",
    )
    return white, black


def transcript_lines(store: Store, match_id: str) -> list[dict[str, object]]:
    path = store.matches.transcript_file(match_id)
    assert path is not None
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def completed_result(
    *,
    events: tuple[MatchEvent, ...] = (),
) -> MatchResult:
    return MatchResult(
        status=MatchStatus.COMPLETED,
        outcome=Outcome.WHITE_WIN,
        reason=TerminationReason.RESIGNATION,
        plies=0,
        events=events,
        white_dialogue=(),
        black_dialogue=(),
    )


def test_event_store_round_trips_side_to_move_and_board_dimensions(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    try:
        white, black = make_players(store)
        match = store.matches.create(
            pair_id="pair-1",
            white_id=white.id,
            black_id=black.id,
            origin=MatchOrigin.free("go"),
        )
        event = MatchEvent(
            sequence=1,
            kind="move",
            actor="white",
            content="d4",
            move_uci="d4",
            fen="test-snapshot",
            side_to_move="black",
            board_rows=19,
            board_columns=19,
        )
        store.matches.append_event(match.id, event)
        assert store.matches.list_events(match.id) == [event]
        lines = transcript_lines(store, match.id)
        assert lines[1] == {
            "sequence": 1,
            "kind": "move",
            "actor": "white",
            "content": "d4",
            "role": None,
            "move_uci": "d4",
            "san": None,
            "fen": "test-snapshot",
            "side_to_move": "black",
            "board_rows": 19,
            "board_columns": 19,
        }
    finally:
        store.close()


def test_store_migration_adds_snapshot_columns_to_legacy_events_table(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    try:
        white, black = make_players(store)
        match = store.matches.create(
            pair_id="pair-1",
            white_id=white.id,
            black_id=black.id,
            origin=MatchOrigin.free(),
        )
        store.matches.append_event(
            match.id,
            MatchEvent(
                sequence=1,
                kind="move",
                actor="white",
                content="e2e4",
                move_uci="e2e4",
                fen="rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
                side_to_move="black",
                board_rows=8,
                board_columns=8,
            ),
        )
    finally:
        store.close()

    connection = sqlite3.connect(tmp_path / "var" / "darkboard.db")
    try:
        connection.executescript(
            """
            ALTER TABLE events RENAME TO events_new;
            CREATE TABLE events (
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
            );
            INSERT INTO events (
                match_id, sequence, kind, actor, content, role, move_uci, san, fen
            )
            SELECT match_id, sequence, kind, actor, content, role, move_uci, san, fen
            FROM events_new;
            DROP TABLE events_new;
            """
        )
        connection.commit()
    finally:
        connection.close()

    reopened = make_store(tmp_path)
    try:
        events = reopened.matches.list_events(match.id)
        assert len(events) == 1
        assert events[0].move_uci == "e2e4"
        assert events[0].side_to_move is None
        assert events[0].board_rows is None
        assert events[0].board_columns is None
    finally:
        reopened.close()


def test_finish_is_the_only_writer_of_terminal_state_and_summary(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    try:
        white, black = make_players(store)
        match = store.matches.create(
            pair_id="pair-1",
            white_id=white.id,
            black_id=black.id,
            origin=MatchOrigin.free(),
        )
        move = MatchEvent(sequence=1, kind="move", actor="white", content="e2e4")
        store.matches.append_event(match.id, move)
        with pytest.raises(ValueError, match="terminal status"):
            store.matches.append_event(
                match.id,
                MatchEvent(
                    sequence=2,
                    kind="status",
                    actor="referee",
                    content="completed:resignation",
                ),
            )
        terminal = store.matches.finish(match.id, completed_result(), "fingerprint-1")
        assert terminal is not None
        assert terminal.kind == "status"
        assert terminal.content == "completed:resignation"

        current = store.matches.get(match.id)
        assert current is not None
        assert current.status == "completed"
        assert current.outcome == "white_win"
        assert current.reason == "resignation"
        events = store.matches.list_events(match.id)
        assert [event.kind for event in events] == ["move", "status"]
        assert events[-1] == terminal

        lines = transcript_lines(store, match.id)
        assert [line["kind"] for line in lines] == ["metadata", "move", "status", "result"]
        assert lines[-2]["content"] == "completed:resignation"
        assert lines[-1]["status"] == "completed"
        assert lines[-1]["duplicate_of"] is None

        assert store.matches.finish(match.id, completed_result(), "fingerprint-2") is None
        assert [line["kind"] for line in transcript_lines(store, match.id)] == [
            "metadata",
            "move",
            "status",
            "result",
        ]
    finally:
        store.close()


def test_finish_transcript_failure_is_recoverable_without_duplicate_terminal_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make_store(tmp_path)
    try:
        white, black = make_players(store)
        match = store.matches.create(
            pair_id="pair-1",
            white_id=white.id,
            black_id=black.id,
            origin=MatchOrigin.free(),
        )
        transcripts = store.matches._transcripts
        original = transcripts.ensure_terminal

        def fail_append(*_args, **_kwargs):
            raise OSError("simulated transcript failure")

        monkeypatch.setattr(transcripts, "ensure_terminal", fail_append)
        with pytest.raises(OSError, match="simulated"):
            store.matches.finish(match.id, completed_result(), "fingerprint-1")

        current = store.matches.get(match.id)
        assert current is not None
        assert current.status == "completed"
        assert [event.kind for event in store.matches.list_events(match.id)] == ["status"]
        assert [line["kind"] for line in transcript_lines(store, match.id)] == ["metadata"]

        monkeypatch.setattr(transcripts, "ensure_terminal", original)
        assert store.matches.recover_terminal_transcripts() == 1
        lines = transcript_lines(store, match.id)
        assert [line["kind"] for line in lines] == ["metadata", "status", "result"]
        assert store.matches.recover_terminal_transcripts() == 0
        assert [line["kind"] for line in transcript_lines(store, match.id)] == [
            "metadata",
            "status",
            "result",
        ]
    finally:
        store.close()


def test_recovery_appends_only_missing_result_after_status_was_written(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    try:
        white, black = make_players(store)
        match = store.matches.create(
            pair_id="pair-1",
            white_id=white.id,
            black_id=black.id,
            origin=MatchOrigin.free(),
        )
        terminal = store.matches.finish(match.id, completed_result(), "fingerprint-1")
        assert terminal is not None
        path = store.matches.transcript_file(match.id)
        assert path is not None
        lines = transcript_lines(store, match.id)
        path.write_text(
            "\n".join(json.dumps(line, ensure_ascii=False) for line in lines[:-1]) + "\n",
            encoding="utf-8",
        )

        assert store.matches.recover_terminal_transcripts() == 1
        repaired = transcript_lines(store, match.id)
        assert [line["kind"] for line in repaired] == ["metadata", "status", "result"]
        assert sum(line["kind"] == "status" for line in repaired) == 1
        assert sum(line["kind"] == "result" for line in repaired) == 1
    finally:
        store.close()


def test_invalidate_transcript_failure_is_recoverable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make_store(tmp_path)
    try:
        white, black = make_players(store)
        match = store.matches.create(
            pair_id="pair-1",
            white_id=white.id,
            black_id=black.id,
            origin=MatchOrigin.free(),
        )
        transcripts = store.matches._transcripts
        original = transcripts.ensure_terminal

        def fail_append(*_args, **_kwargs):
            raise OSError("simulated transcript failure")

        monkeypatch.setattr(transcripts, "ensure_terminal", fail_append)
        with pytest.raises(OSError, match="simulated"):
            store.matches.invalidate(match.id)

        current = store.matches.get(match.id)
        assert current is not None
        assert current.status == "invalid"
        events = store.matches.list_events(match.id)
        assert len(events) == 1
        assert events[0].content == "invalid:infrastructure"
        assert [line["kind"] for line in transcript_lines(store, match.id)] == ["metadata"]

        monkeypatch.setattr(transcripts, "ensure_terminal", original)
        assert store.matches.recover_terminal_transcripts() == 1
        lines = transcript_lines(store, match.id)
        assert [line["kind"] for line in lines] == ["metadata", "status", "result"]
        assert lines[-2]["content"] == "invalid:infrastructure"
        assert lines[-1]["status"] == "invalid"
        assert lines[-1]["reason"] == "infrastructure"
    finally:
        store.close()
