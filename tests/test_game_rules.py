import pytest

from darkboard.domain import GameKind, Outcome
from darkboard.game_rules import (
    CHESS_INITIAL_FEN,
    CHESS_PROTOCOL_VERSION,
    CHESS_SYSTEM_PROMPT,
    GAME_SPECS,
    GO_INITIAL_FEN,
    GO_PROTOCOL_VERSION,
    GO_SYSTEM_PROMPT,
    XIANGQI_INITIAL_FEN,
    XIANGQI_PROTOCOL_VERSION,
    XIANGQI_SYSTEM_PROMPT,
    ChessRules,
    create_rules,
    game_spec,
)
from darkboard.go import GoPosition
from darkboard.xiangqi import INITIAL_FEN, XiangqiPosition


def test_game_kind_specs_are_registered_for_all_supported_kinds() -> None:
    assert tuple(GAME_SPECS) == (GameKind.CHESS, GameKind.XIANGQI, GameKind.GO)
    assert game_spec("chess").kind is GameKind.CHESS
    assert game_spec("xiangqi").kind is GameKind.XIANGQI
    assert game_spec("go").kind is GameKind.GO
    with pytest.raises(ValueError):
        game_spec("weiqi")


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
    assert spec.protocol_version == CHESS_PROTOCOL_VERSION == "darkboard-blind-chess-v2"
    assert spec.system_prompt == CHESS_SYSTEM_PROMPT
    assert spec.system_prompt == (
        "You are playing blind chess through a text referee.\n"
        "The game starts from the standard initial position. White moves first. "
        "You never receive a board,\n"
        "FEN, legal-move list, or position summary. Track the position from the dialogue.\n"
        "Reply with exactly one coordinate move such as e2e4, or e7e8q for a promotion, "
        "or resign.\n"
        "Do not use code fences, explanations, or any other text."
    )
    assert (
        spec.initial_fen
        == CHESS_INITIAL_FEN
        == ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")
    )
    assert spec.max_plies == 300
    assert (spec.board_rows, spec.board_columns) == (8, 8)
    assert spec.invalid_response_message == (
        "Invalid response. Reply with one legal coordinate move or resign."
    )
    assert spec.first_user_message("white") == (
        "You are White. White moves first. Submit your first move."
    )
    assert spec.opponent_move_message("black", "e2e4", introduce=True) == (
        "You are Black. Opponent move: e2e4. Submit your next move."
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
    assert spec.protocol_version == XIANGQI_PROTOCOL_VERSION == "darkboard-blind-xiangqi-v2"
    assert spec.system_prompt == XIANGQI_SYSTEM_PROMPT
    assert spec.system_prompt == (
        "You are playing blind xiangqi (Chinese chess) through a text referee.\n"
        "The game starts from the standard initial position. Red moves first. "
        "You never receive a board,\n"
        "FEN, legal-move list, or position summary. Track the position from the dialogue.\n"
        "Moves use ICCS coordinates: columns a to i from left to right seen from Red's side, "
        "and rows\n"
        "0 to 9 from Red's back rank (0) to Black's back rank (9).\n"
        "Reply with exactly one coordinate move such as h2e2 or b0c2, or resign.\n"
        "Do not use code fences, explanations, or any other text."
    )
    assert spec.initial_fen == XIANGQI_INITIAL_FEN == INITIAL_FEN
    assert spec.max_plies == 300
    assert (spec.board_rows, spec.board_columns) == (10, 9)
    assert spec.invalid_response_message == (
        "Invalid response. Reply with one legal coordinate move or resign."
    )
    assert spec.first_user_message("white") == (
        "You are Red. Red moves first. Submit your first move."
    )
    assert spec.opponent_move_message("black", "h2e2", introduce=True) == (
        "You are Black. Opponent move: h2e2. Submit your next move."
    )
    assert spec.opponent_move_message("black", "h2e2", introduce=False) == (
        "Opponent move: h2e2. Submit your next move."
    )


def test_go_spec_exposes_static_contract_without_rules_state() -> None:
    spec = game_spec(GameKind.GO)
    assert spec.label == "围棋"
    assert spec.side_label("white") == "黑方"
    assert spec.side_label("black") == "白方"
    assert spec.side_name("white") == "Black"
    assert spec.side_name("black") == "White"
    assert spec.outcome_label("white_win") == "黑方胜"
    assert spec.outcome_label("black_win") == "白方胜"
    assert spec.outcome_label("draw") == "和棋"
    assert spec.outcome_label(None) == "—"
    assert spec.protocol_version == GO_PROTOCOL_VERSION == "darkboard-blind-go-v2"
    assert spec.system_prompt == GO_SYSTEM_PROMPT
    assert spec.system_prompt == (
        "You are playing blind Go (weiqi) through a text referee.\n"
        "The game starts from the standard 19x19 empty board. Black moves first. "
        "You never receive a board,\n"
        "FEN, legal-move list, or position summary. Track the position from the dialogue.\n"
        "A coordinate names one intersection: a column letter from a to t (the letter i is "
        "skipped),\n"
        "left to right seen from Black's side, and a row number from 1 to 19, counted from "
        "Black's\n"
        "side at the bottom (1) to White's side at the top (19).\n"
        "Reply with exactly one move such as d4 or q16, or pass, or resign.\n"
        "Do not use code fences, explanations, or any other text."
    )
    assert spec.initial_fen == GO_INITIAL_FEN
    assert spec.initial_fen.split() == (["/".join(["." * 19] * 19)] + ["b", "0", "1"])
    assert spec.max_plies == 600
    assert (spec.board_rows, spec.board_columns) == (19, 19)
    assert spec.invalid_response_message == (
        "Invalid response. Reply with one legal coordinate move, pass, or resign."
    )
    assert spec.first_user_message("white") == (
        "You are Black. Black moves first. Submit your first move."
    )
    assert spec.opponent_move_message("black", "d4", introduce=True) == (
        "You are White. Opponent move: d4. Submit your next move."
    )
    assert spec.opponent_move_message("black", "pass", introduce=False) == (
        "Opponent move: pass. Submit your next move."
    )


@pytest.mark.parametrize(
    ("kind", "expected_type"),
    [
        (GameKind.CHESS, ChessRules),
        (GameKind.XIANGQI, XiangqiPosition),
        (GameKind.GO, GoPosition),
    ],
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
