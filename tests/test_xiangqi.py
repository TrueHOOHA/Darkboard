import pytest

from darkboard.domain import Outcome, TerminationReason
from darkboard.game_rules import InvalidMoveError
from darkboard.xiangqi import INITIAL_FEN, XiangqiPosition


def position(
    placement: str,
    turn: str = "w",
    *,
    halfmove: int = 0,
    fullmove: int = 1,
) -> XiangqiPosition:
    return XiangqiPosition.from_fen(f"{placement} {turn} - - {halfmove} {fullmove}")


def apply(pos: XiangqiPosition, command: str) -> None:
    pos.apply_move(command)


def assert_invalid(pos: XiangqiPosition, command: str) -> None:
    before_fen = pos.fen()
    before_plies = pos.plies
    before_turn = pos.to_move
    with pytest.raises(InvalidMoveError):
        pos.apply_move(command)
    assert pos.fen() == before_fen
    assert pos.plies == before_plies
    assert pos.to_move == before_turn


def test_from_fen_round_trips_initial_and_custom_positions() -> None:
    initial = XiangqiPosition.from_fen(INITIAL_FEN)
    assert initial.fen() == INITIAL_FEN
    assert initial.initial_fen == INITIAL_FEN
    assert initial.plies == 0
    assert initial.to_move == "white"
    assert initial.result is None

    custom_fen = "4k4/9/9/9/9/4P4/9/9/9/4K4 b - - 3 7"
    custom = XiangqiPosition.from_fen(custom_fen)
    assert custom.fen() == custom_fen
    assert custom.to_move == "black"
    assert custom.plies == 0
    assert custom.result is None


@pytest.mark.parametrize(
    "fen",
    [
        "",
        "4k4/9/9/9/9/9/9/9/9/4K4 w - - 0",  # five fields
        "4k4/9/9/9/9/9/9/9/9/4K4 x - - 0 1",  # bad turn
        "4k4/9/9/9/9/9/9/9/9/4K4 w KQ - 0 1",  # bad placeholder
        "4k4/9/9/9/9/9/9/9/9/4K4 w - - a 1",  # non-integer counter
        "4k4/9/9/9/9/9/9/9/9/4K4 w - - -1 1",  # negative counter
        "4k4/9/9/9/9/9/9/9/9/4K4 w - - 0 -1",  # negative fullmove
        "4k4/9/9/9/9/9/9/9/4K4 w - - 0 1",  # nine ranks
        "4k4/9/9/9/9/9/9/9/9/9/4K4 w - - 0 1",  # eleven ranks
        "4k5/9/9/9/9/9/9/9/9/4K4 w - - 0 1",  # ten files
        "4k3/9/9/9/9/9/9/9/9/4K4 w - - 0 1",  # eight files
        "4x4/9/9/9/9/9/9/9/9/4K4 w - - 0 1",  # invalid piece
        "9/9/9/9/9/9/9/9/9/4K4 w - - 0 1",  # missing black general
        "4k4/9/9/9/9/9/9/9/9/9 w - - 0 1",  # missing red general
        "3kk4/9/9/9/9/9/9/9/9/4K4 w - - 0 1",  # two black generals
    ],
)
def test_from_fen_rejects_malformed_inputs(fen: str) -> None:
    with pytest.raises(ValueError):
        XiangqiPosition.from_fen(fen)


def test_general_moves_orthogonally_inside_palace() -> None:
    placement = "4k4/9/9/9/9/4P4/9/9/9/4K4"
    for illegal in ("e0e2", "e0d1", "e0c0"):
        assert_invalid(position(placement), illegal)
    pos = position(placement)
    apply(pos, "e0e1")
    assert pos.plies == 1
    assert pos.to_move == "black"
    apply(position(placement), "e0d0")


def test_generals_cannot_face_and_never_capture_each_other() -> None:
    blocked = position("4k4/9/9/9/9/4R4/9/9/9/4K4")
    assert_invalid(blocked, "e4d4")
    apply(blocked, "e4e5")

    facing = position("4k4/9/9/9/9/9/9/9/9/4K4")
    assert_invalid(facing, "e0e9")
    apply(facing, "e0d0")


def test_advisor_and_elephant_constraints() -> None:
    advisor = position("4k4/9/9/9/9/4P4/9/9/9/3AK4")
    apply(advisor, "d0e1")
    assert_invalid(position("4k4/9/9/9/9/4P4/9/9/9/3AK4"), "d0c1")

    elephant_eye = position("4k4/9/9/9/9/4P4/9/9/1P7/2B1K4")
    assert_invalid(elephant_eye, "c0a2")
    apply(elephant_eye, "c0e2")

    elephant_river = position("4k4/9/9/4P4/9/4B4/9/9/9/4K4")
    assert_invalid(elephant_river, "e4c6")
    apply(elephant_river, "e4c2")


def test_horse_leg_blocking_and_cannon_screen() -> None:
    horse = position("4k4/9/9/9/9/4P4/9/9/9/1NB1K4")
    assert_invalid(horse, "b0d1")
    apply(horse, "b0a2")

    cannon = position("4k4/9/9/9/n8/4P4/P8/9/9/C3K4")
    assert_invalid(cannon, "a0a4")
    assert_invalid(cannon, "a0a3")
    apply(cannon, "a0a2")
    apply(position("4k4/9/9/9/n8/4P4/P8/9/9/C3K4"), "a0a5")


def test_pawn_moves_forward_and_sideways_after_crossing_river() -> None:
    placement = "4k4/9/9/9/2P6/P3P4/9/9/9/4K4"
    apply(position(placement), "a4a5")
    assert_invalid(position(placement), "a4b4")
    apply(position(placement), "c5c6")
    apply(position(placement), "c5b5")
    apply(position(placement), "c5d5")
    assert_invalid(position(placement), "c5c4")


def test_checkmate_and_stalemate_adjudicate_after_one_move() -> None:
    mate = XiangqiPosition.from_fen(
        "rnbak1bn1/4a4/4c2cr/p1p1C1pCp/9/9/P1P1P1P1P/9/9/RNBAKABNR w - - 3 4"
    )
    mate.apply_move("h6h9")
    assert mate.result is not None
    assert mate.result.outcome is Outcome.WHITE_WIN
    assert mate.result.reason is TerminationReason.CHECKMATE
    assert mate.plies == 1

    terminal = XiangqiPosition.from_fen(mate.fen())
    assert terminal.result is None
    assert terminal.plies == 0

    stalemate = XiangqiPosition.from_fen("7CC/3k5/5R3/9/9/9/2P1P1P1P/9/9/1NBAKABNR w - - 3 17")
    stalemate.apply_move("f7e7")
    assert stalemate.result is not None
    assert stalemate.result.outcome is Outcome.WHITE_WIN
    assert stalemate.result.reason is TerminationReason.STALEMATE
    assert stalemate.plies == 1


def test_repetition_and_perpetual_check_from_fixtures() -> None:
    repetition = position("1n2k4/9/9/9/9/4P4/9/9/9/1N2K4")
    for command in (
        "b0c2",
        "b9c7",
        "c2b0",
        "c7b9",
        "b0c2",
        "b9c7",
        "c2b0",
        "c7b9",
    ):
        repetition.apply_move(command)
    assert repetition.result is not None
    assert repetition.result.outcome is Outcome.DRAW
    assert repetition.result.reason is TerminationReason.REPETITION
    assert repetition.plies == 8

    perpetual = XiangqiPosition.from_fen(
        "rnbakabnr/4C4/1c7/p1p1C3p/6p2/9/P1P1c1P1P/9/9/RNBAKABNR b - - 1 4"
    )
    for command in (
        "c9e7",
        "e8c8",
        "e7c5",
        "c8e8",
        "c5e7",
        "e8c8",
        "e7c5",
        "c8e8",
        "c5e7",
    ):
        perpetual.apply_move(command)
    assert perpetual.result is not None
    assert perpetual.result.outcome is Outcome.BLACK_WIN
    assert perpetual.result.reason is TerminationReason.PERPETUAL_CHECK
    assert perpetual.plies == 9
