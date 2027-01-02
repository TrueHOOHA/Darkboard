from __future__ import annotations

from dataclasses import replace

from darkboard.domain import GameKind
from darkboard.game_rules import game_spec
from darkboard.leaderboard_view import LeaderboardData, build_leaderboard_view
from darkboard.storage.records import LeaderboardEntry, PlayerRecord, RatingVersionRecord


def player(player_id: str, name: str) -> PlayerRecord:
    return PlayerRecord(
        id=player_id,
        name=name,
        provider="mock",
        model="scripted-v1",
        base_url="http://127.0.0.1:1/v1",
        temperature=0.0,
        max_tokens=256,
        script="resign",
        created_at="2026-01-01T00:00:00+00:00",
    )


def version(
    version_id: str,
    name: str,
    kind: GameKind,
    *,
    status: str = "ready",
) -> RatingVersionRecord:
    return RatingVersionRecord(
        id=version_id,
        name=name,
        status=status,
        created_at="2026-01-01T00:00:00+00:00",
        finalized_at="2026-01-01T00:01:00+00:00" if status == "ready" else None,
        game_kind=kind,
        protocol_version=game_spec(kind).protocol_version,
    )


def entry(player_id: str, rating: float | None, kind: str = "reference") -> LeaderboardEntry:
    return LeaderboardEntry(
        player_id=player_id,
        name=player_id,
        kind=kind,
        rating=rating,
        ci_low=1400.0 if rating is not None else None,
        ci_high=1600.0 if rating is not None else None,
        effective_games=2 if rating is not None else 0,
        duplicate_games=1 if rating is not None else 0,
    )


def test_view_builds_columns_rows_and_evaluation_options_purely() -> None:
    alpha = player("p1", "Alpha")
    beta = player("p2", "Beta")
    chess_new = version("chess-new", "v2", GameKind.CHESS)
    chess_old = version("chess-old", "v1", GameKind.CHESS)
    xiangqi_ready = version("xq-v1", "v1", GameKind.XIANGQI)
    go_calibrating = version("go-v1", "v1", GameKind.GO, status="calibrating")
    versions = (chess_new, chess_old, xiangqi_ready, go_calibrating)
    data = LeaderboardData(
        players=(beta, alpha),
        versions=versions,
        version_lookup={item.id: item for item in versions},
        entries_by_version={
            "chess-new": (entry("p1", 1600.0), entry("p2", 1400.0)),
            "xq-v1": (entry("p1", 1550.0, "candidate"),),
        },
        effective_counts={"chess-new": 4, "xq-v1": 2},
        reference_ratings={
            "chess-new": {"p1": 1600.0, "p2": 1400.0},
            "xq-v1": {"p2": 1500.0},
        },
        reference_member_ids={
            "chess-new": frozenset({"p1", "p2"}),
            "xq-v1": frozenset({"p2"}),
        },
    )

    view = build_leaderboard_view(
        data, query_params={}, game_kinds=(GameKind.CHESS, GameKind.XIANGQI, GameKind.GO)
    )

    assert view.sort == "name"
    assert [column["compact_kind"] for column in view.columns] == ["chess", "xiangqi", "go"]
    chess_column, xq_column, go_column = view.columns
    assert chess_column["version"].id == "chess-new"
    assert chess_column["param"] == "chess_version"
    assert chess_column["effective_games"] == 4
    assert chess_column["ready"] is True
    assert chess_column["versions"] == [chess_new, chess_old]
    assert set(chess_column["entries"]) == {"p1", "p2"}
    assert xq_column["version"].id == "xq-v1"
    assert xq_column["entries"]["p1"].kind == "candidate"
    assert go_column["version"].id == "go-v1"
    assert go_column["calibrating"] is True
    assert go_column["ready"] is False
    assert go_column["effective_games"] == 0
    assert [row["player"].name for row in view.rows] == ["Alpha", "Beta"]
    assert view.rows[0]["cells"][0]["entry"].rating == 1600.0
    assert [option["id"] for option in view.evaluation_versions] == ["chess-new", "xq-v1"]
    assert view.evaluation_versions[0]["label"] == "国际象棋 · v2"
    assert view.evaluation_versions[1]["candidates"] == [{"id": "p1", "name": "Alpha"}]


def test_view_excludes_versions_of_a_retired_protocol_from_evaluation() -> None:
    alpha = player("p1", "Alpha")
    beta = player("p2", "Beta")
    current = version("chess-current", "v2", GameKind.CHESS)
    retired = replace(
        version("chess-retired", "v1", GameKind.CHESS),
        protocol_version="darkboard-blind-chess-v1",
    )
    versions = (current, retired)
    data = LeaderboardData(
        players=(alpha, beta),
        versions=versions,
        version_lookup={item.id: item for item in versions},
        entries_by_version={
            "chess-retired": (entry("p1", 1600.0), entry("p2", 1400.0)),
        },
        effective_counts={"chess-retired": 4},
        reference_ratings={
            "chess-current": {"p1": 1500.0, "p2": 1500.0},
            "chess-retired": {"p1": 1600.0, "p2": 1400.0},
        },
        reference_member_ids={
            "chess-current": frozenset({"p1", "p2"}),
            "chess-retired": frozenset({"p1", "p2"}),
        },
    )

    view = build_leaderboard_view(
        data, query_params={"chess_version": "chess-retired"}, game_kinds=(GameKind.CHESS,)
    )

    assert [option["id"] for option in view.evaluation_versions] == ["chess-current"]
    assert view.columns[0]["version"].id == "chess-retired"
    assert view.columns[0]["retired"] is True


def test_view_selects_versions_from_query_and_sorts_unrated_last() -> None:
    alpha = player("p1", "Alpha")
    beta = player("p2", "Beta")
    gamma = player("p3", "Gamma")
    chess_old = version("chess-old", "v1", GameKind.CHESS)
    chess_new = version("chess-new", "v2", GameKind.CHESS)
    data = LeaderboardData(
        players=(alpha, beta, gamma),
        versions=(chess_new, chess_old),
        version_lookup={"chess-old": chess_old, "chess-new": chess_new},
        entries_by_version={
            "chess-old": (entry("p1", 1500.0), entry("p2", 1700.0)),
            "chess-new": (entry("p1", 1400.0), entry("p2", 1400.0), entry("p3", None)),
        },
        effective_counts={},
        reference_ratings={},
        reference_member_ids={},
    )

    view = build_leaderboard_view(
        data,
        query_params={"version": "chess-old", "sort": "chess"},
        game_kinds=(GameKind.CHESS,),
    )
    assert view.columns[0]["version"].id == "chess-old"
    assert view.sort == "chess"
    assert [row["player"].id for row in view.rows] == ["p2", "p1", "p3"]

    explicit = build_leaderboard_view(
        data,
        query_params={"chess_version": "chess-new", "sort": "chess"},
        game_kinds=(GameKind.CHESS,),
    )
    assert explicit.columns[0]["version"].id == "chess-new"
    assert [row["player"].id for row in explicit.rows] == ["p1", "p2", "p3"]

    invalid_sort = build_leaderboard_view(
        data,
        query_params={"chess_version": "missing", "sort": "bogus"},
        game_kinds=(GameKind.CHESS,),
    )
    assert invalid_sort.columns[0]["version"].id == "chess-new"
    assert invalid_sort.sort == "name"
    assert [row["player"].name for row in invalid_sort.rows] == ["Alpha", "Beta", "Gamma"]
