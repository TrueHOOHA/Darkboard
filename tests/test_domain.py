import sqlite3

import pytest

from darkboard.domain import GameKind, MatchPurpose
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


def test_game_kind_is_closed_with_chinese_label_and_safe_parse() -> None:
    assert GameKind.CHESS.value == "chess"
    assert GameKind.CHESS.label == "国际象棋"
    assert GameKind.parse("chess") is GameKind.CHESS
    assert GameKind.parse(GameKind.CHESS) is GameKind.CHESS
    for unsupported in ("go", "xiangqi", "", "unknown"):
        with pytest.raises(ValueError):
            GameKind.parse(unsupported)


def test_match_origin_accepts_legacy_strings_and_validates_combinations() -> None:
    origin = MatchOrigin(
        rating_version_id="v1",
        purpose="calibration",
        batch_id=None,
        game_kind="chess",
    )
    assert origin.purpose is MatchPurpose.CALIBRATION
    assert origin.game_kind is GameKind.CHESS

    with pytest.raises(ValueError):
        MatchOrigin.calibration("v1", game_kind="go")
    with pytest.raises(ValueError):
        MatchOrigin(rating_version_id=None, purpose="candidate", batch_id="b1")


def test_start_calibration_rejects_unsupported_game_kind_before_creating_records(
    tmp_path,
) -> None:
    store = Store(tmp_path / "var")
    try:
        runner = MatchRunner(store, {})
        for game_kind in ("go", "xiangqi", "unknown", ""):
            with pytest.raises(ValueError):
                runner.start_calibration(
                    name=f"bad-{game_kind or 'empty'}",
                    player_ids=["p1", "p2"],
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
        version = store.ratings.create_version(name="v1", player_ids=[white.id, black.id])
        match = store.matches.create(
            pair_id="pair-1",
            white_id=white.id,
            black_id=black.id,
            origin=MatchOrigin.calibration(version.id),
        )
        assert match.game_kind is GameKind.CHESS
        assert match.purpose is MatchPurpose.CALIBRATION

        connection = sqlite3.connect(data_dir / "darkboard.db")
        try:
            connection.execute(
                "UPDATE rating_versions SET game_kind = 'go' WHERE id = ?", (version.id,)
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
                origin=MatchOrigin.calibration(version.id),
            )
        with pytest.raises(ValueError):
            store.matches.create(
                pair_id="pair-3",
                white_id=white.id,
                black_id=black.id,
                origin=MatchOrigin.candidate(version.id, "batch-1"),
            )
        assert len(store.matches.list_all()) == before
    finally:
        store.close()
