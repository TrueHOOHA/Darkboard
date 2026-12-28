from __future__ import annotations

import pytest

from darkboard.domain import Outcome, TerminationReason
from darkboard.game_rules import InvalidMoveError
from darkboard.go import GoPosition

COLUMNS = "abcdefghjklmnopqrst"


def fen_from_stones(stones: dict[str, str], turn: str = "b") -> str:
    grid = [["."] * 19 for _ in range(19)]
    for coordinate, color in stones.items():
        file_index = COLUMNS.index(coordinate[0])
        rank = int(coordinate[1:])
        grid[19 - rank][file_index] = color
    placement = "/".join("".join(row) for row in grid)
    return f"{placement} {turn} 0 1"


def assert_invalid(pos: GoPosition, command: str) -> None:
    before = (pos.fen(), pos.plies, pos.to_move, pos.automatic_result())
    with pytest.raises(InvalidMoveError):
        pos.apply_move(command)
    assert (pos.fen(), pos.plies, pos.to_move, pos.automatic_result()) == before


def test_initial_position_has_empty_19x19_board_and_black_to_move() -> None:
    pos = GoPosition()
    assert pos.plies == 0
    assert pos.to_move == "white"
    assert pos.automatic_result() is None
    placement, turn, first, second = pos.fen().split()
    assert len(placement.split("/")) == 19
    assert all(row == "." * 19 for row in placement.split("/"))
    assert (turn, first, second) == ("b", "0", "1")


def test_from_fen_round_trips_custom_position_and_maps_turn_to_slots() -> None:
    fen = fen_from_stones({"d4": "B", "q16": "W"}, turn="w")
    pos = GoPosition.from_fen(fen)
    assert pos.fen() == fen
    assert pos.plies == 0
    assert pos.to_move == "black"
    assert pos.automatic_result() is None

    black_turn = GoPosition.from_fen(fen_from_stones({"d4": "B"}, turn="b"))
    assert black_turn.to_move == "white"


@pytest.mark.parametrize(
    "fen",
    [
        "",
        " ".join(["." * 19] * 19) + " b 0",
        " ".join(["." * 19] * 19) + " b 0 1 9",
        " ".join(["." * 19] * 19) + " x 0 1",
        " ".join(["." * 19] * 19) + " b 1 1",
        "/".join(["." * 19] * 18) + " b 0 1",
        "/".join(["." * 19] * 20) + " b 0 1",
        "/".join(["." * 18] * 19) + " b 0 1",
        "/".join(["." * 20] * 19) + " b 0 1",
        "/".join(["X" * 19] * 19) + " b 0 1",
        "/".join(["19"] * 19) + " b 0 1",
    ],
)
def test_from_fen_rejects_malformed_snapshots(fen: str) -> None:
    with pytest.raises(ValueError):
        GoPosition.from_fen(fen)


def test_apply_move_accepts_standard_coordinates_skipping_i() -> None:
    pos = GoPosition()
    pos.apply_move("d4")
    assert pos.plies == 1
    assert pos.to_move == "black"
    assert pos.fen().split()[1] == "w"
    assert pos.fen().split()[0].split("/")[15][3] == "B"

    pos.apply_move("j10")
    assert pos.to_move == "white"
    assert pos.fen().split()[0].split("/")[9][8] == "W"

    pos.apply_move("t19")
    assert pos.fen().split()[0].split("/")[0][18] == "B"


@pytest.mark.parametrize(
    "command",
    ["", "D4", "i5", "a0", "a20", "a10x", "d4 please", "```\nd4\n```", "pass now", "PASS"],
)
def test_invalid_coordinates_are_rejected_without_changing_state(command: str) -> None:
    assert_invalid(GoPosition(), command)


def test_occupied_intersection_is_rejected() -> None:
    pos = GoPosition()
    pos.apply_move("d4")
    assert_invalid(pos, "d4")


def test_placing_a_stone_captures_surrounded_stone() -> None:
    pos = GoPosition.from_fen(
        fen_from_stones({"d5": "B", "f5": "B", "e4": "B", "e5": "W"}, turn="b")
    )
    applied = pos.apply_move("e6")
    expected = fen_from_stones({"d5": "B", "f5": "B", "e4": "B", "e6": "B"}, turn="w")
    assert applied.position == expected
    assert pos.fen() == expected
    assert pos.plies == 1


def test_placing_a_stone_captures_a_multi_stone_chain() -> None:
    pos = GoPosition.from_fen(
        fen_from_stones(
            {
                "c5": "B",
                "f5": "B",
                "d4": "B",
                "e4": "B",
                "d6": "B",
                "d5": "W",
                "e5": "W",
            },
            turn="b",
        )
    )
    pos.apply_move("e6")
    expected = fen_from_stones(
        {
            "c5": "B",
            "f5": "B",
            "d4": "B",
            "e4": "B",
            "d6": "B",
            "e6": "B",
        },
        turn="w",
    )
    assert pos.fen() == expected


def test_one_move_captures_two_separate_opponent_chains() -> None:
    pos = GoPosition.from_fen(
        fen_from_stones(
            {
                "b4": "B",
                "c3": "B",
                "c5": "B",
                "f4": "B",
                "e3": "B",
                "e5": "B",
                "c4": "W",
                "e4": "W",
            },
            turn="b",
        )
    )
    pos.apply_move("d4")
    expected = fen_from_stones(
        {
            "b4": "B",
            "c3": "B",
            "c5": "B",
            "f4": "B",
            "e3": "B",
            "e5": "B",
            "d4": "B",
        },
        turn="w",
    )
    assert pos.fen() == expected


def test_capture_happens_before_self_capture_check() -> None:
    pos = GoPosition.from_fen(
        fen_from_stones(
            {
                "c4": "W",
                "e4": "W",
                "d3": "W",
                "c5": "W",
                "e5": "W",
                "d6": "W",
                "d4": "B",
            },
            turn="w",
        )
    )
    pos.apply_move("d5")
    expected = fen_from_stones(
        {
            "c4": "W",
            "e4": "W",
            "d3": "W",
            "c5": "W",
            "e5": "W",
            "d6": "W",
            "d5": "W",
        },
        turn="b",
    )
    assert pos.fen() == expected


def test_single_stone_suicide_is_rejected_and_restores_state() -> None:
    pos = GoPosition.from_fen(
        fen_from_stones({"c4": "B", "e4": "B", "d3": "B", "d5": "B"}, turn="w")
    )
    assert_invalid(pos, "d4")


def test_multi_stone_suicide_is_rejected_and_restores_state() -> None:
    pos = GoPosition.from_fen(
        fen_from_stones(
            {
                "b4": "B",
                "c3": "B",
                "c5": "B",
                "e4": "B",
                "d3": "B",
                "d5": "B",
                "c4": "W",
            },
            turn="w",
        )
    )
    assert_invalid(pos, "d4")


def test_positional_superko_forbids_recreating_any_previous_board_layout() -> None:
    pos = GoPosition.from_fen(
        fen_from_stones(
            {
                "c4": "B",
                "e4": "B",
                "d3": "B",
                "d4": "W",
                "c5": "W",
                "e5": "W",
                "d6": "W",
            },
            turn="b",
        )
    )
    pos.apply_move("d5")
    after_capture = fen_from_stones(
        {
            "c4": "B",
            "e4": "B",
            "d3": "B",
            "c5": "W",
            "e5": "W",
            "d6": "W",
            "d5": "B",
        },
        turn="w",
    )
    assert pos.fen() == after_capture
    assert_invalid(pos, "d4")


def test_pass_counts_as_a_move_and_switches_turn_without_changing_board() -> None:
    pos = GoPosition.from_fen(fen_from_stones({"d4": "B"}, turn="b"))
    applied = pos.apply_move("pass")
    assert applied.move_text == "pass"
    assert applied.notation is None
    assert pos.plies == 1
    assert pos.to_move == "black"
    assert pos.fen() == fen_from_stones({"d4": "B"}, turn="w")
    assert pos.automatic_result() is None


def test_two_consecutive_passes_score_the_current_board() -> None:
    empty = GoPosition()
    empty.apply_move("pass")
    assert empty.automatic_result() is None
    empty.apply_move("pass")
    result = empty.automatic_result()
    assert result is not None
    assert result.outcome is Outcome.BLACK_WIN  # White (second mover) receives komi 7.5
    assert result.reason is TerminationReason.SCORING
    assert empty.plies == 2
    assert empty.to_move == "white"

    black_stone = GoPosition.from_fen(fen_from_stones({"d4": "B"}, turn="b"))
    black_stone.apply_move("pass")
    black_stone.apply_move("pass")
    black_result = black_stone.automatic_result()
    assert black_result is not None
    assert black_result.outcome is Outcome.WHITE_WIN
    assert black_result.reason is TerminationReason.SCORING


def test_stone_move_resets_consecutive_pass_counter() -> None:
    pos = GoPosition()
    pos.apply_move("pass")
    pos.apply_move("d4")
    assert pos.automatic_result() is None
    pos.apply_move("pass")
    assert pos.automatic_result() is None
    pos.apply_move("pass")
    result = pos.automatic_result()
    assert result is not None
    assert result.reason is TerminationReason.SCORING
    assert pos.plies == 4


def test_white_territory_is_counted_in_area_scoring() -> None:
    pos = GoPosition.from_fen(
        fen_from_stones({"b19": "W", "a18": "W", "b1": "B", "a2": "B"}, turn="b")
    )
    pos.apply_move("pass")
    pos.apply_move("pass")
    result = pos.automatic_result()
    assert result is not None
    # White: 2 stones + 1 territory + 7.5 = 10.5; Black: 2 stones + 1 territory = 3.
    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.SCORING


def test_komi_half_point_boundary_decides_winner() -> None:
    black_territory = {"b1": "B", "a2": "B"}
    extra_black = ["e5", "f6", "g7", "h8", "j9", "k10"]
    black_wins = GoPosition.from_fen(
        fen_from_stones(
            {
                **black_territory,
                **{point: "B" for point in extra_black},
                "t19": "W",
            },
            turn="b",
        )
    )
    black_wins.apply_move("pass")
    black_wins.apply_move("pass")
    result = black_wins.automatic_result()
    assert result is not None
    # Black: 8 stones + 1 territory = 9; White: 1 stone + 7.5 = 8.5.
    assert result.outcome is Outcome.WHITE_WIN

    white_wins = GoPosition.from_fen(
        fen_from_stones(
            {
                **black_territory,
                **{point: "B" for point in extra_black[:-1]},
                "t19": "W",
            },
            turn="b",
        )
    )
    white_wins.apply_move("pass")
    white_wins.apply_move("pass")
    white_result = white_wins.automatic_result()
    assert white_result is not None
    # Black: 7 stones + 1 territory = 8; White: 1 stone + 7.5 = 8.5.
    assert white_result.outcome is Outcome.BLACK_WIN


def test_neutral_empty_region_is_not_counted_for_either_color() -> None:
    pos = GoPosition.from_fen(fen_from_stones({"a1": "B", "t19": "W"}, turn="b"))
    pos.apply_move("pass")
    pos.apply_move("pass")
    result = pos.automatic_result()
    assert result is not None
    # Black has 1 stone; White has 1 stone + 7.5 komi; the shared empty region is neutral.
    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.SCORING


def test_invalid_pass_spellings_are_rejected() -> None:
    for command in ("pass ", " pass", "Pass", "pass pass"):
        assert_invalid(GoPosition(), command)
