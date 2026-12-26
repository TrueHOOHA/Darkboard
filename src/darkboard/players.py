from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Message:
    role: str
    content: str


class InfrastructureError(Exception):
    """A provider, transport, or configuration failure outside the AI's control."""


class TruncatedResponseError(Exception):
    """The provider stopped at the token limit before returning a formal response."""


class AIPlayer(Protocol):
    async def respond(self, messages: Sequence[Message]) -> str:
        """Return the player's formal text response for its private dialogue."""
        ...
