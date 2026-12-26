import json

import httpx
import pytest

from darkboard.openai_player import DEFAULT_MAX_TOKENS, OpenAICompatiblePlayer
from darkboard.players import InfrastructureError, Message, TruncatedResponseError


@pytest.mark.anyio
async def test_respond_posts_full_dialogue_and_generation_parameters() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "e2e4"}}]},
        )

    player = OpenAICompatiblePlayer(
        model="gpt-test",
        api_key="sk-test-secret",
        base_url="https://provider.example/v1/",
        temperature=0.25,
        max_tokens=64,
        transport=httpx.MockTransport(handler),
    )
    messages = (
        Message("system", "You are playing blind chess."),
        Message("user", "You are White. Submit your first move."),
        Message("assistant", "e2e4"),
        Message("user", "Opponent move: e7e5. Submit your next move."),
    )

    reply = await player.respond(messages)
    await player.close()

    assert reply == "e2e4"
    assert len(captured) == 1
    request = captured[0]
    assert request.method == "POST"
    assert str(request.url) == "https://provider.example/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer sk-test-secret"
    assert request.headers["content-type"] == "application/json"
    assert json.loads(request.content) == {
        "model": "gpt-test",
        "messages": [
            {"role": "system", "content": "You are playing blind chess."},
            {"role": "user", "content": "You are White. Submit your first move."},
            {"role": "assistant", "content": "e2e4"},
            {"role": "user", "content": "Opponent move: e7e5. Submit your next move."},
        ],
        "temperature": 0.25,
        "max_tokens": 64,
    }


@pytest.mark.anyio
async def test_refusal_field_returns_empty_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "refusal": "I cannot help with that.",
                        }
                    }
                ]
            },
        )

    player = OpenAICompatiblePlayer(
        model="gpt-test",
        api_key="sk-test-secret",
        transport=httpx.MockTransport(handler),
    )

    reply = await player.respond((Message("user", "Submit your move."),))
    await player.close()

    assert reply == ""


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("message_payload", "expected"),
    [
        ({"role": "assistant", "content": ""}, ""),
        ({"role": "assistant", "content": None}, ""),
        ({"role": "assistant"}, ""),
        ({"role": "assistant", "content": "e2e4", "refusal": None}, "e2e4"),
        ({"role": "assistant", "content": "e2e4", "refusal": ""}, "e2e4"),
    ],
)
async def test_absent_or_empty_content_returns_empty_response(
    message_payload: dict[str, object],
    expected: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": message_payload}]})

    player = OpenAICompatiblePlayer(
        model="gpt-test",
        api_key="sk-test-secret",
        transport=httpx.MockTransport(handler),
    )

    reply = await player.respond((Message("user", "Submit your move."),))
    await player.close()

    assert reply == expected


@pytest.mark.anyio
@pytest.mark.parametrize("status_code", [400, 401, 429, 500])
async def test_non_success_status_raises_infrastructure_error_without_retry_or_leak(
    status_code: int,
) -> None:
    calls = 0
    response_body = "upstream failure detail sk-test-secret"

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, text=response_body)

    player = OpenAICompatiblePlayer(
        model="gpt-test",
        api_key="sk-test-secret",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(InfrastructureError) as excinfo:
        await player.respond((Message("user", "Submit your move."),))
    await player.close()

    message = str(excinfo.value)
    assert calls == 1
    assert str(status_code) in message
    assert "sk-test-secret" not in message
    assert "Authorization" not in message
    assert response_body not in message


@pytest.mark.anyio
@pytest.mark.parametrize(
    "network_error",
    [
        httpx.ConnectError("failed with Authorization: Bearer sk-test-secret"),
        httpx.ReadTimeout("read timed out"),
        httpx.RemoteProtocolError("server disconnected"),
    ],
)
async def test_network_error_raises_infrastructure_error_without_retry_or_leak(
    network_error: httpx.HTTPError,
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise network_error

    player = OpenAICompatiblePlayer(
        model="gpt-test",
        api_key="sk-test-secret",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(InfrastructureError) as excinfo:
        await player.respond((Message("user", "Submit your move."),))
    await player.close()

    message = str(excinfo.value)
    assert calls == 1
    assert message
    assert "sk-test-secret" not in message
    assert "Authorization" not in message


@pytest.mark.anyio
@pytest.mark.parametrize(
    "response_kwargs",
    [
        {"text": "<html>upstream secret body sk-test-secret</html>"},
        {"json": []},
        {"json": {}},
        {"json": {"choices": {}}},
        {"json": {"choices": []}},
        {"json": {"choices": ["not-an-object"]}},
        {"json": {"choices": [{}]}},
        {"json": {"choices": [{"message": None}]}},
        {"json": {"choices": [{"message": {"content": ["e2e4"]}}]}},
        {"json": {"choices": [{"message": {"content": 42}}]}},
    ],
)
async def test_malformed_response_raises_infrastructure_error_without_leak(
    response_kwargs: dict[str, object],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, **response_kwargs)

    player = OpenAICompatiblePlayer(
        model="gpt-test",
        api_key="sk-test-secret",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(InfrastructureError) as excinfo:
        await player.respond((Message("user", "Submit your move."),))
    await player.close()

    message = str(excinfo.value)
    assert "sk-test-secret" not in message
    assert "Authorization" not in message
    assert "upstream secret body" not in message


@pytest.mark.anyio
async def test_refusal_takes_precedence_over_non_empty_content() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "e2e4",
                            "refusal": "I cannot help with that.",
                        }
                    }
                ]
            },
        )

    player = OpenAICompatiblePlayer(
        model="gpt-test",
        api_key="sk-test-secret",
        transport=httpx.MockTransport(handler),
    )

    reply = await player.respond((Message("user", "Submit your move."),))
    await player.close()

    assert reply == ""


@pytest.mark.anyio
async def test_defaults_target_openai_endpoint_and_generation_parameters() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "e2e4"}}]},
        )

    player = OpenAICompatiblePlayer(
        model="gpt-default",
        api_key="sk-default-key",
        transport=httpx.MockTransport(handler),
    )

    await player.respond((Message("user", "Submit your move."),))
    await player.close()

    assert str(captured[0].url) == "https://api.openai.com/v1/chat/completions"
    assert json.loads(captured[0].content) == {
        "model": "gpt-default",
        "messages": [{"role": "user", "content": "Submit your move."}],
        "temperature": 0.0,
        "max_tokens": 2048,
    }


@pytest.mark.anyio
async def test_temperature_none_is_omitted_from_request() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "e2e4"}}]},
        )

    player = OpenAICompatiblePlayer(
        model="gpt-test",
        api_key="sk-test-secret",
        temperature=None,
        transport=httpx.MockTransport(handler),
    )

    await player.respond((Message("user", "Submit your move."),))
    await player.close()

    body = json.loads(captured[0].content)
    assert "temperature" not in body
    assert body == {
        "model": "gpt-test",
        "messages": [{"role": "user", "content": "Submit your move."}],
        "max_tokens": 2048,
    }


@pytest.mark.anyio
@pytest.mark.parametrize("content", [None, "", "   "])
async def test_length_truncated_empty_response_raises_truncated_error(
    content: str | None,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {"role": "assistant", "content": content},
                    }
                ]
            },
        )

    player = OpenAICompatiblePlayer(
        model="gpt-test",
        api_key="sk-test-secret",
        max_tokens=128,
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(TruncatedResponseError) as excinfo:
        await player.respond((Message("user", "Submit your move."),))
    await player.close()

    assert "max_tokens=128" in str(excinfo.value)


@pytest.mark.anyio
async def test_length_truncated_non_empty_content_is_left_for_referee_validation() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {"role": "assistant", "content": "b1c3? Wait need decide."},
                    }
                ]
            },
        )

    player = OpenAICompatiblePlayer(
        model="gpt-test",
        api_key="sk-test-secret",
        transport=httpx.MockTransport(handler),
    )

    reply = await player.respond((Message("user", "Submit your move."),))
    await player.close()

    assert reply == "b1c3? Wait need decide."


def test_default_max_tokens_is_generous_for_reasoning_models() -> None:
    assert DEFAULT_MAX_TOKENS == 2048


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("base_url", "expected_url"),
    [
        ("https://provider.example/v1", "https://provider.example/v1/chat/completions"),
        ("https://provider.example/v1/", "https://provider.example/v1/chat/completions"),
        ("https://provider.example/v1///", "https://provider.example/v1/chat/completions"),
    ],
)
async def test_base_url_trailing_slashes_are_normalized(
    base_url: str,
    expected_url: str,
) -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "e2e4"}}]},
        )

    player = OpenAICompatiblePlayer(
        model="gpt-test",
        api_key="sk-test-secret",
        base_url=base_url,
        transport=httpx.MockTransport(handler),
    )

    await player.respond((Message("user", "Submit your move."),))
    await player.close()

    assert str(captured[0].url) == expected_url


class ClosingTransport(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.closed = False
        self._inner = httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={"choices": [{"message": {"content": "e2e4"}}]},
            )
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        self.closed = True
        await self._inner.aclose()


@pytest.mark.anyio
async def test_close_closes_underlying_transport() -> None:
    transport = ClosingTransport()
    player = OpenAICompatiblePlayer(
        model="gpt-test",
        api_key="sk-test-secret",
        transport=transport,
    )

    assert await player.respond((Message("user", "Submit your move."),)) == "e2e4"
    await player.close()

    assert transport.closed is True
