import pytest

from darkboard.domain import GameKind, Outcome
from darkboard.game_rules import (
    CHESS_INITIAL_FEN,
    CHESS_PROTOCOL_VERSION,
    CHESS_SYSTEM_PROMPT,
    GAME_SPECS,
    XIANGQI_INITIAL_FEN,
    XIANGQI_PROTOCOL_VERSION,
    XIANGQI_SYSTEM_PROMPT,
    ChessRules,
    create_rules,
    game_spec,
)
from darkboard.xiangqi import INITIAL_FEN, XiangqiPosition


def test_game_kind_specs_are_registered_for_both_supported_kinds() -> None:
    assert tuple(GAME_SPECS) == (GameKind.CHESS, GameKind.XIANGQI)
    assert game_spec("chess").kind is GameKind.CHESS
    assert game_spec("xiangqi").kind is GameKind.XIANGQI
    with pytest.raises(ValueError):
        game_spec("go")


def test_chess_spec_exposes_static_contract_without_rules_state() -> None:
    spec = game_spec(GameKind.CHESS)
    assert spec.label == "国际象棋"
    assert spec.side_label("white") == "白方"
    assert spec.side_label("black") == "黑方"
    assert spec.side_name("white") == "White"
    assert spec.side_name("black") == "Black"
    assert spec.outcome_label(Outcome.WHITE_WIN) == "白方胜"
    assert spec.outcome_label("black_win") == "黑方胜"
    assert spec.outcome_label(Outcome.DRAW) == "和棋"
    assert spec.outcome_label(None) == "—"
    assert spec.protocol_version == CHESS_PROTOCOL_VERSION == "darkboard-blind-chess-v1"
    assert spec.system_prompt == CHESS_SYSTEM_PROMPT
    assert spec.system_prompt == (
        "You are playing blind chess through a text referee.\n"
        "The game starts from the standard initial position. You never receive a board,\n"
        "FEN, legal-move list, or position summary. Track the position from the dialogue.\n"
        "Reply with exactly one coordinate move such as e2e4 or e7e8q, or resign.\n"
        "Do not use code fences, explanations, or any other text."
    )
    assert (
        spec.initial_fen
        == CHESS_INITIAL_FEN
        == ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")
    )
    assert spec.first_user_message("white") == (
        "You are White. The game is ready. Submit your first move."
    )
    assert spec.opponent_move_message("black", "e2e4", introduce=True) == (
        "Opponent move: e2e4. Submit your next move."
    )
    assert spec.opponent_move_message("black", "e2e4", introduce=False) == (
        "Opponent move: e2e4. Submit your next move."
    )


def test_xiangqi_spec_exposes_static_contract_without_rules_state() -> None:
    spec = game_spec(GameKind.XIANGQI)
    assert spec.label == "中国象棋"
    assert spec.side_label("white") == "红方"
    assert spec.side_label("black") == "黑方"
    assert spec.side_name("white") == "Red"
    assert spec.side_name("black") == "Black"
    assert spec.outcome_label("white_win") == "红方胜"
    assert spec.outcome_label(Outcome.BLACK_WIN) == "黑方胜"
    assert spec.outcome_label("draw") == "和棋"
    assert spec.outcome_label(None) == "—"
    assert spec.protocol_version == XIANGQI_PROTOCOL_VERSION == "darkboard-blind-xiangqi-v1"
    assert spec.system_prompt == XIANGQI_SYSTEM_PROMPT
    assert spec.system_prompt == (
        "You are playing blind xiangqi (Chinese chess) through a text referee.\n"
        "The game starts from the standard initial position. Red moves first. "
        "You never receive a board,\n"
        "FEN, legal-move list, or position summary. Track the position from the dialogue.\n"
        "Reply with exactly one coordinate move such as h2e2 or b0c2, or resign.\n"
        "Do not use code fences, explanations, or any other text."
    )
    assert spec.initial_fen == XIANGQI_INITIAL_FEN == INITIAL_FEN
    assert spec.first_user_message("white") == (
        "You are Red. Red moves first. Submit your first move."
    )
    assert spec.opponent_move_message("black", "h2e2", introduce=True) == (
        "You are Black. Opponent move: h2e2. Submit your next move."
    )
    assert spec.opponent_move_message("black", "h2e2", introduce=False) == (
        "Opponent move: h2e2. Submit your next move."
    )


@pytest.mark.parametrize(
    ("kind", "expected_type"),
    [(GameKind.CHESS, ChessRules), (GameKind.XIANGQI, XiangqiPosition)],
)
def test_create_rules_returns_minimal_initial_state_for_each_kind(
    kind: GameKind, expected_type: type[object]
) -> None:
    rules = create_rules(kind)
    assert isinstance(rules, expected_type)
    assert rules.plies == 0
    assert rules.to_move == "white"
    assert rules.automatic_result() is None


def test_spec_side_helpers_reject_unknown_actors() -> None:
    spec = game_spec(GameKind.CHESS)
    with pytest.raises(ValueError):
        spec.side_label("red")
    with pytest.raises(ValueError):
        spec.side_name("red")
