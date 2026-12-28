import sqlite3

import pytest

from darkboard.domain import GameKind, MatchPurpose, Outcome, TerminationReason
from darkboard.match import MatchResult, MatchStatus
from darkboard.rating import RatingEstimate
from darkboard.rating_lifecycle import RatingLifecycle
from darkboard.runner import MatchRunner
from darkboard.storage.records import MatchOrigin
from darkboard.store import Store


def create_player(store: Store, name: str):
    return store.players.create(
        name=name,
        provider="mock",
        model="scripted-v1",
        base_url="https://api.openai.com/v1",
        temperature=0.0,
        max_tokens=256,
        script="resign",
    )


def test_game_kind_is_closed_with_safe_parse() -> None:
    assert GameKind.CHESS.value == "chess"
    assert GameKind.XIANGQI.value == "xiangqi"
    assert GameKind.GO.value == "go"
    assert GameKind.parse("chess") is GameKind.CHESS
    assert GameKind.parse("xiangqi") is GameKind.XIANGQI
    assert GameKind.parse("go") is GameKind.GO
    assert GameKind.parse(GameKind.XIANGQI) is GameKind.XIANGQI
    for unsupported in ("weiqi", "", "unknown"):
        with pytest.raises(ValueError):
            GameKind.parse(unsupported)


def test_match_origin_accepts_legacy_strings_and_validates_combinations() -> None:
    origin = MatchOrigin(
        rating_version_id="v1",
        purpose="calibration",
        batch_id=None,
        game_kind="xiangqi",
    )
    assert origin.purpose is MatchPurpose.CALIBRATION
    assert origin.game_kind is GameKind.XIANGQI

    with pytest.raises(ValueError):
        MatchOrigin.calibration("v1", game_kind="weiqi")
    with pytest.raises(ValueError):
        MatchOrigin(rating_version_id=None, purpose="candidate", batch_id="b1")


def test_start_calibration_rejects_unsupported_game_kind_before_creating_records(
    tmp_path,
) -> None:
    store = Store(tmp_path / "var")
    try:
        white = create_player(store, "White")
        black = create_player(store, "Black")
        runner = MatchRunner(store, {})
        for game_kind in ("weiqi", "unknown", ""):
            with pytest.raises(ValueError):
                runner.start_calibration(
                    name=f"bad-{game_kind or 'empty'}",
                    player_ids=[white.id, black.id],
                    game_kind=game_kind,
                )
        assert store.ratings.list_versions() == []
        assert store.matches.list_all() == []
    finally:
        store.close()


def test_match_store_checks_version_game_kind_for_calibration_and_candidate(
    tmp_path,
) -> None:
    data_dir = tmp_path / "var"
    store = Store(data_dir)
    try:
        white = create_player(store, "White")
        black = create_player(store, "Black")
        version = store.ratings.create_version(
            name="v1", player_ids=[white.id, black.id], game_kind="xiangqi"
        )
        match = store.matches.create(
            pair_id="pair-1",
            white_id=white.id,
            black_id=black.id,
            origin=MatchOrigin.calibration(version.id, game_kind=version.game_kind),
        )
        assert match.game_kind is GameKind.XIANGQI
        assert match.purpose is MatchPurpose.CALIBRATION

        connection = sqlite3.connect(data_dir / "darkboard.db")
        try:
            connection.execute(
                "UPDATE rating_versions SET game_kind = 'chess' WHERE id = ?",
                (version.id,),
            )
            connection.commit()
        finally:
            connection.close()

        before = len(store.matches.list_all())
        with pytest.raises(ValueError):
            store.matches.create(
                pair_id="pair-2",
                white_id=white.id,
                black_id=black.id,
                origin=MatchOrigin.calibration(version.id, game_kind="xiangqi"),
            )
        with pytest.raises(ValueError):
            store.matches.create(
                pair_id="pair-3",
                white_id=white.id,
                black_id=black.id,
                origin=MatchOrigin.candidate(version.id, "batch-1", game_kind="xiangqi"),
            )
        assert len(store.matches.list_all()) == before
    finally:
        store.close()


def test_rating_version_names_are_namespaced_by_game_kind(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        white = create_player(store, "White")
        black = create_player(store, "Black")
        chess_version = store.ratings.create_version(
            name="v1", player_ids=[white.id, black.id], game_kind="chess"
        )
        xiangqi_version = store.ratings.create_version(
            name="v1", player_ids=[white.id, black.id], game_kind="xiangqi"
        )
        assert chess_version.game_kind is GameKind.CHESS
        assert xiangqi_version.game_kind is GameKind.XIANGQI
        assert chess_version.id != xiangqi_version.id
        with pytest.raises(sqlite3.IntegrityError):
            store.ratings.create_version(
                name="v1", player_ids=[white.id, black.id], game_kind="chess"
            )
    finally:
        store.close()


def test_legacy_global_version_name_uniqueness_migrates_to_per_kind(tmp_path) -> None:
    data_dir = tmp_path / "var"
    data_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(data_dir / "darkboard.db")
    try:
        connection.executescript(
            """
            CREATE TABLE players (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                base_url TEXT NOT NULL,
                temperature REAL,
                max_tokens INTEGER NOT NULL,
                script TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE rating_versions (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                finalized_at TEXT
            );
            CREATE TABLE rating_version_members (
                rating_version_id TEXT NOT NULL,
                player_id TEXT NOT NULL,
                PRIMARY KEY (rating_version_id, player_id),
                FOREIGN KEY (rating_version_id) REFERENCES rating_versions(id),
                FOREIGN KEY (player_id) REFERENCES players(id)
            );
            CREATE TABLE reference_ratings (
                rating_version_id TEXT NOT NULL,
                player_id TEXT NOT NULL,
                rating REAL,
                ci_low REAL,
                ci_high REAL,
                effective_games INTEGER NOT NULL,
                duplicate_games INTEGER NOT NULL,
                PRIMARY KEY (rating_version_id, player_id)
            );
            CREATE TABLE evaluation_batches (
                id TEXT PRIMARY KEY,
                rating_version_id TEXT NOT NULL,
                candidate_id TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                completed_at TEXT,
                FOREIGN KEY (rating_version_id) REFERENCES rating_versions(id),
                FOREIGN KEY (candidate_id) REFERENCES players(id)
            );
            CREATE TABLE candidate_ratings (
                rating_version_id TEXT NOT NULL,
                player_id TEXT NOT NULL,
                rating REAL,
                ci_low REAL,
                ci_high REAL,
                effective_games INTEGER NOT NULL,
                duplicate_games INTEGER NOT NULL,
                PRIMARY KEY (rating_version_id, player_id)
            );
            """
        )
        for player_id, name in (("p1", "Legacy One"), ("p2", "Legacy Two")):
            connection.execute(
                """
                INSERT INTO players (
                    id, name, provider, model, base_url, temperature,
                    max_tokens, script, created_at
                ) VALUES (?, ?, 'mock', 'scripted-v1', 'https://api.openai.com/v1',
                          0.0, 256, 'resign', '2026-01-01T00:00:00+00:00')
                """,
                (player_id, name),
            )
        connection.execute(
            """
            INSERT INTO rating_versions (id, name, status, created_at, finalized_at)
            VALUES ('legacy-v1', 'v1', 'ready',
                    '2026-01-01T00:00:00+00:00', '2026-01-01T00:01:00+00:00')
            """
        )
        connection.executemany(
            "INSERT INTO rating_version_members (rating_version_id, player_id) VALUES (?, ?)",
            [("legacy-v1", "p1"), ("legacy-v1", "p2")],
        )
        connection.execute(
            """
            INSERT INTO reference_ratings (
                rating_version_id, player_id, rating, ci_low, ci_high,
                effective_games, duplicate_games
            ) VALUES ('legacy-v1', 'p1', 1510.0, 1490.0, 1530.0, 2, 0)
            """
        )
        connection.execute(
            """
            INSERT INTO evaluation_batches (
                id, rating_version_id, candidate_id, status, created_at, completed_at
            ) VALUES (
                'legacy-batch', 'legacy-v1', 'p2', 'completed',
                '2026-01-01T00:00:00+00:00', '2026-01-01T00:02:00+00:00'
            )
            """
        )
        connection.execute(
            """
            INSERT INTO candidate_ratings (
                rating_version_id, player_id, rating, ci_low, ci_high,
                effective_games, duplicate_games
            ) VALUES ('legacy-v1', 'p2', 1520.0, 1500.0, 1540.0, 3, 0)
            """
        )
        connection.commit()
    finally:
        connection.close()

    store = Store(data_dir)
    try:
        legacy = store.ratings.get_version("legacy-v1")
        assert legacy is not None
        assert legacy.name == "v1"
        assert legacy.game_kind is GameKind.CHESS
        assert legacy.status == "ready"
        assert store.ratings.reference_rating_map("legacy-v1") == {"p1": 1510.0}
        member_ids = {member.id for member in store.ratings.reference_members("legacy-v1")}
        assert member_ids == {"p1", "p2"}
        same_name = store.ratings.create_version(
            name="v1", player_ids=["p1", "p2"], game_kind="xiangqi"
        )
        assert same_name.game_kind is GameKind.XIANGQI
        assert store.ratings.get_batch("legacy-batch") is not None
    finally:
        store.close()

    connection = sqlite3.connect(data_dir / "darkboard.db")
    try:
        candidate_row = connection.execute(
            "SELECT rating, effective_games FROM candidate_ratings "
            "WHERE rating_version_id = 'legacy-v1' AND player_id = 'p2'"
        ).fetchone()
        assert candidate_row == (1520.0, 3)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


def test_startup_does_not_rewrite_historical_transcripts(tmp_path) -> None:
    data_dir = tmp_path / "var"
    transcripts = data_dir / "transcripts"
    transcripts.mkdir(parents=True)
    historical = transcripts / "legacy-match.jsonl"
    original = (
        '{"kind":"metadata","protocol_version":"darkboard-blind-chess-v1"}\n'
        '{"kind":"result","status":"completed"}\n'
    )
    historical.write_text(original, encoding="utf-8")

    store = Store(data_dir)
    store.close()

    assert historical.read_text(encoding="utf-8") == original


def test_rating_service_rejects_match_with_mismatched_game_kind(tmp_path) -> None:
    data_dir = tmp_path / "var"
    store = Store(data_dir)
    try:
        first = create_player(store, "First")
        second = create_player(store, "Second")
        version = store.ratings.create_version(
            name="xq-v1", player_ids=[first.id, second.id], game_kind="xiangqi"
        )
        connection = sqlite3.connect(data_dir / "darkboard.db")
        try:
            connection.execute(
                """
                INSERT INTO matches (
                    id, pair_id, white_id, black_id, status, outcome, reason, plies,
                    created_at, finished_at, fingerprint, duplicate_of,
                    rating_version_id, purpose, batch_id, game_kind
                ) VALUES (
                    'mismatched-match', 'pair', ?, ?, 'completed', 'white_win',
                    'resignation', 0, '2026-01-01T00:00:00+00:00',
                    '2026-01-01T00:01:00+00:00', 'fp', NULL, ?, 'calibration',
                    NULL, 'chess'
                )
                """,
                (first.id, second.id, version.id),
            )
            connection.commit()
        finally:
            connection.close()

        with pytest.raises(ValueError, match="game kind"):
            RatingLifecycle(store).recover_pending()
        current = store.ratings.get_version(version.id)
        assert current is not None
        assert current.status == "calibrating"
    finally:
        store.close()


def finish_match(store: Store, match_id: str, fingerprint: str) -> None:
    store.matches.finish(
        match_id,
        MatchResult(
            status=MatchStatus.COMPLETED,
            outcome=Outcome.WHITE_WIN,
            reason=TerminationReason.RESIGNATION,
            plies=0,
            events=(),
            white_dialogue=(),
            black_dialogue=(),
        ),
        fingerprint,
    )


def finish_test_match(
    store: Store,
    *,
    pair_id: str,
    white_id: str,
    black_id: str,
    origin: MatchOrigin,
    fingerprint: str,
):
    match = store.matches.create(
        pair_id=pair_id,
        white_id=white_id,
        black_id=black_id,
        origin=origin,
    )
    finish_match(store, match.id, fingerprint)
    return match


def test_rating_lifecycle_recovers_interrupted_calibration_without_counting_invalid_match(
    tmp_path,
) -> None:
    store = Store(tmp_path / "var")
    try:
        white = create_player(store, "White")
        black = create_player(store, "Black")
        version = store.ratings.create_version(
            name="v1", player_ids=[white.id, black.id], game_kind="chess"
        )
        origin = MatchOrigin.calibration(version.id)
        finish_test_match(
            store,
            pair_id="pair-finished",
            white_id=white.id,
            black_id=black.id,
            origin=origin,
            fingerprint="finished",
        )
        store.matches.create(
            pair_id="pair-interrupted",
            white_id=black.id,
            black_id=white.id,
            origin=origin,
        )
        lifecycle = RatingLifecycle(store)

        lifecycle.recover_pending()
        current = store.ratings.get_version(version.id)
        assert current is not None
        assert current.status == "calibrating"

        store.matches.invalidate_interrupted()
        lifecycle.recover_pending()
        current = store.ratings.get_version(version.id)
        assert current is not None
        assert current.status == "ready"
        assert set(store.ratings.reference_rating_map(version.id)) == {white.id, black.id}
        entries = store.ratings.leaderboard(version.id)
        assert all(entry.effective_games == 1 for entry in entries)
    finally:
        store.close()


def test_rating_lifecycle_finalizes_candidate_evidence_scope_within_version(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a = create_player(store, "Ref A")
        ref_b = create_player(store, "Ref B")
        candidate = create_player(store, "Candidate")
        version = store.ratings.create_version(
            name="v1", player_ids=[ref_a.id, ref_b.id], game_kind="chess"
        )
        store.ratings.save_reference_ratings(
            version.id,
            {
                ref_a.id: RatingEstimate(ref_a.id, 1510.0, 1490.0, 1530.0, 4, 0),
                ref_b.id: RatingEstimate(ref_b.id, 1490.0, 1470.0, 1510.0, 4, 0),
            },
        )
        baseline = store.ratings.leaderboard(version.id)
        assert all(entry.rating is not None for entry in baseline)
        lifecycle = RatingLifecycle(store)

        first_batch = store.ratings.create_batch(
            rating_version_id=version.id, candidate_id=candidate.id
        )
        first_match = finish_test_match(
            store,
            pair_id="pair-1",
            white_id=candidate.id,
            black_id=ref_a.id,
            origin=MatchOrigin.candidate(version.id, first_batch.id),
            fingerprint="candidate-1",
        )
        lifecycle.match_settled(first_match)
        completed_first = store.ratings.get_batch(first_batch.id)
        assert completed_first is not None
        assert completed_first.status == "completed"
        candidate_entry = next(
            entry
            for entry in store.ratings.leaderboard(version.id)
            if entry.player_id == candidate.id
        )
        assert candidate_entry.effective_games == 1

        second_batch = store.ratings.create_batch(
            rating_version_id=version.id, candidate_id=candidate.id
        )
        second_match_a = finish_test_match(
            store,
            pair_id="pair-2",
            white_id=candidate.id,
            black_id=ref_a.id,
            origin=MatchOrigin.candidate(version.id, second_batch.id),
            fingerprint="candidate-2a",
        )
        second_running = store.matches.create(
            pair_id="pair-2",
            white_id=ref_b.id,
            black_id=candidate.id,
            origin=MatchOrigin.candidate(version.id, second_batch.id),
        )
        lifecycle.match_settled(second_match_a)
        still_running = store.ratings.get_batch(second_batch.id)
        assert still_running is not None
        assert still_running.status == "running"

        finish_match(store, second_running.id, "candidate-2b")
        lifecycle.match_settled(second_running)
        completed_second = store.ratings.get_batch(second_batch.id)
        assert completed_second is not None
        assert completed_second.status == "completed"
        candidate_entry = next(
            entry
            for entry in store.ratings.leaderboard(version.id)
            if entry.player_id == candidate.id
        )
        assert candidate_entry.effective_games == 3
    finally:
        store.close()


def test_evaluation_rejects_candidate_that_is_a_reference_member(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        white = create_player(store, "White")
        black = create_player(store, "Black")
        version = store.ratings.create_version(
            name="v1", player_ids=[white.id, black.id], game_kind="xiangqi"
        )
        from darkboard.rating import RatingEstimate

        store.ratings.save_reference_ratings(
            version.id,
            {
                white.id: RatingEstimate(
                    player_id=white.id,
                    rating=1510.0,
                    ci_low=1500.0,
                    ci_high=1520.0,
                    effective_games=2,
                    duplicate_games=0,
                ),
                black.id: RatingEstimate(
                    player_id=black.id,
                    rating=1490.0,
                    ci_low=1480.0,
                    ci_high=1500.0,
                    effective_games=2,
                    duplicate_games=0,
                ),
            },
        )
        runner = MatchRunner(store, {})
        with pytest.raises(ValueError, match="reference member"):
            runner.start_evaluation(
                rating_version_id=version.id,
                candidate_id=white.id,
                pairs_per_reference=1,
            )
        assert store.matches.list_all() == []
    finally:
        store.close()
