import asyncio
from collections.abc import Sequence

import pytest

from darkboard.match import MatchService, MatchStatus, Outcome, TerminationReason
from darkboard.players import InfrastructureError, Message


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
    assert [event.move_uci for event in result.events if event.kind == "move"] == [
        "f2f3",
        "e7e5",
        "g2g4",
        "d8h4",
    ]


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

    assert tuple(observed) == result.events
    assert [event.role for event in observed[:2]] == ["system", "system"]
    assert observed[-1].kind == "status"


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
