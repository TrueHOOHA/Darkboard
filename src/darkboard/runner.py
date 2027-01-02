import asyncio
import hashlib
import json
import uuid
from itertools import combinations

from darkboard.demo import ScriptedPlayer
from darkboard.domain import GameKind
from darkboard.game_rules import game_spec
from darkboard.match import MatchEvent, MatchService
from darkboard.openai_player import OpenAICompatiblePlayer
from darkboard.players import AIPlayer, InfrastructureError
from darkboard.rating_lifecycle import RatingLifecycle
from darkboard.storage.records import (
    EvaluationBatchRecord,
    MatchOrigin,
    MatchRecord,
    PlayerRecord,
    RatingVersionRecord,
)
from darkboard.store import Store

# One Paired Match per reference leaves a two-reference evaluation with only
# two resampling groups, which is too little for a confidence interval.
DEFAULT_PAIRS_PER_REFERENCE = 5


class MatchRunner:
    def __init__(self, store: Store, api_keys: dict[str, str]) -> None:
        self._store = store
        self._api_keys = api_keys
        self._lifecycle = RatingLifecycle(store)
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._subscribers: dict[str, set[asyncio.Queue[MatchEvent]]] = {}

    def start_pair(
        self,
        *,
        white_id: str,
        black_id: str,
        origin: MatchOrigin | None = None,
    ) -> list[MatchRecord]:
        resolved_origin = origin if origin is not None else MatchOrigin.free()
        pair_id = uuid.uuid4().hex
        records = [
            self._store.matches.create(
                pair_id=pair_id,
                white_id=white_id,
                black_id=black_id,
                origin=resolved_origin,
            ),
            self._store.matches.create(
                pair_id=pair_id,
                white_id=black_id,
                black_id=white_id,
                origin=resolved_origin,
            ),
        ]
        for record in records:
            self._tasks[record.id] = asyncio.create_task(self._run(record))
        return records

    def start_calibration(
        self,
        *,
        name: str,
        player_ids: list[str],
        game_kind: GameKind | str = GameKind.CHESS,
        pairs_per_matchup: int = 1,
    ) -> RatingVersionRecord:
        kind = GameKind.parse(game_kind)
        if len(set(player_ids)) < 2:
            raise ValueError("A reference pool needs at least two distinct AI Players.")
        if pairs_per_matchup < 1:
            raise ValueError("pairs_per_matchup must be positive")
        version = self._store.ratings.create_version(
            name=name, player_ids=player_ids, game_kind=kind
        )
        members = self._store.ratings.reference_members(version.id)
        origin = MatchOrigin.calibration(version.id, game_kind=version.game_kind)
        for white, black in combinations(members, 2):
            for _ in range(pairs_per_matchup):
                self.start_pair(
                    white_id=white.id,
                    black_id=black.id,
                    origin=origin,
                )
        return version

    def start_evaluation(
        self, *, rating_version_id: str, candidate_id: str, pairs_per_reference: int
    ) -> EvaluationBatchRecord:
        references = self._store.ratings.reference_rating_map(rating_version_id)
        if not references:
            raise ValueError("The rating version has no calibrated reference ratings.")
        if pairs_per_reference < 1:
            raise ValueError("pairs_per_reference must be positive")
        version = self._store.ratings.get_version(rating_version_id)
        if version is None:
            raise ValueError("The rating version does not exist.")
        if version.protocol_version != game_spec(version.game_kind).protocol_version:
            raise ValueError(
                "The rating version was calibrated under a different protocol version; "
                "calibrate a new rating version before evaluating candidates."
            )
        reference_ids = {
            member.id for member in self._store.ratings.reference_members(rating_version_id)
        }
        if candidate_id in reference_ids:
            raise ValueError("A candidate cannot be a reference member of its rating version.")
        batch = self._store.ratings.create_batch(
            rating_version_id=rating_version_id,
            candidate_id=candidate_id,
        )
        origin = MatchOrigin.candidate(
            rating_version_id,
            batch.id,
            game_kind=version.game_kind,
        )
        for reference_id in references:
            for _ in range(pairs_per_reference):
                self.start_pair(
                    white_id=candidate_id,
                    black_id=reference_id,
                    origin=origin,
                )
        return batch

    def _build_player(self, record: PlayerRecord) -> AIPlayer:
        if record.provider == "mock":
            return ScriptedPlayer(record.script)
        api_key = self._api_keys.get(record.id)
        if api_key is None:
            raise InfrastructureError("API key is unavailable after a service restart.")
        return OpenAICompatiblePlayer(
            model=record.model,
            api_key=api_key,
            base_url=record.base_url,
            temperature=record.temperature,
            max_tokens=record.max_tokens,
        )

    @staticmethod
    def _fingerprint(events: tuple[MatchEvent, ...]) -> str:
        formal_events = [
            {
                "kind": event.kind,
                "actor": event.actor,
                "role": event.role,
                "content": event.content,
                "move_uci": event.move_uci,
            }
            for event in events
        ]
        encoded = json.dumps(
            formal_events, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
        return hashlib.sha256(encoded).hexdigest()

    def _publish(self, match_id: str, event: MatchEvent) -> None:
        for queue in self._subscribers.get(match_id, set()):
            queue.put_nowait(event)

    def subscribe(self, match_id: str) -> asyncio.Queue[MatchEvent]:
        queue: asyncio.Queue[MatchEvent] = asyncio.Queue()
        self._subscribers.setdefault(match_id, set()).add(queue)
        return queue

    def unsubscribe(self, match_id: str, queue: asyncio.Queue[MatchEvent]) -> None:
        subscribers = self._subscribers.get(match_id)
        if subscribers is not None:
            subscribers.discard(queue)
            if not subscribers:
                self._subscribers.pop(match_id, None)

    def recover_interrupted(self) -> None:
        self._store.matches.invalidate_interrupted()
        self._store.matches.recover_terminal_transcripts()
        self._lifecycle.recover_pending()

    async def _run(self, record: MatchRecord) -> None:
        players: list[AIPlayer] = []

        def on_event(event: MatchEvent) -> None:
            self._store.matches.append_event(record.id, event)
            self._publish(record.id, event)

        try:
            white = self._build_player(self._require_player(record.white_id))
            black = self._build_player(self._require_player(record.black_id))
            players.extend([white, black])
            result = await MatchService(
                white=white,
                black=black,
                game_kind=record.game_kind,
                on_event=on_event,
            ).run()
            terminal = self._store.matches.finish(
                record.id, result, self._fingerprint(result.events)
            )
            if terminal is not None:
                self._publish(record.id, terminal)
        except asyncio.CancelledError:
            event = self._store.matches.invalidate(record.id)
            if event is not None:
                self._publish(record.id, event)
            raise
        except Exception:
            event = self._store.matches.invalidate(record.id)
            if event is not None:
                self._publish(record.id, event)
        finally:
            try:
                for player in players:
                    if isinstance(player, OpenAICompatiblePlayer):
                        await player.close()
            finally:
                try:
                    self._lifecycle.match_settled(record)
                finally:
                    self._tasks.pop(record.id, None)

    def _require_player(self, player_id: str) -> PlayerRecord:
        player = self._store.players.get(player_id)
        if player is None:
            raise InfrastructureError("AI Player no longer exists.")
        return player

    async def close(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._lifecycle.recover_pending()
