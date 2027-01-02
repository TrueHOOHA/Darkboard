import asyncio
import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from darkboard.benchmark import (
    BENCHMARK_SCHEMA_VERSION,
    BenchmarkCatalog,
    BenchmarkError,
    BenchmarkErrorCode,
    BenchmarkService,
    build_benchmark_version,
    verify_replayed_game,
)
from darkboard.demo import ScriptedPlayer
from darkboard.domain import GameKind, MatchPurpose, Outcome, TerminationReason
from darkboard.match import MatchEvent, MatchResult, MatchService, MatchStatus
from darkboard.rating_service import RatingService
from darkboard.storage.records import MatchOrigin, PlayerRecord
from darkboard.store import Store
from darkboard.web import localize_benchmark_error

CHESS_WHITE_MATE = ("e2e4", "f7f6", "d2d4", "g7g5", "d1h5")
CHESS_BLACK_MATE = ("f2f3", "e7e5", "g2g4", "d8h4")

XIANGQI_WHITE_MATE = (
    "b2b6",
    "b7e7",
    "b6e6",
    "f9e8",
    "h2h6",
    "i9i7",
    "h6h9",
)
XIANGQI_BLACK_WIN = (
    "b2b6",
    "h7e7",
    "h2h8",
    "g6g5",
    "b6e6",
    "e7e3",
    "h8e8",
    "c9e7",
    "e8c8",
    "e7c5",
    "c8e8",
    "c5e7",
    "e8c8",
    "e7c5",
    "c8e8",
    "c5e7",
)
GO_PASS_GAME = ("pass", "pass")
GO_SCORING_CALIBRATION_GAME = ("d4", "q16", "pass", "pass")

# Final responses of the side to move that end a match with each forfeit reason.
# An empty script runs out and returns "", which the referee records as a refusal.
_FORFEIT_RESPONSES: dict[str, tuple[str, ...]] = {
    "resignation": ("resign",),
    "illegal_moves": ("not-a-move", "still-not-legal"),
    "timeout": ("wait:1",),
    "refusal": (),
}


def reference_players(prefix: str = "ref") -> list[dict[str, object]]:
    return [
        {
            "id": f"{prefix}-a",
            "display_name": "Reference A",
            "model": "open-model-a:7b-q4",
            "quantization": "Q4_K_M",
            "temperature": 0.0,
            "max_tokens": 2048,
        },
        {
            "id": f"{prefix}-b",
            "display_name": "Reference B",
            "model": "open-model-b:8b-q4",
            "quantization": "Q4_K_M",
            "temperature": 0.0,
            "max_tokens": 2048,
        },
    ]


def calibration_games(ref_a: str = "ref-a", ref_b: str = "ref-b") -> list[dict[str, object]]:
    return [
        {
            "pair_id": "cal-p1",
            "white_id": ref_a,
            "black_id": ref_b,
            "outcome": "white_win",
            "reason": "checkmate",
            "plies": len(CHESS_WHITE_MATE),
            "moves": list(CHESS_WHITE_MATE),
        },
        {
            "pair_id": "cal-p1",
            "white_id": ref_b,
            "black_id": ref_a,
            "outcome": "black_win",
            "reason": "checkmate",
            "plies": len(CHESS_BLACK_MATE),
            "moves": list(CHESS_BLACK_MATE),
        },
    ]


def build_chess_version(
    version_id: str = "chess-open-v1",
    *,
    players: list[dict[str, object]] | None = None,
    games: list[dict[str, object]] | None = None,
):
    return build_benchmark_version(
        id=version_id,
        game_kind="chess",
        reference_players=players or reference_players(),
        calibration_games=games or calibration_games(),
    )


def build_xiangqi_version(version_id: str = "xiangqi-open-v1"):
    return build_benchmark_version(
        id=version_id,
        game_kind="xiangqi",
        reference_players=reference_players(),
        calibration_games=[
            {
                "pair_id": "xq-cal-p1",
                "white_id": "ref-a",
                "black_id": "ref-b",
                "outcome": "white_win",
                "reason": "checkmate",
                "plies": len(XIANGQI_WHITE_MATE),
                "moves": list(XIANGQI_WHITE_MATE),
            },
            {
                "pair_id": "xq-cal-p1",
                "white_id": "ref-b",
                "black_id": "ref-a",
                "outcome": "black_win",
                "reason": "perpetual_check",
                "plies": len(XIANGQI_BLACK_WIN),
                "moves": list(XIANGQI_BLACK_WIN),
            },
        ],
    )


def build_go_version(version_id: str = "go-open-v1"):
    return build_benchmark_version(
        id=version_id,
        game_kind="go",
        reference_players=reference_players(),
        calibration_games=[
            {
                "pair_id": "go-cal-p1",
                "white_id": "ref-a",
                "black_id": "ref-b",
                "outcome": "black_win",
                "reason": "scoring",
                "plies": len(GO_PASS_GAME),
                "moves": list(GO_PASS_GAME),
            },
            {
                "pair_id": "go-cal-p1",
                "white_id": "ref-b",
                "black_id": "ref-a",
                "outcome": "black_win",
                "reason": "scoring",
                "plies": len(GO_SCORING_CALIBRATION_GAME),
                "moves": list(GO_SCORING_CALIBRATION_GAME),
            },
        ],
    )


def benchmark_service() -> BenchmarkService:
    return BenchmarkService(
        BenchmarkCatalog.from_dict(
            {"schema_version": 2, "versions": [build_chess_version().to_dict()]}
        )
    )


def test_verify_replayed_game_uses_go_scoring_reason_and_max_plies() -> None:
    verify_replayed_game(
        "go",
        ("pass", "pass"),
        outcome="black_win",
        reason="scoring",
        plies=2,
    )

    columns = "abcdefghjklmnopqrst"
    stone_moves = [f"{columns[index % 19]}{index // 19 + 1}" for index in range(300)]
    moves = [move for stone in stone_moves for move in ("pass", stone)]
    assert len(moves) == 600
    verify_replayed_game(
        "go",
        moves,
        outcome="draw",
        reason="move_limit",
        plies=600,
    )
    with pytest.raises(BenchmarkError, match="exceeds move limit"):
        verify_replayed_game(
            "go",
            [*moves, "pass"],
            outcome="draw",
            reason="move_limit",
            plies=601,
        )


def test_benchmark_replay_rejects_go_positional_superko_repetition() -> None:
    moves = ("c4", "d4", "e4", "c5", "d3", "e5", "pass", "d6", "d5", "d4")
    with pytest.raises(BenchmarkError, match="illegal move at ply 10"):
        verify_replayed_game(
            "go",
            moves,
            outcome="black_win",
            reason="scoring",
            plies=len(moves),
        )


def test_freeze_reference_pool_anchors_average_at_1500() -> None:
    version = build_chess_version()

    assert version.game_kind.value == "chess"
    assert version.protocol_version == "darkboard-blind-chess-v2"
    assert set(version.frozen_reference_ratings) == {"ref-a", "ref-b"}
    ratings = version.frozen_reference_ratings
    assert sum(ratings.values()) / 2 == pytest.approx(1500.0)
    assert ratings["ref-a"] > ratings["ref-b"]


def test_go_and_xiangqi_versions_build_with_their_current_protocols() -> None:
    xiangqi = build_xiangqi_version()
    go = build_go_version()

    assert xiangqi.protocol_version == "darkboard-blind-xiangqi-v2"
    assert go.protocol_version == "darkboard-blind-go-v2"
    assert sum(xiangqi.frozen_reference_ratings.values()) / 2 == pytest.approx(1500.0)
    assert sum(go.frozen_reference_ratings.values()) / 2 == pytest.approx(1500.0)


def test_frozen_benchmark_round_trips_through_catalog_payload() -> None:
    version = build_chess_version()
    catalog = BenchmarkCatalog.from_dict({"schema_version": 2, "versions": [version.to_dict()]})

    loaded = catalog.get("chess-open-v1")
    assert loaded.id == version.id
    assert loaded.archived is False
    assert version.to_dict()["archived"] is False
    assert loaded.frozen_reference_ratings == version.frozen_reference_ratings
    assert loaded.reference_players == version.reference_players
    assert [game.to_dict() for game in loaded.calibration_games] == [
        game.to_dict() for game in version.calibration_games
    ]


def test_catalog_rejects_tampered_frozen_ratings() -> None:
    payload = build_chess_version().to_dict()
    payload["frozen_reference_ratings"]["ref-a"] += 5.0

    with pytest.raises(BenchmarkError, match="frozen"):
        BenchmarkCatalog.from_dict({"schema_version": 2, "versions": [payload]})


def test_catalog_rejects_reference_pool_not_matching_game_kind_protocol() -> None:
    payload = build_chess_version().to_dict()
    payload["protocol_version"] = "darkboard-blind-xiangqi-v1"

    with pytest.raises(BenchmarkError, match="protocol"):
        BenchmarkCatalog.from_dict({"schema_version": 2, "versions": [payload]})


def test_archived_version_keeps_the_protocol_version_it_was_frozen_under() -> None:
    payload = build_chess_version().to_dict()
    payload["protocol_version"] = "darkboard-blind-chess-v1"

    with pytest.raises(BenchmarkError) as retired:
        BenchmarkCatalog.from_dict({"schema_version": 2, "versions": [payload]})
    assert retired.value.code is BenchmarkErrorCode.PROTOCOL_MISMATCH

    payload["archived"] = True
    catalog = BenchmarkCatalog.from_dict({"schema_version": 2, "versions": [payload]})
    assert catalog.get("chess-open-v1").protocol_version == "darkboard-blind-chess-v1"
    assert catalog.published == ()

    payload["protocol_version"] = "darkboard-blind-go-v1"
    with pytest.raises(BenchmarkError) as foreign:
        BenchmarkCatalog.from_dict({"schema_version": 2, "versions": [payload]})
    assert foreign.value.code is BenchmarkErrorCode.PROTOCOL_MISMATCH


def test_catalog_rejects_illegal_calibration_move() -> None:
    games = calibration_games()
    games[0]["moves"] = ["e2e5", "e7e5"]
    games[0]["plies"] = 2

    with pytest.raises(BenchmarkError):
        build_chess_version(games=games)


def test_catalog_rejects_private_or_unknown_reference_config_fields() -> None:
    players = reference_players()
    players[0]["base_url"] = "http://127.0.0.1:9999/v1"

    with pytest.raises(BenchmarkError, match="base_url"):
        build_chess_version(players=players)


def test_catalog_requires_exactly_two_locked_reference_players() -> None:
    with pytest.raises(BenchmarkError, match="two"):
        build_chess_version(players=reference_players()[:1])


def test_build_benchmark_version_rejects_unreproducible_references() -> None:
    players = reference_players()
    players[0]["quantization"] = "unspecified"
    with pytest.raises(BenchmarkError) as unspecified:
        build_chess_version(players=players)
    assert unspecified.value.code is BenchmarkErrorCode.UNREPRODUCIBLE_REFERENCE

    players = reference_players()
    players[1]["model"] = "cloud/glm-latest"
    with pytest.raises(BenchmarkError) as latest:
        build_chess_version(players=players)
    assert latest.value.code is BenchmarkErrorCode.UNREPRODUCIBLE_REFERENCE

    players = reference_players()
    players[1]["model"] = "cloud/model-LATEST"
    with pytest.raises(BenchmarkError) as latest_upper:
        build_chess_version(players=players)
    assert latest_upper.value.code is BenchmarkErrorCode.UNREPRODUCIBLE_REFERENCE


def test_archived_version_skips_only_reproducibility_checks() -> None:
    payload = build_chess_version().to_dict()
    payload["archived"] = True
    payload["reference_players"][0]["quantization"] = "unspecified"
    payload["reference_players"][1]["model"] = "cloud/glm-latest"
    catalog = BenchmarkCatalog.from_dict({"schema_version": 2, "versions": [payload]})
    version = catalog.get("chess-open-v1")
    assert version.archived is True
    assert catalog.published == ()

    payload["archived"] = "yes"
    with pytest.raises(BenchmarkError, match="boolean"):
        BenchmarkCatalog.from_dict({"schema_version": 2, "versions": [payload]})

    payload["archived"] = True
    payload["frozen_reference_ratings"]["ref-a"] += 5.0
    with pytest.raises(BenchmarkError, match="frozen"):
        BenchmarkCatalog.from_dict({"schema_version": 2, "versions": [payload]})


def test_default_package_catalog_loads_without_errors() -> None:
    catalog = BenchmarkCatalog.load_default()
    assert isinstance(catalog.versions, tuple)


def test_default_package_catalog_is_schema_v2_with_all_sxzq3_versions_archived() -> None:
    data_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "darkboard"
        / "benchmark_data"
        / "benchmarks.json"
    )
    payload = json.loads(data_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == BENCHMARK_SCHEMA_VERSION == 2

    catalog = BenchmarkCatalog.load_default()
    assert [version.id for version in catalog.versions] == [
        "chess-sxzq3-v1",
        "xiangqi-sxzq3-v1",
        "go-sxzq3-v1",
    ]
    assert all(version.archived for version in catalog.versions)
    assert catalog.published == ()
    with pytest.raises(BenchmarkError) as archived:
        catalog.require_published("go-sxzq3-v1")
    assert archived.value.code is BenchmarkErrorCode.ARCHIVED_VERSION
    with pytest.raises(BenchmarkError) as unknown:
        catalog.require_published("missing-version")
    assert unknown.value.code is BenchmarkErrorCode.UNKNOWN_VERSION


def test_archived_versions_keep_loading_with_unspecified_quantization() -> None:
    catalog = BenchmarkCatalog.load_default()
    version = catalog.get("chess-sxzq3-v1")
    assert version.archived is True
    assert all(player.quantization == "unspecified" for player in version.reference_players)
    assert any(player.model.endswith("latest") for player in version.reference_players)


def test_default_package_catalog_contains_official_go_benchmark() -> None:
    catalog = BenchmarkCatalog.load_default()
    version = catalog.get("go-sxzq3-v1")

    assert version.game_kind is GameKind.GO
    assert version.protocol_version == "darkboard-blind-go-v1"
    assert version.archived is True
    assert version.reference_ids == ("deepseek-v4.1-flash", "glm-5.3")
    assert {player.model for player in version.reference_players} == {
        "aliyun/deepseek-v4-flash",
        "cloud/glm-latest",
    }
    assert all(player.temperature == 0.0 for player in version.reference_players)
    assert all(player.max_tokens == 2048 for player in version.reference_players)
    assert sum(version.frozen_reference_ratings.values()) / 2 == pytest.approx(1500.0)
    assert len(version.calibration_games) >= 2
    public = json.dumps(version.to_dict(), ensure_ascii=False)
    for leaked in ("base_url", "api_key", "localhost", "127.0.0.1", "http://", "https://"):
        assert leaked not in public


def test_benchmark_error_codes_drive_localized_messages() -> None:
    archived_catalog = BenchmarkCatalog.from_dict(
        {
            "schema_version": 2,
            "versions": [{**build_chess_version("chess-archived-v1").to_dict(), "archived": True}],
        }
    )
    with pytest.raises(BenchmarkError) as archived_error:
        archived_catalog.require_published("chess-archived-v1")
    assert archived_error.value.code is BenchmarkErrorCode.ARCHIVED_VERSION
    assert (
        localize_benchmark_error(archived_error.value)
        == "该 Public Rating Version 已归档，不能用于基准对局。"
    )
    with pytest.raises(BenchmarkError) as unknown_error:
        archived_catalog.require_published("missing-version")
    assert localize_benchmark_error(unknown_error.value) == "未知的 Public Rating Version。"

    forbidden = BenchmarkError("x", BenchmarkErrorCode.FORBIDDEN_FIELD, subject="api_key")
    assert localize_benchmark_error(forbidden) == "包含禁止或未知字段 api_key。"

    assert BenchmarkError("generic").code is BenchmarkErrorCode.INVALID_DATA
    assert (
        localize_benchmark_error(BenchmarkError("generic")) == "本地配置或基准目录不符合基准规则。"
    )
    assert (
        localize_benchmark_error(BenchmarkError("x", BenchmarkErrorCode.UNREPRODUCIBLE_REFERENCE))
        == "参考模型必须写明量化规格，且不能使用 latest 浮动别名。"
    )
    assert (
        localize_benchmark_error(BenchmarkError("x", BenchmarkErrorCode.CANDIDATE_INVALID))
        == "候选 AI Player 不存在，或同时被用作参考 AI Player。"
    )


def make_player(
    store: Store,
    name: str,
    *,
    model: str = "private-candidate-model",
    base_url: str = "http://secret-local-endpoint:9999/v1",
    script: str = "secret-script-response",
) -> PlayerRecord:
    return store.players.create(
        name=name,
        provider="mock",
        model=model,
        base_url=base_url,
        temperature=0.0,
        max_tokens=2048,
        script=script,
    )


def reference_fixture(store: Store) -> tuple[PlayerRecord, PlayerRecord]:
    ref_a = make_player(
        store,
        "Local Ref A",
        model="open-model-a:7b-q4",
        base_url="http://ref-secret-a:1111/v1",
    )
    ref_b = make_player(
        store,
        "Local Ref B",
        model="open-model-b:8b-q4",
        base_url="http://ref-secret-b:2222/v1",
    )
    return ref_a, ref_b


def record_match(
    store: Store,
    *,
    pair_id: str,
    white_id: str,
    black_id: str,
    moves: tuple[str, ...],
    outcome: str,
    reason: str,
    game_kind: GameKind = GameKind.CHESS,
    origin: MatchOrigin | None = None,
    white_responses: Sequence[str] | None = None,
    black_responses: Sequence[str] | None = None,
) -> str:
    """Play one match with the real referee and store its complete event stream."""
    resolved_origin = origin if origin is not None else MatchOrigin.free(game_kind)
    match = store.matches.create(
        pair_id=pair_id,
        white_id=white_id,
        black_id=black_id,
        origin=resolved_origin,
    )
    explicit = white_responses is not None or black_responses is not None
    if white_responses is None:
        white_responses = [move for index, move in enumerate(moves) if index % 2 == 0]
    if black_responses is None:
        black_responses = [move for index, move in enumerate(moves) if index % 2 == 1]
    if reason in _FORFEIT_RESPONSES and not explicit:
        loser = "white" if len(moves) % 2 == 0 else "black"
        final = list(_FORFEIT_RESPONSES[reason])
        if loser == "white":
            white_responses = [*white_responses, *final]
        else:
            black_responses = [*black_responses, *final]
    result = asyncio.run(
        MatchService(
            white=ScriptedPlayer("\n".join(white_responses)),
            black=ScriptedPlayer("\n".join(black_responses)),
            game_kind=game_kind,
            timeout_seconds=0.01 if reason == "timeout" else 120,
        ).run()
    )
    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is not None and result.outcome.value == outcome
    assert result.reason.value == reason
    assert result.plies == len(moves)
    for event in result.events:
        if event.kind != "status":
            store.matches.append_event(match.id, event)
    store.matches.finish(match.id, result, f"fingerprint-{match.id}")
    return match.id


def record_raw_match(
    store: Store,
    *,
    pair_id: str,
    white_id: str,
    black_id: str,
    events: Sequence[MatchEvent],
    outcome: str,
    reason: str,
    origin: MatchOrigin | None = None,
) -> str:
    """Store a hand-written event stream the referee would not produce."""
    resolved_origin = origin if origin is not None else MatchOrigin.free(GameKind.CHESS)
    match = store.matches.create(
        pair_id=pair_id,
        white_id=white_id,
        black_id=black_id,
        origin=resolved_origin,
    )
    for event in events:
        store.matches.append_event(match.id, event)
    result = MatchResult(
        status=MatchStatus.COMPLETED,
        outcome=Outcome(outcome),
        reason=TerminationReason(reason),
        plies=sum(1 for event in events if event.kind == "move"),
        events=tuple(events),
        white_dialogue=(),
        black_dialogue=(),
    )
    store.matches.finish(match.id, result, f"fingerprint-{match.id}")
    return match.id


def record_pair(
    store: Store,
    *,
    pair_id: str,
    candidate_id: str,
    reference_id: str,
    candidate_white_moves: tuple[str, ...],
    candidate_white_outcome: str,
    candidate_white_reason: str,
    candidate_black_moves: tuple[str, ...],
    candidate_black_outcome: str,
    candidate_black_reason: str,
    game_kind: GameKind = GameKind.CHESS,
    origin: MatchOrigin | None = None,
) -> None:
    record_match(
        store,
        pair_id=pair_id,
        white_id=candidate_id,
        black_id=reference_id,
        moves=candidate_white_moves,
        outcome=candidate_white_outcome,
        reason=candidate_white_reason,
        game_kind=game_kind,
        origin=origin,
    )
    record_match(
        store,
        pair_id=pair_id,
        white_id=reference_id,
        black_id=candidate_id,
        moves=candidate_black_moves,
        outcome=candidate_black_outcome,
        reason=candidate_black_reason,
        game_kind=game_kind,
        origin=origin,
    )


def calibrated_version(
    store: Store,
    ref_a: PlayerRecord,
    ref_b: PlayerRecord,
    *,
    name: str = "cal",
) -> str:
    """Create one finalized local rating version from a single calibration pair."""
    version = store.ratings.create_version(
        name=name, player_ids=[ref_a.id, ref_b.id], game_kind=GameKind.CHESS
    )
    record_pair(
        store,
        pair_id="cal-p1",
        candidate_id=ref_a.id,
        reference_id=ref_b.id,
        candidate_white_moves=CHESS_WHITE_MATE,
        candidate_white_outcome="white_win",
        candidate_white_reason="checkmate",
        candidate_black_moves=CHESS_BLACK_MATE,
        candidate_black_outcome="black_win",
        candidate_black_reason="checkmate",
        origin=MatchOrigin.calibration(version.id, game_kind=GameKind.CHESS),
    )
    RatingService(store).finalize_calibration(
        version.id, store.matches.for_version(version.id, MatchPurpose.CALIBRATION)
    )
    return version.id


def freeze(
    store: Store,
    ref_a: PlayerRecord,
    ref_b: PlayerRecord,
    rating_version_id: str,
    *,
    version_id: str = "chess-open-v1",
):
    return benchmark_service().freeze_benchmark_from_store(
        store,
        version_id=version_id,
        game_kind="chess",
        reference_players=reference_players(),
        reference_player_ids={"ref-a": ref_a.id, "ref-b": ref_b.id},
        rating_version_id=rating_version_id,
    )


def test_local_reference_version_is_seeded_with_frozen_ratings(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        service = benchmark_service()
        bindings = {"ref-a": ref_a.id, "ref-b": ref_b.id}
        local_version = service.ensure_local_reference_version(
            store,
            public_rating_version_id="chess-open-v1",
            reference_player_ids=bindings,
        )

        assert local_version.name.startswith("benchmark:chess-open-v1:")
        assert local_version.status == "ready"
        frozen = build_chess_version().frozen_reference_ratings
        assert store.ratings.reference_rating_map(local_version.id) == pytest.approx(
            {ref_a.id: frozen["ref-a"], ref_b.id: frozen["ref-b"]}
        )

        again = service.ensure_local_reference_version(
            store,
            public_rating_version_id="chess-open-v1",
            reference_player_ids=bindings,
        )
        assert again.id == local_version.id
        assert len(store.ratings.list_versions()) == 1
    finally:
        store.close()


def test_local_reference_version_rejects_invalid_bindings(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        wrong_ref = make_player(store, "Wrong Ref A", model="some-other-model")
        service = benchmark_service()

        with pytest.raises(BenchmarkError) as mismatch:
            service.ensure_local_reference_version(
                store,
                public_rating_version_id="chess-open-v1",
                reference_player_ids={"ref-a": wrong_ref.id, "ref-b": ref_b.id},
            )
        assert mismatch.value.code is BenchmarkErrorCode.REFERENCE_CONFIG_MISMATCH

        with pytest.raises(BenchmarkError) as incomplete:
            service.ensure_local_reference_version(
                store,
                public_rating_version_id="chess-open-v1",
                reference_player_ids={"ref-a": ref_a.id},
            )
        assert incomplete.value.code is BenchmarkErrorCode.REFERENCE_BINDING

        with pytest.raises(BenchmarkError) as missing:
            service.ensure_local_reference_version(
                store,
                public_rating_version_id="chess-open-v1",
                reference_player_ids={"ref-a": "no-such-player", "ref-b": ref_b.id},
            )
        assert missing.value.code is BenchmarkErrorCode.REFERENCE_BINDING

        archived_service = BenchmarkService(
            BenchmarkCatalog.from_dict(
                {
                    "schema_version": 2,
                    "versions": [
                        {**build_chess_version("chess-archived-v1").to_dict(), "archived": True}
                    ],
                }
            )
        )
        with pytest.raises(BenchmarkError) as archived:
            archived_service.ensure_local_reference_version(
                store,
                public_rating_version_id="chess-archived-v1",
                reference_player_ids={"ref-a": ref_a.id, "ref-b": ref_b.id},
            )
        assert archived.value.code is BenchmarkErrorCode.ARCHIVED_VERSION
        assert store.ratings.list_versions() == []
    finally:
        store.close()


def test_freeze_benchmark_from_local_calibration_paired_match(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        rating_version_id = calibrated_version(store, ref_a, ref_b)

        frozen = freeze(store, ref_a, ref_b, rating_version_id)

        assert frozen.frozen_reference_ratings == pytest.approx(
            build_chess_version().frozen_reference_ratings
        )
        catalog = BenchmarkCatalog([frozen])
        assert catalog.get("chess-open-v1").id == "chess-open-v1"
    finally:
        store.close()


def test_freeze_benchmark_only_accepts_calibration_matches_of_the_named_version(
    tmp_path,
) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        other = make_player(store, "Unrelated")
        rating_version_id = calibrated_version(store, ref_a, ref_b)

        # A free pair between the same two references, with the opposite results.
        record_pair(
            store,
            pair_id="free-p1",
            candidate_id=ref_b.id,
            reference_id=ref_a.id,
            candidate_white_moves=CHESS_BLACK_MATE,
            candidate_white_outcome="black_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_WHITE_MATE,
            candidate_black_outcome="white_win",
            candidate_black_reason="checkmate",
        )
        # A candidate pair stored under the same rating version.
        record_pair(
            store,
            pair_id="cand-p1",
            candidate_id=other.id,
            reference_id=ref_a.id,
            candidate_white_moves=CHESS_WHITE_MATE,
            candidate_white_outcome="white_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_BLACK_MATE,
            candidate_black_outcome="black_win",
            candidate_black_reason="checkmate",
            origin=MatchOrigin.candidate(rating_version_id, "batch-1", game_kind=GameKind.CHESS),
        )
        # A candidate pair between the two bound references, under the same version.
        record_pair(
            store,
            pair_id="cand-p2",
            candidate_id=ref_b.id,
            reference_id=ref_a.id,
            candidate_white_moves=CHESS_BLACK_MATE,
            candidate_white_outcome="black_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_WHITE_MATE,
            candidate_black_outcome="white_win",
            candidate_black_reason="checkmate",
            origin=MatchOrigin.candidate(rating_version_id, "batch-2", game_kind=GameKind.CHESS),
        )

        frozen = freeze(store, ref_a, ref_b, rating_version_id)

        assert [game.pair_id for game in frozen.calibration_games] == ["cal-p1", "cal-p1"]
        assert frozen.frozen_reference_ratings == pytest.approx(
            build_chess_version().frozen_reference_ratings
        )
    finally:
        store.close()


def test_freeze_benchmark_rejects_unusable_calibration_versions(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        other = make_player(store, "Other Member")
        calibrated_version(store, ref_a, ref_b)

        with pytest.raises(BenchmarkError, match="does not exist"):
            freeze(store, ref_a, ref_b, "no-such-version")

        go_version = store.ratings.create_version(
            name="go-cal", player_ids=[ref_a.id, ref_b.id], game_kind=GameKind.GO
        )
        with pytest.raises(BenchmarkError) as wrong_kind:
            freeze(store, ref_a, ref_b, go_version.id)
        assert wrong_kind.value.code is BenchmarkErrorCode.GAME_KIND_MISMATCH

        pending = store.ratings.create_version(
            name="pending", player_ids=[ref_a.id, ref_b.id], game_kind=GameKind.CHESS
        )
        with pytest.raises(BenchmarkError, match="not finalized"):
            freeze(store, ref_a, ref_b, pending.id)

        foreign = store.ratings.create_version(
            name="foreign", player_ids=[ref_a.id, other.id], game_kind=GameKind.CHESS
        )
        RatingService(store).finalize_calibration(foreign.id, [])
        with pytest.raises(BenchmarkError) as members:
            freeze(store, ref_a, ref_b, foreign.id)
        assert members.value.code is BenchmarkErrorCode.REFERENCE_BINDING
    finally:
        store.close()


def test_freeze_benchmark_accepts_forfeits_backed_by_referee_events(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        version = store.ratings.create_version(
            name="cal", player_ids=[ref_a.id, ref_b.id], game_kind=GameKind.CHESS
        )
        origin = MatchOrigin.calibration(version.id, game_kind=GameKind.CHESS)
        # The side to move at ply 0 is white, so white forfeits both games.
        record_pair(
            store,
            pair_id="cal-p1",
            candidate_id=ref_a.id,
            reference_id=ref_b.id,
            candidate_white_moves=(),
            candidate_white_outcome="black_win",
            candidate_white_reason="illegal_moves",
            candidate_black_moves=(),
            candidate_black_outcome="black_win",
            candidate_black_reason="resignation",
            origin=origin,
        )
        RatingService(store).finalize_calibration(
            version.id, store.matches.for_version(version.id, MatchPurpose.CALIBRATION)
        )

        frozen = freeze(store, ref_a, ref_b, version.id)

        assert sorted(game.reason for game in frozen.calibration_games) == [
            "illegal_moves",
            "resignation",
        ]
        assert frozen.frozen_reference_ratings == pytest.approx({"ref-a": 1500.0, "ref-b": 1500.0})
    finally:
        store.close()


def test_freeze_benchmark_accepts_forfeits_after_an_illegal_retry(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        version = store.ratings.create_version(
            name="cal", player_ids=[ref_a.id, ref_b.id], game_kind=GameKind.CHESS
        )
        origin = MatchOrigin.calibration(version.id, game_kind=GameKind.CHESS)
        # The forfeiting side gives one illegal response and resigns on its retry.
        record_match(
            store,
            pair_id="cal-p1",
            white_id=ref_a.id,
            black_id=ref_b.id,
            moves=(),
            outcome="black_win",
            reason="resignation",
            origin=origin,
            white_responses=["e2e5", "resign"],
        )
        # An illegal retry in an earlier turn, then the other side resigns.
        record_match(
            store,
            pair_id="cal-p1",
            white_id=ref_b.id,
            black_id=ref_a.id,
            moves=("e2e4",),
            outcome="white_win",
            reason="resignation",
            origin=origin,
            white_responses=["e2e5", "e2e4"],
            black_responses=["resign"],
        )
        RatingService(store).finalize_calibration(
            version.id, store.matches.for_version(version.id, MatchPurpose.CALIBRATION)
        )

        frozen = freeze(store, ref_a, ref_b, version.id)

        assert [game.reason for game in frozen.calibration_games] == [
            "resignation",
            "resignation",
        ]
        assert frozen.frozen_reference_ratings["ref-b"] > frozen.frozen_reference_ratings["ref-a"]
    finally:
        store.close()


def test_freeze_benchmark_rejects_forfeits_without_matching_referee_events(
    tmp_path,
) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        version = store.ratings.create_version(
            name="cal", player_ids=[ref_a.id, ref_b.id], game_kind=GameKind.CHESS
        )
        origin = MatchOrigin.calibration(version.id, game_kind=GameKind.CHESS)
        # Both games claim a timeout, but the recorded events show a resignation.
        for white_id, black_id in ((ref_a.id, ref_b.id), (ref_b.id, ref_a.id)):
            record_raw_match(
                store,
                pair_id="cal-p1",
                white_id=white_id,
                black_id=black_id,
                events=(
                    MatchEvent(
                        sequence=1,
                        kind="resignation",
                        actor="white",
                        content="resign",
                    ),
                ),
                outcome="black_win",
                reason="timeout",
                origin=origin,
            )
        RatingService(store).finalize_calibration(
            version.id, store.matches.for_version(version.id, MatchPurpose.CALIBRATION)
        )

        with pytest.raises(BenchmarkError, match="do not back its result"):
            freeze(store, ref_a, ref_b, version.id)
    finally:
        store.close()


def test_freeze_benchmark_rejects_calibration_without_a_transcript(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        rating_version_id = calibrated_version(store, ref_a, ref_b)
        matches = store.matches.for_version(rating_version_id, MatchPurpose.CALIBRATION)
        path = store.matches.transcript_file(matches[0].id)
        assert path is not None
        path.unlink()

        with pytest.raises(BenchmarkError, match="has no transcript"):
            freeze(store, ref_a, ref_b, rating_version_id)
    finally:
        store.close()


def test_freeze_benchmark_requires_a_completed_calibration_pair(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        version = store.ratings.create_version(
            name="cal", player_ids=[ref_a.id, ref_b.id], game_kind=GameKind.CHESS
        )
        RatingService(store).finalize_calibration(version.id, [])

        with pytest.raises(BenchmarkError) as error:
            freeze(store, ref_a, ref_b, version.id)
        assert error.value.code is BenchmarkErrorCode.NO_BENCHMARK_GAMES
    finally:
        store.close()


def test_freeze_benchmark_rejects_two_references_bound_to_one_local_player(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        rating_version_id = calibrated_version(store, ref_a, ref_b)

        with pytest.raises(BenchmarkError) as error:
            benchmark_service().freeze_benchmark_from_store(
                store,
                version_id="chess-open-v1",
                game_kind="chess",
                reference_players=reference_players(),
                reference_player_ids={"ref-a": ref_a.id, "ref-b": ref_a.id},
                rating_version_id=rating_version_id,
            )
        assert error.value.code is BenchmarkErrorCode.REFERENCE_BINDING
    finally:
        store.close()


def test_freeze_benchmark_rejects_calibration_played_under_a_retired_protocol(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        rating_version_id = calibrated_version(store, ref_a, ref_b)
        matches = store.matches.for_version(rating_version_id, MatchPurpose.CALIBRATION)
        assert len(matches) == 2
        path = store.matches.transcript_file(matches[0].id)
        assert path is not None
        path.write_text(
            path.read_text(encoding="utf-8").replace(
                "darkboard-blind-chess-v2", "darkboard-blind-chess-v1", 1
            ),
            encoding="utf-8",
        )

        with pytest.raises(BenchmarkError, match="current protocol version"):
            freeze(store, ref_a, ref_b, rating_version_id)
    finally:
        store.close()


def test_freeze_benchmark_rejects_ratings_that_differ_from_local_calibration(
    tmp_path,
) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        version = store.ratings.create_version(
            name="cal", player_ids=[ref_a.id, ref_b.id], game_kind=GameKind.CHESS
        )
        origin = MatchOrigin.calibration(version.id, game_kind=GameKind.CHESS)
        record_pair(
            store,
            pair_id="cal-p1",
            candidate_id=ref_a.id,
            reference_id=ref_b.id,
            candidate_white_moves=CHESS_WHITE_MATE,
            candidate_white_outcome="white_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_BLACK_MATE,
            candidate_black_outcome="black_win",
            candidate_black_reason="checkmate",
            origin=origin,
        )
        # A single completed game whose partner never completed: the local
        # calibration counts it, a frozen version built from complete pairs
        # would not.
        record_match(
            store,
            pair_id="cal-p2",
            white_id=ref_a.id,
            black_id=ref_b.id,
            moves=CHESS_WHITE_MATE,
            outcome="white_win",
            reason="checkmate",
            origin=origin,
        )
        RatingService(store).finalize_calibration(
            version.id, store.matches.for_version(version.id, MatchPurpose.CALIBRATION)
        )

        with pytest.raises(BenchmarkError, match="local calibration ratings"):
            freeze(store, ref_a, ref_b, version.id)
    finally:
        store.close()
