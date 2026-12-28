import json

import pytest

from darkboard.community import (
    CommunityCatalog,
    CommunityError,
    CommunityErrorCode,
    CommunityService,
    build_benchmark_version,
    game_fingerprint,
    verify_replayed_game,
)
from darkboard.domain import GameKind, Outcome, TerminationReason
from darkboard.match import MatchEvent, MatchResult, MatchStatus
from darkboard.storage.records import MatchOrigin, PlayerRecord
from darkboard.store import Store
from darkboard.web import localize_community_error

CHESS_WHITE_MATE = ("e2e4", "f7f6", "d2d4", "g7g5", "d1h5")
CHESS_BLACK_MATE = ("f2f3", "e7e5", "g2g4", "d8h4")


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
    with pytest.raises(CommunityError, match="exceeds move limit"):
        verify_replayed_game(
            "go",
            [*moves, "pass"],
            outcome="draw",
            reason="move_limit",
            plies=601,
        )


def test_community_replay_rejects_go_positional_superko_repetition() -> None:
    moves = ("c4", "d4", "e4", "c5", "d3", "e5", "pass", "d6", "d5", "d4")
    with pytest.raises(CommunityError, match="illegal move at ply 10"):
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
    assert version.protocol_version == "darkboard-blind-chess-v1"
    assert set(version.frozen_reference_ratings) == {"ref-a", "ref-b"}
    ratings = version.frozen_reference_ratings
    assert sum(ratings.values()) / 2 == pytest.approx(1500.0)
    assert ratings["ref-a"] > ratings["ref-b"]


def test_frozen_benchmark_round_trips_through_catalog_payload() -> None:
    version = build_chess_version()
    catalog = CommunityCatalog.from_dict({"schema_version": 1, "versions": [version.to_dict()]})

    loaded = catalog.get("chess-open-v1")
    assert loaded.id == version.id
    assert loaded.frozen_reference_ratings == version.frozen_reference_ratings
    assert loaded.reference_players == version.reference_players
    assert [game.to_dict() for game in loaded.calibration_games] == [
        game.to_dict() for game in version.calibration_games
    ]


def test_catalog_rejects_tampered_frozen_ratings() -> None:
    payload = build_chess_version().to_dict()
    payload["frozen_reference_ratings"]["ref-a"] += 5.0

    with pytest.raises(CommunityError, match="frozen"):
        CommunityCatalog.from_dict({"schema_version": 1, "versions": [payload]})


def test_catalog_rejects_reference_pool_not_matching_game_kind_protocol() -> None:
    payload = build_chess_version().to_dict()
    payload["protocol_version"] = "darkboard-blind-xiangqi-v1"

    with pytest.raises(CommunityError, match="protocol"):
        CommunityCatalog.from_dict({"schema_version": 1, "versions": [payload]})


def test_catalog_rejects_illegal_calibration_move() -> None:
    games = calibration_games()
    games[0]["moves"] = ["e2e5", "e7e5"]
    games[0]["plies"] = 2

    with pytest.raises(CommunityError):
        build_chess_version(games=games)


def test_catalog_rejects_private_or_unknown_reference_config_fields() -> None:
    players = reference_players()
    players[0]["base_url"] = "http://127.0.0.1:9999/v1"

    with pytest.raises(CommunityError, match="base_url"):
        build_chess_version(players=players)


def test_catalog_requires_exactly_two_locked_reference_players() -> None:
    with pytest.raises(CommunityError, match="two"):
        build_chess_version(players=reference_players()[:1])


def test_default_package_catalog_loads_without_errors() -> None:
    catalog = CommunityCatalog.load_default()
    assert isinstance(catalog.versions, tuple)


def test_default_package_catalog_contains_official_go_benchmark() -> None:
    catalog = CommunityCatalog.load_default()
    version = catalog.get("go-sxzq3-v1")

    assert version.game_kind is GameKind.GO
    assert version.protocol_version == "darkboard-blind-go-v1"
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


def game_record(
    pair_id: str,
    candidate_side: str,
    reference_id: str,
    outcome: str,
    reason: str,
    moves: tuple[str, ...],
) -> dict[str, object]:
    return {
        "pair_id": pair_id,
        "candidate_side": candidate_side,
        "reference_id": reference_id,
        "outcome": outcome,
        "reason": reason,
        "plies": len(moves),
        "moves": list(moves),
        "fingerprint": game_fingerprint(moves, outcome=outcome, reason=reason, plies=len(moves)),
    }


def submission_service() -> CommunityService:
    return CommunityService(
        CommunityCatalog.from_dict(
            {"schema_version": 1, "versions": [build_chess_version().to_dict()]}
        )
    )


def valid_submission() -> dict[str, object]:
    return {
        "schema_version": 1,
        "display_name": "Alice Model",
        "github_username": "Alice",
        "model_label": "Model One",
        "game_kind": "chess",
        "public_rating_version": "chess-open-v1",
        "protocol_version": "darkboard-blind-chess-v1",
        "games": [
            game_record("p1", "white", "ref-a", "white_win", "checkmate", CHESS_WHITE_MATE),
            game_record("p1", "black", "ref-a", "black_win", "checkmate", CHESS_BLACK_MATE),
            game_record("p2", "white", "ref-b", "black_win", "checkmate", CHESS_BLACK_MATE),
            game_record("p2", "black", "ref-b", "white_win", "checkmate", CHESS_WHITE_MATE),
        ],
    }


def test_community_error_codes_drive_localized_messages() -> None:
    service = submission_service()
    relative = "submissions/Alice/model-one.json"

    forbidden = valid_submission()
    forbidden["api_key"] = "sk-super-secret-value"
    with pytest.raises(CommunityError) as forbidden_error:
        service.validate_submission(forbidden, relative_path=relative)
    assert forbidden_error.value.code is CommunityErrorCode.FORBIDDEN_FIELD
    assert forbidden_error.value.subject == "api_key"
    localized = localize_community_error(forbidden_error.value)
    assert localized == "包含禁止或未知字段 api_key。"
    assert "sk-super-secret-value" not in localized

    partial = valid_submission()
    partial["games"] = partial["games"][:2]
    with pytest.raises(CommunityError) as coverage_error:
        service.validate_submission(partial, relative_path=relative)
    assert coverage_error.value.code is CommunityErrorCode.MISSING_REFERENCE_COVERAGE
    assert "Paired Match" in localize_community_error(coverage_error.value)

    bad_protocol = valid_submission()
    bad_protocol["protocol_version"] = "darkboard-blind-xiangqi-v1"
    with pytest.raises(CommunityError) as protocol_error:
        service.validate_submission(bad_protocol, relative_path=relative)
    assert protocol_error.value.code is CommunityErrorCode.PROTOCOL_MISMATCH

    bad_kind = valid_submission()
    bad_kind["game_kind"] = "xiangqi"
    with pytest.raises(CommunityError) as kind_error:
        service.validate_submission(bad_kind, relative_path=relative)
    assert kind_error.value.code is CommunityErrorCode.GAME_KIND_MISMATCH

    unknown_version = valid_submission()
    unknown_version["public_rating_version"] = "missing-version"
    with pytest.raises(CommunityError) as version_error:
        service.validate_submission(unknown_version, relative_path=relative)
    assert version_error.value.code is CommunityErrorCode.UNKNOWN_VERSION
    assert localize_community_error(version_error.value) == "未知的 Public Rating Version。"

    bad_schema = valid_submission()
    bad_schema["schema_version"] = 2
    with pytest.raises(CommunityError) as schema_error:
        service.validate_submission(bad_schema, relative_path=relative)
    assert schema_error.value.code is CommunityErrorCode.SCHEMA_VERSION

    ownership = valid_submission()
    ownership["github_username"] = "Bob"
    with pytest.raises(CommunityError) as ownership_error:
        service.validate_submission(ownership, relative_path=relative)
    assert ownership_error.value.code is CommunityErrorCode.SUBMISSION_OWNERSHIP

    assert CommunityError("generic").code is CommunityErrorCode.INVALID_DATA
    assert (
        localize_community_error(CommunityError("generic")) == "提交数据或本地配置不符合社区规则。"
    )


def test_valid_submission_is_recomputed_against_frozen_references() -> None:
    service = submission_service()
    validated = service.validate_submission(
        valid_submission(), relative_path="submissions/Alice/model-one.json"
    )

    assert validated.owner == "Alice"
    assert validated.model_slug == "model-one"
    assert validated.candidate_id == "Alice/model-one"
    assert validated.benchmark.id == "chess-open-v1"
    assert validated.estimate.effective_games == 4
    assert validated.estimate.duplicate_games == 0
    assert validated.estimate.rating is not None
    assert validated.estimate.ci_low is not None
    assert validated.estimate.ci_high is not None


@pytest.mark.parametrize(
    "forbidden",
    ["base_url", "api_key", "provider", "temperature", "max_tokens", "script", "dialogue"],
)
def test_submission_rejects_forbidden_top_level_fields_without_echoing_values(
    forbidden: str,
) -> None:
    payload = valid_submission()
    secret = "sk-super-secret-value"
    payload[forbidden] = secret

    with pytest.raises(CommunityError) as excinfo:
        submission_service().validate_submission(
            payload, relative_path="submissions/Alice/model-one.json"
        )

    message = str(excinfo.value)
    assert forbidden in message
    assert secret not in message


def test_submission_rejects_unknown_game_fields() -> None:
    payload = valid_submission()
    payload["games"][0]["local_player_id"] = "local-secret-id"

    with pytest.raises(CommunityError, match="local_player_id"):
        submission_service().validate_submission(
            payload, relative_path="submissions/Alice/model-one.json"
        )


def test_submission_path_enforces_github_owner_directory() -> None:
    payload = valid_submission()
    payload["github_username"] = "Alice"

    with pytest.raises(CommunityError, match="owner|directory|username"):
        submission_service().validate_submission(
            payload, relative_path="submissions/Bob/model-one.json"
        )


def test_submission_path_rejects_traversal_and_bad_slugs() -> None:
    service = submission_service()
    for path in (
        "submissions/Alice/../Bob/model-one.json",
        "submissions/Alice/Model One.json",
        "submissions/Alice/model-one.txt",
        "other/Alice/model-one.json",
    ):
        with pytest.raises(CommunityError):
            service.validate_submission(valid_submission(), relative_path=path)


def test_submission_rejects_illegal_move_sequence() -> None:
    payload = valid_submission()
    payload["games"][0] = game_record("p1", "white", "ref-a", "white_win", "checkmate", ("e2e5",))

    with pytest.raises(CommunityError, match="illegal|ply"):
        submission_service().validate_submission(
            payload, relative_path="submissions/Alice/model-one.json"
        )


def test_submission_rejects_result_not_matching_replayed_game() -> None:
    payload = valid_submission()
    payload["games"][0]["outcome"] = "black_win"

    with pytest.raises(CommunityError, match="outcome|result"):
        submission_service().validate_submission(
            payload, relative_path="submissions/Alice/model-one.json"
        )


def test_submission_rejects_plies_and_fingerprint_mismatch() -> None:
    payload = valid_submission()
    payload["games"][0]["plies"] = 99
    with pytest.raises(CommunityError):
        submission_service().validate_submission(
            payload, relative_path="submissions/Alice/model-one.json"
        )

    payload = valid_submission()
    payload["games"][0]["fingerprint"] = "0" * 64
    with pytest.raises(CommunityError, match="fingerprint"):
        submission_service().validate_submission(
            payload, relative_path="submissions/Alice/model-one.json"
        )


def test_submission_requires_paired_match_coverage_for_every_reference() -> None:
    payload = valid_submission()
    payload["games"] = [game for game in payload["games"] if game["reference_id"] == "ref-a"]

    with pytest.raises(CommunityError, match="reference|cover|Paired"):
        submission_service().validate_submission(
            payload, relative_path="submissions/Alice/model-one.json"
        )


def test_submission_rejects_pair_without_colour_swap() -> None:
    payload = valid_submission()
    payload["games"][1] = game_record(
        "p1", "white", "ref-a", "white_win", "checkmate", CHESS_WHITE_MATE
    )

    with pytest.raises(CommunityError, match="pair|colour|color"):
        submission_service().validate_submission(
            payload, relative_path="submissions/Alice/model-one.json"
        )


def test_submission_rejects_wrong_benchmark_protocol_and_version() -> None:
    service = submission_service()
    payload = valid_submission()
    payload["game_kind"] = "xiangqi"
    with pytest.raises(CommunityError):
        service.validate_submission(payload, relative_path="submissions/Alice/model-one.json")

    payload = valid_submission()
    payload["protocol_version"] = "darkboard-blind-xiangqi-v1"
    with pytest.raises(CommunityError, match="protocol"):
        service.validate_submission(payload, relative_path="submissions/Alice/model-one.json")

    payload = valid_submission()
    payload["public_rating_version"] = "missing-version"
    with pytest.raises(CommunityError, match="version"):
        service.validate_submission(payload, relative_path="submissions/Alice/model-one.json")


def test_submission_duplicate_games_count_once_but_are_reported() -> None:
    payload = valid_submission()
    for original_pair, new_pair in (("p2", "p2-copy"),):
        copies = []
        for game in payload["games"]:
            if game["pair_id"] == original_pair:
                copied = dict(game)
                copied["pair_id"] = new_pair
                copies.append(copied)
        payload["games"] = [*payload["games"], *copies]

    validated = submission_service().validate_submission(
        payload, relative_path="submissions/Alice/model-one.json"
    )

    assert validated.estimate.effective_games == 4
    assert validated.estimate.duplicate_games == 2


def test_submission_game_order_does_not_change_rating_or_confidence_interval() -> None:
    payload = valid_submission()
    copies = []
    for game in payload["games"]:
        if game["pair_id"] == "p2":
            copied = dict(game)
            copied["pair_id"] = "p2-copy"
            copies.append(copied)
    payload["games"] = [*payload["games"], *copies]
    service = submission_service()
    forward = service.validate_submission(
        payload, relative_path="submissions/Alice/model-one.json"
    ).estimate
    payload["games"] = list(reversed(payload["games"]))
    backward = service.validate_submission(
        payload, relative_path="submissions/Alice/model-one.json"
    ).estimate

    assert forward.rating == backward.rating
    assert forward.ci_low == backward.ci_low
    assert forward.ci_high == backward.ci_high
    assert forward.effective_games == backward.effective_games
    assert forward.duplicate_games == backward.duplicate_games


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
) -> str:
    resolved_origin = origin if origin is not None else MatchOrigin.free(game_kind)
    match = store.matches.create(
        pair_id=pair_id,
        white_id=white_id,
        black_id=black_id,
        origin=resolved_origin,
    )
    events = []
    for index, move in enumerate(moves):
        actor = "white" if index % 2 == 0 else "black"
        event = MatchEvent(
            sequence=index + 1,
            kind="move",
            actor=actor,
            content=move,
            move_uci=move,
        )
        events.append(event)
        store.matches.append_event(match.id, event)
    result = MatchResult(
        status=MatchStatus.COMPLETED,
        outcome=Outcome(outcome),
        reason=TerminationReason(reason),
        plies=len(moves),
        events=tuple(events),
        white_dialogue=(),
        black_dialogue=(),
    )
    store.matches.finish(match.id, result, "local-fingerprint")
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


def test_export_submission_filters_to_candidate_reference_pairs_and_sanitizes(
    tmp_path,
) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        candidate = make_player(store, "Candidate")
        unrelated = make_player(store, "Unrelated")
        service = submission_service()
        bindings = {"ref-a": ref_a.id, "ref-b": ref_b.id}
        local_version = service.ensure_local_reference_version(
            store,
            public_rating_version_id="chess-open-v1",
            reference_player_ids=bindings,
        )
        community_origin = MatchOrigin.candidate(
            local_version.id, "batch-chess", game_kind=GameKind.CHESS
        )

        record_pair(
            store,
            pair_id="pair-a",
            candidate_id=candidate.id,
            reference_id=ref_a.id,
            candidate_white_moves=CHESS_WHITE_MATE,
            candidate_white_outcome="white_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_BLACK_MATE,
            candidate_black_outcome="black_win",
            candidate_black_reason="checkmate",
            origin=community_origin,
        )
        record_pair(
            store,
            pair_id="pair-b",
            candidate_id=candidate.id,
            reference_id=ref_b.id,
            candidate_white_moves=CHESS_BLACK_MATE,
            candidate_white_outcome="black_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_WHITE_MATE,
            candidate_black_outcome="white_win",
            candidate_black_reason="checkmate",
            origin=community_origin,
        )
        # Excluded: ordinary free match between candidate and bound reference.
        record_pair(
            store,
            pair_id="pair-free",
            candidate_id=candidate.id,
            reference_id=ref_a.id,
            candidate_white_moves=CHESS_WHITE_MATE,
            candidate_white_outcome="white_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_BLACK_MATE,
            candidate_black_outcome="black_win",
            candidate_black_reason="checkmate",
        )
        # Excluded: reference vs reference pair.
        record_pair(
            store,
            pair_id="pair-refs",
            candidate_id=ref_a.id,
            reference_id=ref_b.id,
            candidate_white_moves=CHESS_WHITE_MATE,
            candidate_white_outcome="white_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_BLACK_MATE,
            candidate_black_outcome="black_win",
            candidate_black_reason="checkmate",
        )
        # Excluded: candidate vs unrelated free pair.
        record_pair(
            store,
            pair_id="pair-other",
            candidate_id=candidate.id,
            reference_id=unrelated.id,
            candidate_white_moves=CHESS_WHITE_MATE,
            candidate_white_outcome="white_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_BLACK_MATE,
            candidate_black_outcome="black_win",
            candidate_black_reason="checkmate",
        )
        # Excluded: incomplete community pair (only one completed game vs ref-a).
        record_match(
            store,
            pair_id="pair-incomplete",
            white_id=candidate.id,
            black_id=ref_a.id,
            moves=CHESS_WHITE_MATE,
            outcome="white_win",
            reason="checkmate",
            origin=community_origin,
        )
        # Excluded: wrong Game Kind.
        record_pair(
            store,
            pair_id="pair-xiangqi",
            candidate_id=candidate.id,
            reference_id=ref_a.id,
            candidate_white_moves=CHESS_WHITE_MATE,
            candidate_white_outcome="white_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_BLACK_MATE,
            candidate_black_outcome="black_win",
            candidate_black_reason="checkmate",
            game_kind=GameKind.XIANGQI,
        )

        exported = service.export_submission(
            store,
            public_rating_version_id="chess-open-v1",
            candidate_player_id=candidate.id,
            reference_player_ids=bindings,
            display_name="Alice Model",
            model_label="Model One",
            github_username="Alice",
        )

        assert exported.relative_path == "submissions/Alice/model-one.json"
        assert exported.filename == "model-one.json"
        assert len(exported.submission["games"]) == 4
        assert {game["pair_id"] for game in exported.submission["games"]} == {
            "pair-a",
            "pair-b",
        }
        serialized = json.dumps(exported.submission, ensure_ascii=False)
        for forbidden in (
            "secret-local-endpoint",
            "private-candidate-model",
            "secret-script-response",
            "ref-secret-a",
            "ref-secret-b",
            candidate.id,
            ref_a.id,
            ref_b.id,
            "base_url",
            "api_key",
            "temperature",
            "max_tokens",
        ):
            assert forbidden not in serialized
        assert exported.validated.estimate.effective_games == 4
        assert exported.validated.estimate.duplicate_games == 0
    finally:
        store.close()


def test_export_submission_rejects_incomplete_reference_coverage(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        candidate = make_player(store, "Candidate")
        service = submission_service()
        bindings = {"ref-a": ref_a.id, "ref-b": ref_b.id}
        local_version = service.ensure_local_reference_version(
            store,
            public_rating_version_id="chess-open-v1",
            reference_player_ids=bindings,
        )
        community_origin = MatchOrigin.candidate(
            local_version.id, "batch-chess", game_kind=GameKind.CHESS
        )
        record_pair(
            store,
            pair_id="pair-a",
            candidate_id=candidate.id,
            reference_id=ref_a.id,
            candidate_white_moves=CHESS_WHITE_MATE,
            candidate_white_outcome="white_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_BLACK_MATE,
            candidate_black_outcome="black_win",
            candidate_black_reason="checkmate",
            origin=community_origin,
        )
        # Ordinary free match against ref-b must not satisfy community coverage.
        record_pair(
            store,
            pair_id="pair-b-free",
            candidate_id=candidate.id,
            reference_id=ref_b.id,
            candidate_white_moves=CHESS_BLACK_MATE,
            candidate_white_outcome="black_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_WHITE_MATE,
            candidate_black_outcome="white_win",
            candidate_black_reason="checkmate",
        )
        with pytest.raises(CommunityError, match="reference|Paired|cover"):
            service.export_submission(
                store,
                public_rating_version_id="chess-open-v1",
                candidate_player_id=candidate.id,
                reference_player_ids=bindings,
                display_name="Alice Model",
                model_label="Model One",
                github_username="Alice",
            )
    finally:
        store.close()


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


GO_PASS_GAME = ("pass", "pass")
GO_BLACK_D4_GAME = ("d4", "pass", "pass")
GO_BLACK_Q16_GAME = ("q16", "pass", "pass")
GO_BLACK_D16_GAME = ("d16", "pass", "pass")
GO_SCORING_CALIBRATION_GAME = ("d4", "q16", "pass", "pass")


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


def multi_catalog() -> CommunityCatalog:
    return CommunityCatalog.from_dict(
        {
            "schema_version": 1,
            "versions": [
                build_chess_version().to_dict(),
                build_xiangqi_version().to_dict(),
                build_go_version().to_dict(),
            ],
        }
    )


def xiangqi_submission(owner: str = "Alice", model_label: str = "Xiangqi One") -> dict[str, object]:
    return {
        "schema_version": 1,
        "display_name": f"{owner} Xiangqi",
        "github_username": owner,
        "model_label": model_label,
        "game_kind": "xiangqi",
        "public_rating_version": "xiangqi-open-v1",
        "protocol_version": "darkboard-blind-xiangqi-v1",
        "games": [
            game_record("xp1", "white", "ref-a", "white_win", "checkmate", XIANGQI_WHITE_MATE),
            game_record("xp1", "black", "ref-a", "black_win", "perpetual_check", XIANGQI_BLACK_WIN),
            game_record("xp2", "white", "ref-b", "white_win", "checkmate", XIANGQI_WHITE_MATE),
            game_record("xp2", "black", "ref-b", "black_win", "perpetual_check", XIANGQI_BLACK_WIN),
        ],
    }


def go_submission(owner: str = "Alice", model_label: str = "Go One") -> dict[str, object]:
    return {
        "schema_version": 1,
        "display_name": f"{owner} Go",
        "github_username": owner,
        "model_label": model_label,
        "game_kind": "go",
        "public_rating_version": "go-open-v1",
        "protocol_version": "darkboard-blind-go-v1",
        "games": [
            game_record("gp1", "white", "ref-a", "black_win", "scoring", GO_PASS_GAME),
            game_record("gp1", "black", "ref-a", "white_win", "scoring", GO_BLACK_D4_GAME),
            game_record("gp2", "white", "ref-b", "white_win", "scoring", GO_BLACK_Q16_GAME),
            game_record("gp2", "black", "ref-b", "white_win", "scoring", GO_BLACK_D16_GAME),
        ],
    }


def test_go_benchmark_and_submission_replay_pass_scoring_moves() -> None:
    version = build_go_version()
    assert version.game_kind is GameKind.GO
    assert version.protocol_version == "darkboard-blind-go-v1"
    assert sum(version.frozen_reference_ratings.values()) / 2 == pytest.approx(1500.0)

    service = CommunityService(multi_catalog())
    validated = service.validate_submission(
        go_submission(), relative_path="submissions/Alice/go-one.json"
    )
    assert validated.benchmark.id == "go-open-v1"
    assert validated.estimate.effective_games == 4
    assert validated.estimate.duplicate_games == 0
    assert validated.estimate.rating is not None
    assert validated.estimate.ci_low is not None
    assert validated.estimate.ci_high is not None

    tampered = go_submission()
    tampered["games"][0]["outcome"] = "white_win"
    with pytest.raises(CommunityError, match="outcome|reason"):
        service.validate_submission(tampered, relative_path="submissions/Alice/go-one.json")

    with pytest.raises(CommunityError):
        build_benchmark_version(
            id="bad-go",
            game_kind="go",
            reference_players=reference_players(),
            calibration_games=[
                {
                    "pair_id": "bad-go-p1",
                    "white_id": "ref-a",
                    "black_id": "ref-b",
                    "outcome": "white_win",
                    "reason": "scoring",
                    "plies": len(GO_PASS_GAME),
                    "moves": list(GO_PASS_GAME),
                }
            ],
        )


def test_export_submission_for_go_replays_scoring_and_sanitizes(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        candidate = make_player(store, "Go Candidate")
        service = CommunityService(
            CommunityCatalog.from_dict(
                {"schema_version": 1, "versions": [build_go_version().to_dict()]}
            )
        )
        bindings = {"ref-a": ref_a.id, "ref-b": ref_b.id}
        local_version = service.ensure_local_reference_version(
            store,
            public_rating_version_id="go-open-v1",
            reference_player_ids=bindings,
        )
        origin = MatchOrigin.candidate(local_version.id, "batch-go", game_kind=GameKind.GO)
        record_pair(
            store,
            pair_id="go-pair-a",
            candidate_id=candidate.id,
            reference_id=ref_a.id,
            candidate_white_moves=GO_PASS_GAME,
            candidate_white_outcome="black_win",
            candidate_white_reason="scoring",
            candidate_black_moves=GO_BLACK_D4_GAME,
            candidate_black_outcome="white_win",
            candidate_black_reason="scoring",
            game_kind=GameKind.GO,
            origin=origin,
        )
        record_pair(
            store,
            pair_id="go-pair-b",
            candidate_id=candidate.id,
            reference_id=ref_b.id,
            candidate_white_moves=GO_BLACK_Q16_GAME,
            candidate_white_outcome="white_win",
            candidate_white_reason="scoring",
            candidate_black_moves=GO_BLACK_D16_GAME,
            candidate_black_outcome="white_win",
            candidate_black_reason="scoring",
            game_kind=GameKind.GO,
            origin=origin,
        )

        exported = service.export_submission(
            store,
            public_rating_version_id="go-open-v1",
            candidate_player_id=candidate.id,
            reference_player_ids=bindings,
            display_name="Alice Go",
            model_label="Go One",
            github_username="Alice",
        )
        assert exported.relative_path == "submissions/Alice/go-one.json"
        payload = exported.submission
        assert payload["game_kind"] == "go"
        assert payload["public_rating_version"] == "go-open-v1"
        assert payload["protocol_version"] == "darkboard-blind-go-v1"
        assert len(payload["games"]) == 4
        assert all(game["reason"] == "scoring" for game in payload["games"])
        raw = json.dumps(payload, ensure_ascii=False)
        for leaked in ("base_url", "api_key", "127.0.0.1", "Go Candidate", "Local Ref"):
            assert leaked not in raw
        assert "pass" in raw
    finally:
        store.close()


def write_submission(root, relative_path: str, payload: dict[str, object]) -> None:
    target = root / relative_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_repository_validation_enforces_author_directory_and_reads_tree(tmp_path) -> None:
    service = CommunityService(multi_catalog())
    repo = tmp_path / "repo"
    write_submission(repo, "submissions/Alice/model-one.json", valid_submission())

    validated = service.validate_repository(repo)
    assert [item.candidate_id for item in validated] == ["Alice/model-one"]

    assert (
        len(
            service.validate_pr_changes(
                repo,
                changed_paths=["submissions/Alice/model-one.json"],
                pr_author="Alice",
            )
        )
        == 1
    )
    with pytest.raises(CommunityError, match="author|directory|own"):
        service.validate_pr_changes(
            repo,
            changed_paths=["submissions/Alice/model-one.json"],
            pr_author="Bob",
        )
    with pytest.raises(CommunityError):
        service.validate_pr_changes(
            repo,
            changed_paths=["README.md"],
            pr_author="Alice",
        )
    with pytest.raises(CommunityError):
        service.validate_pr_changes(
            repo,
            changed_paths=["submissions/Alice/missing.json"],
            pr_author="Alice",
        )


def test_repository_validation_rejects_duplicate_json_keys_and_non_submission_files(
    tmp_path,
) -> None:
    service = CommunityService(multi_catalog())
    repo = tmp_path / "repo"
    target = repo / "submissions/Alice/model-one.json"
    target.parent.mkdir(parents=True)
    target.write_text('{"schema_version": 1, "schema_version": 1}', encoding="utf-8")
    with pytest.raises(CommunityError, match="duplicate"):
        service.validate_repository(repo)

    repo2 = tmp_path / "repo2"
    other = repo2 / "submissions/Alice/notes.txt"
    other.parent.mkdir(parents=True)
    other.write_text("secret-note", encoding="utf-8")
    with pytest.raises(CommunityError):
        service.validate_repository(repo2)


def test_validate_pr_changes_rejects_modifying_other_authors_existing_submission(
    tmp_path,
) -> None:
    service = CommunityService(multi_catalog())
    repo = tmp_path / "repo"
    write_submission(repo, "submissions/Alice/model-one.json", valid_submission())
    bob_payload = valid_submission()
    bob_payload["github_username"] = "Bob"
    bob_payload["display_name"] = "Bob Model"
    write_submission(repo, "submissions/Bob/model-one.json", bob_payload)

    with pytest.raises(CommunityError, match="author|directory|own"):
        service.validate_pr_changes(
            repo,
            changed_paths=["submissions/Bob/model-one.json"],
            pr_author="Alice",
        )


def test_leaderboard_isolates_kinds_versions_and_keeps_submissions_separate(
    tmp_path,
) -> None:
    service = CommunityService(multi_catalog())
    repo = tmp_path / "repo"
    write_submission(repo, "submissions/Alice/model-one.json", valid_submission())
    write_submission(repo, "submissions/Alice/xiangqi-one.json", xiangqi_submission())
    write_submission(repo, "submissions/Alice/go-one.json", go_submission())
    bob_payload = valid_submission()
    bob_payload["github_username"] = "Bob"
    bob_payload["display_name"] = "Bob Model"
    write_submission(repo, "submissions/Bob/model-one.json", bob_payload)

    validated = service.validate_repository(repo)
    leaderboard = service.build_leaderboard(validated)
    board_json = json.dumps(leaderboard, ensure_ascii=False, sort_keys=True)

    kinds = {entry["kind"]: entry for entry in leaderboard["game_kinds"]}
    assert set(kinds) == {"chess", "xiangqi", "go"}
    chess_versions = {entry["id"]: entry for entry in kinds["chess"]["versions"]}
    assert set(chess_versions) == {"chess-open-v1"}
    chess = chess_versions["chess-open-v1"]
    assert len(chess["reference_anchors"]) == 2
    assert {anchor["id"] for anchor in chess["reference_anchors"]} == {"ref-a", "ref-b"}
    assert {anchor["rating"] for anchor in chess["reference_anchors"]} == set(
        build_chess_version().frozen_reference_ratings.values()
    )
    assert len(chess["candidates"]) == 2
    assert {row["owner"] for row in chess["candidates"]} == {"Alice", "Bob"}
    assert {row["model_label"] for row in chess["candidates"]} == {"Model One"}
    for row in chess["candidates"]:
        assert row["effective_games"] == 4
        assert row["rating"] is not None
        assert "base_url" not in row
    xq_versions = {entry["id"]: entry for entry in kinds["xiangqi"]["versions"]}
    assert set(xq_versions) == {"xiangqi-open-v1"}
    xq = xq_versions["xiangqi-open-v1"]
    assert len(xq["candidates"]) == 1
    assert xq["candidates"][0]["owner"] == "Alice"
    go_versions = {entry["id"]: entry for entry in kinds["go"]["versions"]}
    assert set(go_versions) == {"go-open-v1"}
    go = go_versions["go-open-v1"]
    assert len(go["reference_anchors"]) == 2
    assert len(go["candidates"]) == 1
    assert go["candidates"][0]["owner"] == "Alice"
    assert go["candidates"][0]["model_label"] == "Go One"
    assert go["candidates"][0]["effective_games"] == 4
    assert go["candidates"][0]["rating"] is not None
    assert "go-open-v1" in board_json

    reversed_leaderboard = service.build_leaderboard(list(reversed(validated)))
    assert json.dumps(reversed_leaderboard, ensure_ascii=False, sort_keys=True) == board_json


def test_generate_site_writes_html_and_json_without_private_fields(tmp_path) -> None:
    service = CommunityService(multi_catalog())
    repo = tmp_path / "repo"
    write_submission(repo, "submissions/Alice/model-one.json", valid_submission())
    write_submission(repo, "submissions/Alice/xiangqi-one.json", xiangqi_submission())
    write_submission(repo, "submissions/Alice/go-one.json", go_submission())

    output = tmp_path / "site"
    result = service.generate_site(repo, output)

    assert result.index_path == output / "index.html"
    assert result.json_path == output / "leaderboard.json"
    html = result.index_path.read_text(encoding="utf-8")
    data = json.loads(result.json_path.read_text(encoding="utf-8"))
    assert "Model One" in html
    assert "Xiangqi One" in html
    assert "Go One" in html
    assert "Alice" in html
    assert "国际象棋" in html
    assert "中国象棋" in html
    assert "围棋" in html
    assert "Reference A" in html
    assert "go-open-v1" in html
    assert "base_url" not in html
    assert "api_key" not in html
    assert data["game_kinds"]


def test_freeze_benchmark_from_local_calibration_paired_match(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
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
        )
        frozen = submission_service().freeze_benchmark_from_store(
            store,
            version_id="chess-open-v1",
            game_kind="chess",
            reference_players=reference_players(),
            reference_player_ids={"ref-a": ref_a.id, "ref-b": ref_b.id},
        )
        assert frozen.frozen_reference_ratings == pytest.approx(
            build_chess_version().frozen_reference_ratings
        )
        catalog = CommunityCatalog([frozen])
        assert catalog.get("chess-open-v1").id == "chess-open-v1"
    finally:
        store.close()


def test_export_submission_validates_reference_binding_configuration(tmp_path) -> None:
    store = Store(tmp_path / "var")
    try:
        ref_a, ref_b = reference_fixture(store)
        wrong_ref = make_player(store, "Wrong Ref A", model="some-other-model")
        candidate = make_player(store, "Candidate")
        service = submission_service()
        with pytest.raises(CommunityError, match="reference"):
            service.export_submission(
                store,
                public_rating_version_id="chess-open-v1",
                candidate_player_id=candidate.id,
                reference_player_ids={"ref-a": wrong_ref.id, "ref-b": ref_b.id},
                display_name="Alice Model",
                model_label="Model One",
                github_username="Alice",
            )
        with pytest.raises(CommunityError, match="reference"):
            service.export_submission(
                store,
                public_rating_version_id="chess-open-v1",
                candidate_player_id=candidate.id,
                reference_player_ids={"ref-a": ref_a.id},
                display_name="Alice Model",
                model_label="Model One",
                github_username="Alice",
            )
    finally:
        store.close()
