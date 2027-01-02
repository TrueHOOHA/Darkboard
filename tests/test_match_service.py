import asyncio
from collections.abc import Sequence
from dataclasses import replace

import pytest

from darkboard.adjudication import AdjudicationError, verify_recorded_reason
from darkboard.match import (
    MatchEvent,
    MatchService,
    MatchStatus,
    Outcome,
    TerminationReason,
)
from darkboard.players import InfrastructureError, Message, TruncatedResponseError


class ScriptedPlayer:
    def __init__(self, responses: Sequence[str]) -> None:
        self._responses = iter(responses)

    async def respond(self, messages: Sequence[Message]) -> str:
        return next(self._responses)


class SlowPlayer:
    async def respond(self, messages: Sequence[Message]) -> str:
        await asyncio.sleep(0.01)
        return "e2e4"


class BrokenPlayer:
    async def respond(self, messages: Sequence[Message]) -> str:
        raise InfrastructureError("provider unavailable")


@pytest.mark.anyio
async def test_referee_awards_checkmate_win() -> None:
    result = await MatchService(
        white=ScriptedPlayer(["f2f3", "g2g4"]),
        black=ScriptedPlayer(["e7e5", "d8h4"]),
    ).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.CHECKMATE
    assert result.plies == 4
    move_events = [event for event in result.events if event.kind == "move"]
    assert [event.move_uci for event in move_events] == [
        "f2f3",
        "e7e5",
        "g2g4",
        "d8h4",
    ]
    assert [event.side_to_move for event in move_events] == [
        "black",
        "white",
        "black",
        "white",
    ]
    assert all((event.board_rows, event.board_columns) == (8, 8) for event in move_events)
    assert result.events[-1].side_to_move is None


@pytest.mark.anyio
async def test_referee_allows_one_retry_after_an_illegal_response() -> None:
    result = await MatchService(
        white=ScriptedPlayer(["not-a-move", "f2f3", "g2g4"]),
        black=ScriptedPlayer(["e7e5", "d8h4"]),
    ).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.BLACK_WIN
    invalid_events = [event for event in result.events if event.kind == "invalid_response"]
    assert len(invalid_events) == 1
    assert invalid_events[0].content == "not-a-move"


@pytest.mark.anyio
async def test_referee_forfeits_second_consecutive_illegal_response() -> None:
    result = await MatchService(
        white=ScriptedPlayer(["e2e5", "still-not-legal"]),
        black=ScriptedPlayer([]),
    ).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.ILLEGAL_MOVES
    assert result.plies == 0


@pytest.mark.anyio
async def test_player_can_resign() -> None:
    result = await MatchService(
        white=ScriptedPlayer(["resign"]),
        black=ScriptedPlayer([]),
    ).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.RESIGNATION
    assert result.plies == 0


@pytest.mark.anyio
async def test_player_timeout_is_a_forfeit() -> None:
    result = await MatchService(
        white=SlowPlayer(),
        black=ScriptedPlayer([]),
        timeout_seconds=0.001,
    ).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.TIMEOUT
    assert result.plies == 0


@pytest.mark.anyio
async def test_infrastructure_failure_does_not_create_a_winner() -> None:
    result = await MatchService(
        white=BrokenPlayer(),
        black=ScriptedPlayer([]),
    ).run()

    assert result.status is MatchStatus.INVALID
    assert result.outcome is None
    assert result.reason is TerminationReason.INFRASTRUCTURE
    assert result.plies == 0


@pytest.mark.anyio
async def test_empty_response_is_a_refusal_forfeit() -> None:
    result = await MatchService(
        white=ScriptedPlayer([""]),
        black=ScriptedPlayer([]),
    ).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.REFUSAL
    assert result.plies == 0


class TruncatedPlayer:
    async def respond(self, messages: Sequence[Message]) -> str:
        raise TruncatedResponseError(
            "Provider response reached max_tokens=256 before returning a formal response."
        )


@pytest.mark.anyio
async def test_token_limit_truncation_is_recorded_before_refusal_forfeit() -> None:
    result = await MatchService(
        white=TruncatedPlayer(),
        black=ScriptedPlayer([]),
    ).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.REFUSAL
    assert result.plies == 0
    truncated = [event for event in result.events if event.kind == "truncated_response"]
    assert len(truncated) == 1
    assert truncated[0].actor == "white"
    assert "max_tokens=256" in truncated[0].content
    assert result.events[-1].content == "completed:refusal"


@pytest.mark.anyio
async def test_dialogues_keep_players_blind_and_separate() -> None:
    result = await MatchService(
        white=ScriptedPlayer(["e2e5", "f2f3", "g2g4"]),
        black=ScriptedPlayer(["e7e5", "d8h4"]),
    ).run()

    for dialogue in (result.white_dialogue, result.black_dialogue):
        text = "\n".join(message.content for message in dialogue)
        assert "rnbqkbnr/" not in text
        assert "FEN:" not in text
        assert "Legal moves:" not in text
        assert "♙" not in text

    black_text = "\n".join(message.content for message in result.black_dialogue)
    assert "You are White." not in black_text
    assert "Opponent move: f2f3." in black_text
    assert "Opponent move: g2g4." in black_text


@pytest.mark.anyio
async def test_referee_streams_the_complete_public_event_log() -> None:
    observed = []
    service = MatchService(
        white=ScriptedPlayer(["f2f3", "g2g4"]),
        black=ScriptedPlayer(["e7e5", "d8h4"]),
        on_event=observed.append,
    )

    result = await service.run()

    assert tuple(observed) == result.events[:-1]
    assert [event.role for event in observed[:2]] == ["system", "system"]
    assert result.events[-1].kind == "status"
    assert result.terminal_event == result.events[-1]
    assert all(event.kind != "status" for event in observed)


@pytest.mark.anyio
async def test_null_move_is_not_accepted_as_coordinate_chess() -> None:
    result = await MatchService(
        white=ScriptedPlayer(["0000", "0000"]),
        black=ScriptedPlayer([]),
    ).run()

    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.ILLEGAL_MOVES
    assert result.plies == 0


@pytest.mark.anyio
async def test_move_limit_produces_a_draw() -> None:
    result = await MatchService(
        white=ScriptedPlayer(["e2e4"]),
        black=ScriptedPlayer([]),
        max_plies=1,
    ).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.DRAW
    assert result.reason is TerminationReason.MOVE_LIMIT
    assert result.plies == 1


XIANGQI_CHECKMATE = (
    ["b2b6", "b6e6", "h2h6", "h6h9"],
    ["b7e7", "f9e8", "i9i7"],
)
XIANGQI_STALEMATE = (
    [
        "b2b9",
        "h2h9",
        "b9b6",
        "b6e6",
        "a0a3",
        "a3a6",
        "a6a9",
        "e6i6",
        "a9c9",
        "c9c5",
        "c5i5",
        "i5g5",
        "g5g9",
        "g9f9",
        "f9f7",
        "i6i9",
        "f7e7",
    ],
    [
        "b7b6",
        "h7b7",
        "b7a7",
        "a7a3",
        "c6c5",
        "i6i5",
        "i9i6",
        "d9e8",
        "e8d9",
        "d9e8",
        "g6g5",
        "e8f7",
        "e9d9",
        "d9d8",
        "d8d9",
        "d9d8",
    ],
)
XIANGQI_REPETITION = (
    ["b0c2", "c2b0", "b0c2", "c2b0"],
    ["b9c7", "c7b9", "b9c7", "c7b9"],
)
XIANGQI_PERPETUAL_CHECK = (
    [
        "b2b6",
        "h2h8",
        "b6e6",
        "h8e8",
        "e8c8",
        "c8e8",
        "e8c8",
        "c8e8",
    ],
    ["h7e7", "g6g5", "e7e3", "c9e7", "e7c5", "c5e7", "e7c5", "c5e7"],
)


def xiangqi_service(
    white_moves: list[str],
    black_moves: list[str],
    *,
    max_plies: int = 300,
) -> MatchService:
    return MatchService(
        white=ScriptedPlayer(white_moves),
        black=ScriptedPlayer(black_moves),
        game_kind="xiangqi",
        max_plies=max_plies,
    )


@pytest.mark.anyio
async def test_xiangqi_referee_awards_checkmate_for_red() -> None:
    result = await xiangqi_service(*XIANGQI_CHECKMATE).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.WHITE_WIN
    assert result.reason is TerminationReason.CHECKMATE
    assert result.plies == 7
    move_events = [event for event in result.events if event.kind == "move"]
    assert [event.move_uci for event in move_events] == [
        "b2b6",
        "b7e7",
        "b6e6",
        "f9e8",
        "h2h6",
        "i9i7",
        "h6h9",
    ]
    assert [event.side_to_move for event in move_events] == [
        "black",
        "white",
        "black",
        "white",
        "black",
        "white",
        "black",
    ]
    for event in move_events:
        assert event.san is None
        assert event.fen is not None
        assert len(event.fen.split(" ")) == 6
        assert len(event.fen.split(" ")[0].split("/")) == 10
        assert (event.board_rows, event.board_columns) == (10, 9)
    assert result.events[-1].content == "completed:checkmate"


@pytest.mark.anyio
async def test_xiangqi_referee_awards_stalemate_as_loss() -> None:
    result = await xiangqi_service(*XIANGQI_STALEMATE).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.WHITE_WIN
    assert result.reason is TerminationReason.STALEMATE
    assert result.plies == 33
    assert result.events[-1].content == "completed:stalemate"


@pytest.mark.anyio
async def test_xiangqi_referee_draws_on_threefold_repetition() -> None:
    result = await xiangqi_service(*XIANGQI_REPETITION).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.DRAW
    assert result.reason is TerminationReason.REPETITION
    assert result.plies == 8
    assert result.events[-1].content == "completed:repetition"


@pytest.mark.anyio
async def test_xiangqi_referee_awards_perpetual_check_loss() -> None:
    result = await xiangqi_service(*XIANGQI_PERPETUAL_CHECK).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.PERPETUAL_CHECK
    assert result.plies == 16
    assert result.events[-1].content == "completed:perpetual_check"


@pytest.mark.anyio
async def test_xiangqi_dialogues_keep_players_blind_and_identify_sides() -> None:
    result = await xiangqi_service(*XIANGQI_CHECKMATE).run()

    red_text = "\n".join(message.content for message in result.white_dialogue)
    black_text = "\n".join(message.content for message in result.black_dialogue)
    for text in (red_text, black_text):
        assert "blind xiangqi" in text
        assert "Red moves first" in text
        assert "ICCS coordinates" in text
        assert "Red's back rank (0) to Black's back rank (9)" in text
        assert "rnbakabnr/" not in text
        assert "FEN:" not in text
        assert "Legal moves:" not in text
        assert "楚河" not in text
        assert "帅" not in text
        assert "将" not in text
    assert result.white_dialogue[1].content == (
        "You are Red. Red moves first. Submit your first move."
    )
    assert result.black_dialogue[1].content == (
        "You are Black. Opponent move: b2b6. Submit your next move."
    )
    assert result.black_dialogue[3].content == ("Opponent move: b6e6. Submit your next move.")
    assert "You are Red." not in black_text


@pytest.mark.anyio
@pytest.mark.parametrize(
    "illegal",
    [
        "e0e2",  # general cannot move two ranks
        "d0c1",  # advisor cannot leave the palace
        "b0d1",  # horse leg b0->c0 is blocked by own elephant
        "b2b8",  # cannon cannot jump without capturing
        "a3a2",  # pawn cannot move backward
        "e0e9",  # king cannot be captured by flying general
        "h7e7",  # black piece on Red's turn
        "H2E2",  # coordinates must be lowercase
        "h2e2 please",  # extra text is rejected
        "```\nh2e2\n```",  # code fences are rejected
        "炮二平五",  # Chinese notation is rejected
        "not-a-move",
    ],
)
async def test_xiangqi_illegal_response_gets_one_retry(illegal: str) -> None:
    result = await xiangqi_service(
        [illegal, "h2e2"],
        ["resign"],
    ).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.WHITE_WIN
    assert result.reason is TerminationReason.RESIGNATION
    assert result.plies == 1
    invalid = [event for event in result.events if event.kind == "invalid_response"]
    assert len(invalid) == 1
    assert invalid[0].content == illegal
    assert result.events[-1].content == "completed:resignation"


@pytest.mark.anyio
async def test_xiangqi_second_consecutive_illegal_response_forfeits() -> None:
    result = await xiangqi_service(
        ["e0e2", "still-not-legal"],
        [],
    ).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.ILLEGAL_MOVES
    assert result.plies == 0


@pytest.mark.anyio
async def test_xiangqi_elephant_eye_cannot_be_blocked() -> None:
    result = await xiangqi_service(
        ["b2b1", "c0a2", "c0e2"],
        ["b9c7", "resign"],
    ).run()

    assert result.outcome is Outcome.WHITE_WIN
    assert result.reason is TerminationReason.RESIGNATION
    assert result.plies == 3
    invalid = [event for event in result.events if event.kind == "invalid_response"]
    assert [event.content for event in invalid] == ["c0a2"]


@pytest.mark.anyio
async def test_xiangqi_elephant_cannot_cross_river() -> None:
    result = await xiangqi_service(
        ["c0e2", "e2c4", "c4e6", "c4e2"],
        ["b9c7", "c7b9", "resign"],
    ).run()

    assert result.outcome is Outcome.WHITE_WIN
    assert result.reason is TerminationReason.RESIGNATION
    assert result.plies == 5
    invalid = [event for event in result.events if event.kind == "invalid_response"]
    assert [event.content for event in invalid] == ["c4e6"]


@pytest.mark.anyio
async def test_xiangqi_generals_cannot_face_each_other() -> None:
    result = await xiangqi_service(
        ["e3e4", "e4e5", "e5d5", "e5e6"],
        ["e6e5", "b9c7", "resign"],
    ).run()

    assert result.outcome is Outcome.WHITE_WIN
    assert result.reason is TerminationReason.RESIGNATION
    assert result.plies == 5
    invalid = [event for event in result.events if event.kind == "invalid_response"]
    assert [event.content for event in invalid] == ["e5d5"]
    # Red's pawn crossed the river and moved sideways on its retry path.
    assert any(event.kind == "move" and event.move_uci == "e5e6" for event in result.events)


@pytest.mark.anyio
async def test_xiangqi_move_limit_produces_a_draw() -> None:
    result = await xiangqi_service(["h2e2"], [], max_plies=1).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.DRAW
    assert result.reason is TerminationReason.MOVE_LIMIT
    assert result.plies == 1
    move_event = next(event for event in result.events if event.kind == "move")
    assert move_event.move_uci == "h2e2"
    assert move_event.san is None
    assert move_event.fen == (
        "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C2C4/9/RNBAKABNR b - - 1 1"
    )


@pytest.mark.anyio
async def test_xiangqi_natural_terminal_takes_priority_over_move_limit() -> None:
    checkmate = await xiangqi_service(*XIANGQI_CHECKMATE, max_plies=7).run()
    assert checkmate.outcome is Outcome.WHITE_WIN
    assert checkmate.reason is TerminationReason.CHECKMATE

    repetition = await xiangqi_service(*XIANGQI_REPETITION, max_plies=8).run()
    assert repetition.outcome is Outcome.DRAW
    assert repetition.reason is TerminationReason.REPETITION


def go_service(
    white_moves: list[str],
    black_moves: list[str],
    *,
    max_plies: int | None = None,
) -> MatchService:
    return MatchService(
        white=ScriptedPlayer(white_moves),
        black=ScriptedPlayer(black_moves),
        game_kind="go",
        max_plies=max_plies,
    )


@pytest.mark.anyio
async def test_go_referee_scores_after_two_consecutive_passes() -> None:
    result = await go_service(["pass"], ["pass"]).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.SCORING
    assert result.plies == 2
    move_events = [event for event in result.events if event.kind == "move"]
    assert [event.move_uci for event in move_events] == ["pass", "pass"]
    assert [event.side_to_move for event in move_events] == ["black", "white"]
    for event in move_events:
        assert event.san is None
        assert event.fen is not None
        assert (event.board_rows, event.board_columns) == (19, 19)
        parts = event.fen.split()
        assert len(parts) == 4
        assert len(parts[0].split("/")) == 19
        assert parts[2:] == ["0", "1"]
    assert result.events[-1].content == "completed:scoring"


@pytest.mark.anyio
async def test_go_referee_records_coordinates_pass_and_snapshots() -> None:
    result = await go_service(["d4", "pass"], ["q16", "pass"]).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.SCORING
    assert result.plies == 4
    move_events = [event for event in result.events if event.kind == "move"]
    assert [event.move_uci for event in move_events] == ["d4", "q16", "pass", "pass"]
    assert [event.fen.split()[1] for event in move_events if event.fen] == ["w", "b", "w", "b"]
    assert all(event.san is None for event in move_events)
    passed = [event for event in move_events if event.move_uci == "pass"]
    assert passed[0].fen is not None and passed[1].fen is not None
    assert passed[0].fen.split()[0] == passed[1].fen.split()[0]


@pytest.mark.anyio
async def test_go_dialogues_keep_players_blind_and_identify_sides() -> None:
    result = await go_service(["d4", "a1", "pass"], ["pass", "pass"]).run()

    black_player_text = "\n".join(message.content for message in result.white_dialogue)
    white_player_text = "\n".join(message.content for message in result.black_dialogue)
    for text in (black_player_text, white_player_text):
        assert "blind Go" in text
        assert "19x19" in text
        assert "Black moves first" in text
        assert "the letter i is skipped" in text
        assert "left to right seen from Black's side" in text
        assert "side at the bottom (1) to White's side at the top (19)" in text
        assert "FEN:" not in text
        assert "Legal moves:" not in text
        assert "..................." not in text
    assert result.white_dialogue[1].content == (
        "You are Black. Black moves first. Submit your first move."
    )
    assert result.black_dialogue[1].content == (
        "You are White. Opponent move: d4. Submit your next move."
    )
    assert "Opponent move: a1. Submit your next move." in white_player_text
    assert "Opponent move: pass. Submit your next move." in black_player_text
    assert "You are Black." not in white_player_text


@pytest.mark.anyio
async def test_go_illegal_response_retry_mentions_pass() -> None:
    result = await go_service(["i5", "d4"], ["resign"]).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.WHITE_WIN
    assert result.reason is TerminationReason.RESIGNATION
    assert result.plies == 1
    invalid = [event for event in result.events if event.kind == "invalid_response"]
    assert [event.content for event in invalid] == ["i5"]
    black_dialogue = [message.content for message in result.white_dialogue]
    assert (
        "Invalid response. Reply with one legal coordinate move, pass, or resign." in black_dialogue
    )


@pytest.mark.anyio
async def test_go_empty_response_timeout_and_infrastructure_errors() -> None:
    refused = await go_service([""], []).run()
    assert refused.outcome is Outcome.BLACK_WIN
    assert refused.reason is TerminationReason.REFUSAL
    assert refused.plies == 0

    timed_out = await MatchService(
        white=SlowPlayer(),
        black=ScriptedPlayer([]),
        game_kind="go",
        timeout_seconds=0.001,
    ).run()
    assert timed_out.outcome is Outcome.BLACK_WIN
    assert timed_out.reason is TerminationReason.TIMEOUT

    invalid = await MatchService(
        white=BrokenPlayer(),
        black=ScriptedPlayer([]),
        game_kind="go",
    ).run()
    assert invalid.status is MatchStatus.INVALID
    assert invalid.outcome is None
    assert invalid.reason is TerminationReason.INFRASTRUCTURE


@pytest.mark.anyio
async def test_go_second_consecutive_illegal_response_forfeits() -> None:
    result = await go_service(["i5", "i5"], []).run()

    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.ILLEGAL_MOVES
    assert result.plies == 0


@pytest.mark.anyio
async def test_go_scoring_takes_priority_over_move_limit() -> None:
    result = await go_service(["pass"], ["pass"], max_plies=2).run()

    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.SCORING


@pytest.mark.anyio
async def test_go_default_move_limit_is_600() -> None:
    columns = "abcdefghjklmnopqrst"
    white_stones = [f"{columns[index % 19]}{index // 19 + 1}" for index in range(300)]
    result = await go_service(["pass"] * 300, white_stones).run()

    assert result.status is MatchStatus.COMPLETED
    assert result.outcome is Outcome.DRAW
    assert result.reason is TerminationReason.MOVE_LIMIT
    assert result.plies == 600


@pytest.mark.anyio
async def test_xiangqi_timeout_forfeits_like_chess() -> None:
    result = await MatchService(
        white=SlowPlayer(),
        black=ScriptedPlayer([]),
        game_kind="xiangqi",
        timeout_seconds=0.001,
    ).run()
    assert result.outcome is Outcome.BLACK_WIN
    assert result.reason is TerminationReason.TIMEOUT


@pytest.mark.anyio
async def test_chess_prompt_and_messages_identify_both_sides() -> None:
    result = await MatchService(
        white=ScriptedPlayer(["e2e4"]),
        black=ScriptedPlayer(["resign"]),
    ).run()

    assert result.white_dialogue[0].content == (
        "You are playing blind chess through a text referee.\n"
        "The game starts from the standard initial position. White moves first. "
        "You never receive a board,\n"
        "FEN, legal-move list, or position summary. Track the position from the dialogue.\n"
        "Reply with exactly one coordinate move such as e2e4, or e7e8q for a promotion, "
        "or resign.\n"
        "Do not use code fences, explanations, or any other text."
    )
    assert result.white_dialogue[1].content == (
        "You are White. White moves first. Submit your first move."
    )
    assert result.black_dialogue[1].content == (
        "You are Black. Opponent move: e2e4. Submit your next move."
    )


class IllegalThenSlowPlayer:
    async def respond(self, messages: Sequence[Message]) -> str:
        if not messages[-1].content.startswith("Invalid response."):
            return "e2e5"
        await asyncio.sleep(0.01)
        return "e2e4"


class IllegalThenTruncatedPlayer:
    async def respond(self, messages: Sequence[Message]) -> str:
        if not messages[-1].content.startswith("Invalid response."):
            return "e2e5"
        raise TruncatedResponseError("Provider response reached max_tokens=256.")


@pytest.mark.anyio
async def test_recorded_events_back_every_termination_reason() -> None:
    results = [
        await MatchService(white=ScriptedPlayer(["resign"]), black=ScriptedPlayer([])).run(),
        await MatchService(white=ScriptedPlayer(["e2e4"]), black=ScriptedPlayer(["resign"])).run(),
        await MatchService(
            white=ScriptedPlayer(["e2e5", "still-not-legal"]), black=ScriptedPlayer([])
        ).run(),
        await MatchService(white=ScriptedPlayer([""]), black=ScriptedPlayer([])).run(),
        await MatchService(white=TruncatedPlayer(), black=ScriptedPlayer([])).run(),
        await MatchService(
            white=SlowPlayer(), black=ScriptedPlayer([]), timeout_seconds=0.001
        ).run(),
        await MatchService(
            white=ScriptedPlayer(["f2f3", "g2g4"]),
            black=ScriptedPlayer(["e7e5", "d8h4"]),
        ).run(),
        # An illegal retry in an earlier turn, then a forfeit.
        await MatchService(
            white=ScriptedPlayer(["e2e5", "e2e4"]), black=ScriptedPlayer(["resign"])
        ).run(),
        # An illegal response, then each way of ending the match on the retry.
        await MatchService(
            white=ScriptedPlayer(["e2e5", "resign"]), black=ScriptedPlayer(["e2e4"])
        ).run(),
        await MatchService(
            white=ScriptedPlayer(["e2e5", ""]), black=ScriptedPlayer(["e2e4"])
        ).run(),
        await MatchService(
            white=IllegalThenSlowPlayer(),
            black=ScriptedPlayer(["e2e4"]),
            timeout_seconds=0.001,
        ).run(),
        await MatchService(
            white=IllegalThenTruncatedPlayer(), black=ScriptedPlayer(["e2e4"])
        ).run(),
    ]

    for result in results:
        verify_recorded_reason(result.events, result.reason)
        wrong_reason = (
            TerminationReason.TIMEOUT
            if result.reason is TerminationReason.REFUSAL
            else TerminationReason.REFUSAL
        )
        with pytest.raises(AdjudicationError):
            verify_recorded_reason(result.events, wrong_reason)


@pytest.mark.anyio
async def test_recorded_forfeit_evidence_is_rejected_when_forged_after_a_retry() -> None:
    result = await MatchService(
        white=ScriptedPlayer(["e2e5", "e2e4"]), black=ScriptedPlayer(["resign"])
    ).run()
    verify_recorded_reason(result.events, result.reason)

    # The side that just moved cannot be the side that resigned.
    forged = tuple(
        replace(event, actor="white") if event.kind == "resignation" else event
        for event in result.events
    )
    with pytest.raises(AdjudicationError):
        verify_recorded_reason(forged, result.reason)


def test_recorded_forfeit_evidence_must_come_from_the_side_to_move() -> None:
    events = (
        MatchEvent(sequence=1, kind="move", actor="white", content="e2e4", move_uci="e2e4"),
        MatchEvent(sequence=2, kind="resignation", actor="white", content="resign"),
        MatchEvent(sequence=3, kind="status", actor="referee", content="completed:resignation"),
    )

    with pytest.raises(AdjudicationError):
        verify_recorded_reason(events, TerminationReason.RESIGNATION)


def test_recorded_reason_must_match_the_terminal_status_event() -> None:
    events = (
        MatchEvent(sequence=1, kind="timeout", actor="white", content="Player response timed out."),
        MatchEvent(sequence=2, kind="status", actor="referee", content="completed:timeout"),
    )

    with pytest.raises(AdjudicationError):
        verify_recorded_reason(events, TerminationReason.REFUSAL)


@pytest.mark.anyio
async def test_xiangqi_empty_response_and_infrastructure_failure_keep_protocol() -> None:
    refused = await xiangqi_service([""], []).run()
    assert refused.outcome is Outcome.BLACK_WIN
    assert refused.reason is TerminationReason.REFUSAL

    class BrokenPlayer:
        async def respond(self, messages: Sequence[Message]) -> str:
            raise InfrastructureError("provider unavailable")

    invalid = await MatchService(
        white=BrokenPlayer(),
        black=ScriptedPlayer([]),
        game_kind="xiangqi",
    ).run()
    assert invalid.status is MatchStatus.INVALID
    assert invalid.outcome is None
    assert invalid.reason is TerminationReason.INFRASTRUCTURE
