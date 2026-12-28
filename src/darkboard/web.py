import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, SecretStr

from darkboard.community import (
    COMMUNITY_VERSION_PREFIX,
    CommunityCatalog,
    CommunityError,
    CommunityService,
)
from darkboard.domain import GameKind
from darkboard.game_rules import game_spec
from darkboard.openai_player import DEFAULT_MAX_TOKENS
from darkboard.runner import MatchRunner
from darkboard.storage.records import (
    MatchOrigin,
    PlayerRecord,
    RatingVersionRecord,
    public_match,
    public_player,
)
from darkboard.store import Store

PACKAGE_DIR = Path(__file__).parent
TEMPLATES = Jinja2Templates(directory=PACKAGE_DIR / "templates")
TEMPLATES.env.globals["game_spec"] = game_spec
TEMPLATES.env.globals["default_max_tokens"] = DEFAULT_MAX_TOKENS
MATRIX_GAME_KINDS = (GameKind.CHESS, GameKind.XIANGQI)


class PlayerRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    provider: Literal["mock", "openai_compatible"] = "mock"
    model: str = Field(default="scripted-v1", min_length=1, max_length=200)
    base_url: str = "https://api.openai.com/v1"
    api_key: SecretStr | None = None
    temperature: float | None = 0.0
    max_tokens: int = Field(default=DEFAULT_MAX_TOKENS, ge=1, le=4096)
    script: str = ""


class ApiKeyRequest(BaseModel):
    api_key: SecretStr


class MatchRequest(BaseModel):
    white_id: str
    black_id: str
    game_kind: str = GameKind.CHESS.value


class CommunityExportRequest(BaseModel):
    public_rating_version: str
    candidate_id: str
    reference_player_ids: dict[str, str]
    display_name: str = Field(min_length=1, max_length=80)
    model_label: str = Field(min_length=1, max_length=120)
    github_username: str = Field(min_length=1, max_length=39)


class CommunityMatchRequest(BaseModel):
    public_rating_version: str
    candidate_id: str
    reference_player_ids: dict[str, str]


class CalibrationRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    player_ids: list[str] = Field(min_length=2)
    game_kind: str = GameKind.CHESS.value


class EvaluationRequest(BaseModel):
    rating_version_id: str
    candidate_id: str
    pairs_per_reference: int = Field(default=1, ge=1, le=1000)


def create_app(
    *,
    data_dir: str | Path = "var",
    community_catalog: CommunityCatalog | Path | None = None,
) -> FastAPI:
    store = Store(Path(data_dir))
    if isinstance(community_catalog, CommunityCatalog):
        catalog = community_catalog
    elif community_catalog is not None:
        catalog = CommunityCatalog.from_file(community_catalog)
    else:
        catalog = CommunityCatalog.load_default()
    community = CommunityService(catalog)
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

    def parse_request_game_kind(value: str) -> GameKind:
        try:
            return GameKind.parse(value)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from None

    def localize_community_error(error: CommunityError) -> str:
        message = str(error)
        marker = "forbidden or unknown field: "
        if marker in message:
            field = message.split(marker, 1)[1]
            return f"包含禁止或未知字段 {field}。"
        if "does not match the public reference configuration" in message:
            return "参考 AI Player 的模型或生成参数与公开参考配置不一致。"
        if "must cover every reference player" in message:
            return "每个参考 AI 至少需要一组已完成的 Paired Match。"
        if "must be a non-empty list" in message or "no completed calibration" in message:
            return "尚未找到符合条件的社区跑分对局，请先完成社区 Paired Match。"
        if "unknown Public Rating Version" in message:
            return "未知的 Public Rating Version。"
        if "protocol_version" in message or "protocol" in message:
            return "协议版本与 Public Rating Version 不一致。"
        if "game_kind" in message or "Game Kind" in message:
            return "棋种与 Public Rating Version 不一致或不受支持。"
        if "github_username" in message or "submission path" in message or "PR author" in message:
            return "GitHub 用户名、目录归属或提交路径不合法。"
        if "display_name" in message:
            return "公开显示名不合法。"
        if "model_label" in message or "model slug" in message:
            return "Public Model Label 不合法。"
        if "candidate AI Player" in message:
            return "候选 AI Player 不存在，或同时被用作参考 AI Player。"
        if "reference" in message:
            return "参考 AI 绑定不完整，或与公开参考配置不一致。"
        if "schema_version" in message:
            return "提交文件 schema_version 不受支持。"
        return "提交数据或本地配置不符合社区规则。"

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
        versions = [
            version
            for version in store.ratings.list_versions()
            if not version.name.startswith(COMMUNITY_VERSION_PREFIX)
        ]
        versions_by_kind = {
            kind: [version for version in versions if version.game_kind is kind]
            for kind in MATRIX_GAME_KINDS
        }

        def selected_version(kind: GameKind) -> RatingVersionRecord | None:
            requested_id = request.query_params.get(f"{kind.value}_version")
            if kind is GameKind.CHESS and requested_id is None:
                requested_id = request.query_params.get("version")
            if requested_id:
                candidate = store.ratings.get_version(requested_id)
                if candidate is not None and candidate.game_kind is kind:
                    return candidate
            options = versions_by_kind[kind]
            return options[0] if options else None

        columns: list[dict[str, Any]] = []
        for kind in MATRIX_GAME_KINDS:
            spec = game_spec(kind)
            version = selected_version(kind)
            entries_list = store.ratings.leaderboard(version.id) if version is not None else []
            columns.append(
                {
                    "kind": kind,
                    "label": spec.label,
                    "version": version,
                    "versions": versions_by_kind[kind],
                    "entries": {entry.player_id: entry for entry in entries_list},
                    "effective_games": (
                        store.matches.effective_match_count(version.id)
                        if version is not None
                        else 0
                    ),
                    "calibrating": version is not None and version.status == "calibrating",
                    "ready": version is not None and version.status == "ready",
                    "placeholder": False,
                    "param": f"{kind.value}_version",
                    "compact_kind": kind.value,
                }
            )
        columns.append(
            {
                "kind": None,
                "label": "围棋",
                "version": None,
                "versions": [],
                "entries": {},
                "effective_games": 0,
                "calibrating": False,
                "ready": False,
                "placeholder": True,
                "param": None,
                "compact_kind": "go",
            }
        )

        evaluation_versions: list[dict[str, Any]] = []
        for version in versions:
            if version.status != "ready":
                continue
            references = store.ratings.reference_rating_map(version.id)
            if not references:
                continue
            member_ids = {member.id for member in store.ratings.reference_members(version.id)}
            evaluation_versions.append(
                {
                    "id": version.id,
                    "label": f"{game_spec(version.game_kind).label} · {version.name}",
                    "candidates": [
                        {"id": player.id, "name": player.name}
                        for player in players
                        if player.id not in member_ids
                    ],
                }
            )

        sort_param = request.query_params.get("sort", "name")
        sort_values = {"name", *(kind.value for kind in MATRIX_GAME_KINDS)}
        sort = sort_param if sort_param in sort_values else "name"
        sort_column = next((column for column in columns if column["compact_kind"] == sort), None)

        def row_sort_key(player: PlayerRecord) -> tuple[int, float, str, str]:
            if sort_column is None:
                return (0, 0.0, player.name.casefold(), player.id)
            entry = sort_column["entries"].get(player.id)
            rating = entry.rating if entry is not None else None
            return (
                1 if rating is None else 0,
                -(rating if rating is not None else 0.0),
                player.name.casefold(),
                player.id,
            )

        rows = []
        for player in sorted(players, key=row_sort_key):
            cells = [
                {
                    "column": column,
                    "entry": column["entries"].get(player.id)
                    if not column["placeholder"]
                    else None,
                }
                for column in columns
            ]
            rows.append({"player": player, "cells": cells})

        return TEMPLATES.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "active": "leaderboard",
                "players": players,
                "game_kinds": MATRIX_GAME_KINDS,
                "columns": columns,
                "rows": rows,
                "evaluation_versions": evaluation_versions,
                "rating_pending": store.ratings.has_pending_work(),
                "configured_key_ids": set(api_keys),
                "sort": sort,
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
                "game_kinds": MATRIX_GAME_KINDS,
            },
        )

    @app.get("/community", response_class=HTMLResponse)
    async def community_page(request: Request) -> HTMLResponse:
        versions = [
            {
                "id": version.id,
                "label": game_spec(version.game_kind).label,
                "game_kind": version.game_kind.value,
                "protocol_version": version.protocol_version,
                "reference_players": [
                    {
                        "id": player.id,
                        "display_name": player.display_name,
                        "model": player.model,
                        "quantization": player.quantization,
                        "temperature": player.temperature,
                        "max_tokens": player.max_tokens,
                        "rating": version.frozen_reference_ratings[player.id],
                    }
                    for player in version.reference_players
                ],
            }
            for version in catalog.versions
        ]
        version_data = [
            {
                "id": version.id,
                "reference_players": [
                    {
                        "id": player.id,
                        "display_name": player.display_name,
                    }
                    for player in version.reference_players
                ],
            }
            for version in catalog.versions
        ]
        return TEMPLATES.TemplateResponse(
            request=request,
            name="community.html",
            context={
                "active": "community",
                "versions": versions,
                "players": [
                    {"id": player.id, "name": player.name} for player in store.players.list_all()
                ],
                "version_data": version_data,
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
            context={
                "active": "matches",
                "match": match,
                "initial_fen": game_spec(match.game_kind).initial_fen,
            },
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
        game_kind = parse_request_game_kind(payload.game_kind)
        white = store.players.get(payload.white_id)
        black = store.players.get(payload.black_id)
        if white is None or black is None:
            raise HTTPException(status_code=404, detail="AI Player 不存在。")
        require_api_keys([white, black])
        records = runner.start_pair(
            white_id=white.id,
            black_id=black.id,
            origin=MatchOrigin.free(game_kind),
        )
        return {"matches": [public_match(record) for record in records]}

    @app.post("/api/community/matches", status_code=202)
    async def start_community_matches(
        payload: CommunityMatchRequest,
    ) -> dict[str, object]:
        try:
            benchmark = catalog.get(payload.public_rating_version)
            candidate = store.players.get(payload.candidate_id)
            if candidate is None:
                raise HTTPException(status_code=404, detail="AI Player 不存在。")
            if candidate.id in payload.reference_player_ids.values():
                raise CommunityError("candidate AI Player cannot also be a reference AI Player")
            local_version = community.ensure_local_reference_version(
                store,
                public_rating_version_id=payload.public_rating_version,
                reference_player_ids=payload.reference_player_ids,
            )
        except CommunityError as error:
            raise HTTPException(
                status_code=422,
                detail=f"无法开始社区对局：{localize_community_error(error)}",
            ) from None
        reference_records: list[PlayerRecord] = []
        for local_id in payload.reference_player_ids.values():
            reference = store.players.get(local_id)
            if reference is None:
                raise HTTPException(status_code=404, detail="参考 AI Player 不存在。")
            reference_records.append(reference)
        require_api_keys([candidate, *reference_records])
        records = []
        for reference_id in benchmark.reference_ids:
            local_reference_id = payload.reference_player_ids[reference_id]
            records.extend(
                runner.start_pair(
                    white_id=candidate.id,
                    black_id=local_reference_id,
                    origin=MatchOrigin.calibration(
                        local_version.id,
                        game_kind=benchmark.game_kind,
                    ),
                )
            )
        return {
            "local_version_id": local_version.id,
            "matches": [public_match(record) for record in records],
        }

    @app.post("/api/community/submissions")
    async def export_community_submission(
        payload: CommunityExportRequest,
    ) -> dict[str, object]:
        try:
            exported = community.export_submission(
                store,
                public_rating_version_id=payload.public_rating_version,
                candidate_player_id=payload.candidate_id,
                reference_player_ids=payload.reference_player_ids,
                display_name=payload.display_name,
                model_label=payload.model_label,
                github_username=payload.github_username,
            )
        except CommunityError as error:
            raise HTTPException(
                status_code=422,
                detail=f"无法导出贡献文件：{localize_community_error(error)}",
            ) from None
        return {
            "path": exported.relative_path,
            "filename": exported.filename,
            "submission": exported.submission,
        }

    @app.post("/api/rating-versions", status_code=202)
    async def calibrate_pool(payload: CalibrationRequest) -> dict[str, object]:
        game_kind = parse_request_game_kind(payload.game_kind)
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
            version = runner.start_calibration(
                name=name,
                player_ids=player_ids,
                game_kind=game_kind,
            )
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
        reference_members = {member.id for member in store.ratings.reference_members(version.id)}
        if payload.candidate_id in reference_members:
            raise HTTPException(
                status_code=409,
                detail="候选 AI 不能是该评分版本的参考池成员。",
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
