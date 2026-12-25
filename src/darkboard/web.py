import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, SecretStr

from darkboard.runner import MatchRunner
from darkboard.storage.records import PlayerRecord, public_match, public_player
from darkboard.store import Store

PACKAGE_DIR = Path(__file__).parent
TEMPLATES = Jinja2Templates(directory=PACKAGE_DIR / "templates")


class PlayerRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    provider: Literal["mock", "openai_compatible"] = "mock"
    model: str = Field(default="scripted-v1", min_length=1, max_length=200)
    base_url: str = "https://api.openai.com/v1"
    api_key: SecretStr | None = None
    temperature: float | None = 0.0
    max_tokens: int = Field(default=256, ge=1, le=4096)
    script: str = ""


class ApiKeyRequest(BaseModel):
    api_key: SecretStr


class MatchRequest(BaseModel):
    white_id: str
    black_id: str


class CalibrationRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    player_ids: list[str] = Field(min_length=2)


class EvaluationRequest(BaseModel):
    rating_version_id: str
    candidate_id: str
    pairs_per_reference: int = Field(default=1, ge=1, le=1000)


def create_app(*, data_dir: str | Path = "var") -> FastAPI:
    store = Store(Path(data_dir))
    api_keys: dict[str, str] = {}
    runner = MatchRunner(store, api_keys)
    runner.recover_interrupted()

    def require_api_keys(players: list[PlayerRecord]) -> None:
        for player in players:
            if player.provider == "openai_compatible" and player.id not in api_keys:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"{player.name} 的 API 密钥已随服务重启清除，请先在页面补交密钥后重试。"
                    ),
                )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await runner.close()
        store.close()

    app = FastAPI(title="Darkboard", version="0.1.0", lifespan=lifespan)
    app.mount(
        "/static",
        StaticFiles(directory=PACKAGE_DIR / "static"),
        name="static",
    )

    @app.get("/", response_class=HTMLResponse)
    async def leaderboard(request: Request) -> HTMLResponse:
        players = store.players.list_all()
        versions = store.ratings.list_versions()
        requested_version = request.query_params.get("version")
        selected = store.ratings.get_version(requested_version) if requested_version else None
        if selected is None and versions:
            selected = versions[0]
        entries = store.ratings.leaderboard(selected.id) if selected is not None else []
        reference_ids = (
            {player.id for player in store.ratings.reference_members(selected.id)}
            if selected is not None
            else set()
        )
        has_reference_ratings = bool(
            selected is not None
            and selected.status == "ready"
            and store.ratings.reference_rating_map(selected.id)
        )
        effective_games = (
            store.matches.effective_match_count(selected.id) if selected is not None else 0
        )
        return TEMPLATES.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "active": "leaderboard",
                "players": players,
                "versions": versions,
                "selected_version": selected,
                "entries": entries,
                "effective_games": effective_games,
                "rating_pending": store.ratings.has_pending_work(),
                "has_reference_ratings": has_reference_ratings,
                "configured_key_ids": set(api_keys),
                "candidates": [player for player in players if player.id not in reference_ids],
            },
        )

    @app.get("/matches", response_class=HTMLResponse)
    async def matches(request: Request) -> HTMLResponse:
        return TEMPLATES.TemplateResponse(
            request=request,
            name="matches.html",
            context={
                "active": "matches",
                "players": store.players.list_all(),
                "matches": store.matches.list_all(),
            },
        )

    @app.get("/matches/{match_id}", response_class=HTMLResponse)
    async def match_detail(request: Request, match_id: str) -> HTMLResponse:
        match = store.matches.get(match_id)
        if match is None:
            raise HTTPException(status_code=404, detail="对局不存在。")
        return TEMPLATES.TemplateResponse(
            request=request,
            name="match_detail.html",
            context={"active": "matches", "match": match},
        )

    @app.get("/matches/{match_id}/transcript", response_class=FileResponse)
    async def download_transcript(match_id: str) -> FileResponse:
        if store.matches.get(match_id) is None:
            raise HTTPException(status_code=404, detail="对局不存在。")
        path = store.matches.transcript_file(match_id)
        if path is None:
            raise HTTPException(status_code=404, detail="对局尚无文字记录。")
        return FileResponse(
            path,
            media_type="application/x-ndjson",
            filename=f"darkboard-{match_id}.jsonl",
        )

    @app.post("/api/players", status_code=201)
    async def create_player(request: Request, payload: PlayerRequest) -> dict[str, object]:
        name = payload.name.strip()
        model = payload.model.strip()
        if not name or not model:
            raise HTTPException(status_code=422, detail="名称和模型不能为空。")
        if payload.provider == "openai_compatible":
            if payload.api_key is None or not payload.api_key.get_secret_value():
                raise HTTPException(status_code=422, detail="OpenAI 兼容玩家需要 API 密钥。")
            if not payload.base_url.startswith(("http://", "https://")):
                raise HTTPException(status_code=422, detail="接口地址必须是 HTTP(S) URL。")
        try:
            player = store.players.create(
                name=name,
                provider=payload.provider,
                model=model,
                base_url=payload.base_url,
                temperature=payload.temperature,
                max_tokens=payload.max_tokens,
                script=payload.script,
            )
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="该 AI 名称已存在。") from None
        if payload.provider == "openai_compatible" and payload.api_key is not None:
            api_keys[player.id] = payload.api_key.get_secret_value()
        return public_player(player)

    @app.put("/api/players/{player_id}/api-key")
    async def set_player_api_key(player_id: str, payload: ApiKeyRequest) -> dict[str, object]:
        player = store.players.get(player_id)
        if player is None:
            raise HTTPException(status_code=404, detail="AI Player 不存在。")
        if player.provider != "openai_compatible":
            raise HTTPException(
                status_code=409, detail="只有 OpenAI 兼容 AI Player 需要 API 密钥。"
            )
        api_key = payload.api_key.get_secret_value()
        if not api_key:
            raise HTTPException(status_code=422, detail="API 密钥不能为空。")
        api_keys[player_id] = api_key
        return public_player(player)

    @app.post("/api/matches", status_code=202)
    async def start_match(payload: MatchRequest) -> dict[str, object]:
        white = store.players.get(payload.white_id)
        black = store.players.get(payload.black_id)
        if white is None or black is None:
            raise HTTPException(status_code=404, detail="AI Player 不存在。")
        require_api_keys([white, black])
        records = runner.start_pair(white_id=white.id, black_id=black.id)
        return {"matches": [public_match(record) for record in records]}

    @app.post("/api/rating-versions", status_code=202)
    async def calibrate_pool(payload: CalibrationRequest) -> dict[str, object]:
        name = payload.name.strip()
        player_ids = list(dict.fromkeys(payload.player_ids))
        if not name or len(player_ids) < 2:
            raise HTTPException(status_code=422, detail="参考池至少需要两名不同 AI。")
        players: list[PlayerRecord] = []
        for player_id in player_ids:
            player = store.players.get(player_id)
            if player is None:
                raise HTTPException(status_code=404, detail="参考池包含不存在的 AI Player。")
            players.append(player)
        require_api_keys(players)
        try:
            version = runner.start_calibration(name=name, player_ids=player_ids)
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="该评分版本名称已存在。") from None
        return {"version": asdict(version)}

    @app.post("/api/evaluations", status_code=202)
    async def evaluate_candidate(payload: EvaluationRequest) -> dict[str, object]:
        version = store.ratings.get_version(payload.rating_version_id)
        if version is None or version.status != "ready":
            raise HTTPException(status_code=409, detail="请先完成参考池校准。")
        candidate = store.players.get(payload.candidate_id)
        if candidate is None:
            raise HTTPException(status_code=404, detail="候选 AI Player 不存在。")
        references = store.ratings.reference_rating_map(payload.rating_version_id)
        if not references:
            raise HTTPException(
                status_code=409,
                detail="该评分版本没有可用的参考评分，请先完成有效校准或选择其他版本。",
            )
        reference_players: list[PlayerRecord] = []
        for reference_id in references:
            reference = store.players.get(reference_id)
            if reference is None:
                raise HTTPException(status_code=404, detail="参考 AI Player 不存在。")
            reference_players.append(reference)
        require_api_keys([candidate, *reference_players])
        try:
            batch = runner.start_evaluation(
                rating_version_id=payload.rating_version_id,
                candidate_id=payload.candidate_id,
                pairs_per_reference=payload.pairs_per_reference,
            )
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None
        return {"batch": asdict(batch)}

    @app.get("/api/matches/{match_id}")
    async def read_match(match_id: str) -> dict[str, object]:
        match = store.matches.get(match_id)
        if match is None:
            raise HTTPException(status_code=404, detail="对局不存在。")
        return {
            "match": public_match(match),
            "metadata": store.matches.metadata(match),
            "events": [asdict(event) for event in store.matches.list_events(match_id)],
        }

    @app.get("/api/matches/{match_id}/stream")
    async def stream_match(match_id: str) -> StreamingResponse:
        if store.matches.get(match_id) is None:
            raise HTTPException(status_code=404, detail="对局不存在。")

        async def events() -> AsyncIterator[str]:
            queue = runner.subscribe(match_id)
            last_sequence = 0
            try:
                for event in store.matches.list_events(match_id):
                    last_sequence = event.sequence
                    yield f"id: {event.sequence}\ndata: {json.dumps(asdict(event))}\n\n"
                    if event.kind == "status":
                        return
                current = store.matches.get(match_id)
                if current is None or current.status != "running":
                    return
                while True:
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=15)
                    except TimeoutError:
                        current = store.matches.get(match_id)
                        if current is None or current.status != "running":
                            return
                        yield ": keepalive\n\n"
                        continue
                    if event.sequence <= last_sequence:
                        continue
                    last_sequence = event.sequence
                    yield f"id: {event.sequence}\ndata: {json.dumps(asdict(event))}\n\n"
                    if event.kind == "status":
                        return
            finally:
                runner.unsubscribe(match_id, queue)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app
