from collections.abc import Sequence

import httpx

from darkboard.players import InfrastructureError, Message, TruncatedResponseError

_INVALID_RESPONSE = "Provider returned an invalid chat completion response."
DEFAULT_MAX_TOKENS = 2048


class OpenAICompatiblePlayer:
    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        temperature: float | None = 0.0,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._model = model
        self._api_key = api_key
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._client = httpx.AsyncClient(transport=transport, timeout=None)

    async def respond(self, messages: Sequence[Message]) -> str:
        payload = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "max_tokens": self._max_tokens,
        }
        if self._temperature is not None:
            payload["temperature"] = self._temperature
        try:
            response = await self._client.post(
                self._url,
                json=payload,
                headers={"Authorization": f"Bearer {self._api_key}"},
            )
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise InfrastructureError(
                f"Provider request failed ({type(error).__name__})."
            ) from None
        if not response.is_success:
            raise InfrastructureError(f"Provider returned HTTP {response.status_code}.")
        try:
            data = response.json()
        except ValueError:
            raise InfrastructureError(_INVALID_RESPONSE) from None
        if not isinstance(data, dict):
            raise InfrastructureError(_INVALID_RESPONSE)
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise InfrastructureError(_INVALID_RESPONSE)
        choice = choices[0]
        if not isinstance(choice, dict):
            raise InfrastructureError(_INVALID_RESPONSE)
        finish_reason = choice.get("finish_reason")
        message = choice.get("message")
        if not isinstance(message, dict):
            raise InfrastructureError(_INVALID_RESPONSE)
        if message.get("refusal"):
            return ""
        content = message.get("content")
        if content is None:
            if finish_reason == "length":
                raise self._truncated_error()
            return ""
        if not isinstance(content, str):
            raise InfrastructureError(_INVALID_RESPONSE)
        if finish_reason == "length" and not content.strip():
            raise self._truncated_error()
        return content

    def _truncated_error(self) -> TruncatedResponseError:
        return TruncatedResponseError(
            f"Provider response reached max_tokens={self._max_tokens} "
            "before returning a formal response."
        )

    async def close(self) -> None:
        await self._client.aclose()
