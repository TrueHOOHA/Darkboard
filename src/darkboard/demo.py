import asyncio
from collections.abc import Sequence

from darkboard.players import Message


class ScriptedPlayer:
    """A deterministic test player; it receives the same blind dialogue as real players."""

    def __init__(self, script: str) -> None:
        self._responses = iter(
            line.strip() for line in script.splitlines() if line.strip()
        )

    async def respond(self, messages: Sequence[Message]) -> str:
        while True:
            response = next(self._responses, "")
            if response.startswith("wait:"):
                try:
                    delay = float(response.removeprefix("wait:"))
                except ValueError:
                    return response
                await asyncio.sleep(delay)
                continue
            return response
