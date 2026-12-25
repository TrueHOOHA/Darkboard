from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Message:
    role: str
    content: str


class InfrastructureError(Exception):
    """A provider, transport, or configuration failure outside the AI's control."""


class AIPlayer(Protocol):
    async def respond(self, messages: Sequence[Message]) -> str:
        """Return the player's formal text response for its private dialogue."""
        ...
