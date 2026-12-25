import asyncio
import hashlib
import json
import uuid
from itertools import combinations

from darkboard.demo import ScriptedPlayer
from darkboard.match import MatchEvent, MatchService
from darkboard.openai_player import OpenAICompatiblePlayer
from darkboard.players import AIPlayer, InfrastructureError
from darkboard.rating_service import RatingService
from darkboard.store import (
    EvaluationBatchRecord,
    MatchRecord,
    PlayerRecord,
    RatingVersionRecord,
    Store,
)


class MatchRunner:
    def __init__(self, store: Store, api_keys: dict[str, str]) -> None:
        self._store = store
        self._api_keys = api_keys
        self._ratings = RatingService(store)
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._subscribers: dict[str, set[asyncio.Queue[MatchEvent]]] = {}

    def start_pair(
        self,
        *,
        white_id: str,
        black_id: str,
        rating_version_id: str | None = None,
        purpose: str = "free",
        batch_id: str | None = None,
    ) -> list[MatchRecord]:
        pair_id = uuid.uuid4().hex
        records = [
            self._store.create_match(
                pair_id=pair_id,
                white_id=white_id,
                black_id=black_id,
                rating_version_id=rating_version_id,
                purpose=purpose,
                batch_id=batch_id,
            ),
            self._store.create_match(
                pair_id=pair_id,
                white_id=black_id,
                black_id=white_id,
                rating_version_id=rating_version_id,
                purpose=purpose,
                batch_id=batch_id,
            ),
        ]
        for record in records:
            self._tasks[record.id] = asyncio.create_task(self._run(record))
        return records

    def start_calibration(self, *, name: str, player_ids: list[str]) -> RatingVersionRecord:
        if len(set(player_ids)) < 2:
            raise ValueError("A reference pool needs at least two distinct AI Players.")
        version = self._store.create_rating_version(name=name, player_ids=player_ids)
        members = self._store.reference_members(version.id)
        for white, black in combinations(members, 2):
            self.start_pair(
                white_id=white.id,
                black_id=black.id,
                rating_version_id=version.id,
                purpose="calibration",
            )
        return version

    def start_evaluation(
        self, *, rating_version_id: str, candidate_id: str, pairs_per_reference: int
    ) -> EvaluationBatchRecord:
        references = self._store.reference_rating_map(rating_version_id)
        if not references:
            raise ValueError("The rating version has no calibrated reference ratings.")
        if pairs_per_reference < 1:
            raise ValueError("pairs_per_reference must be positive")
        batch = self._store.create_evaluation_batch(
            rating_version_id=rating_version_id,
            candidate_id=candidate_id,
        )
        for reference_id in references:
            for _ in range(pairs_per_reference):
                self.start_pair(
                    white_id=candidate_id,
                    black_id=reference_id,
                    rating_version_id=rating_version_id,
                    purpose="candidate",
                    batch_id=batch.id,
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
        self._store.invalidate_interrupted_matches()
        self._ratings.finalize_pending()

    async def _run(self, record: MatchRecord) -> None:
        players: list[AIPlayer] = []
        final_event: MatchEvent | None = None

        def on_event(event: MatchEvent) -> None:
            nonlocal final_event
            self._store.append_event(record.id, event)
            if event.kind == "status":
                final_event = event
            else:
                self._publish(record.id, event)

        try:
            white = self._build_player(self._require_player(record.white_id))
            black = self._build_player(self._require_player(record.black_id))
            players.extend([white, black])
            result = await MatchService(white=white, black=black, on_event=on_event).run()
            self._store.finish_match(record.id, result, self._fingerprint(result.events))
            if final_event is not None:
                self._publish(record.id, final_event)
        except asyncio.CancelledError:
            event = self._store.invalidate_match(record.id)
            if event is not None:
                self._publish(record.id, event)
            raise
        except Exception:
            event = self._store.invalidate_match(record.id)
            if event is not None:
                self._publish(record.id, event)
        finally:
            try:
                for player in players:
                    if isinstance(player, OpenAICompatiblePlayer):
                        await player.close()
            finally:
                try:
                    if record.rating_version_id is not None:
                        if record.purpose == "calibration":
                            self._ratings.finalize_calibration(record.rating_version_id)
                        elif record.purpose == "candidate" and record.batch_id is not None:
                            self._ratings.finalize_evaluation(record.batch_id)
                finally:
                    self._tasks.pop(record.id, None)

    def _require_player(self, player_id: str) -> PlayerRecord:
        player = self._store.get_player(player_id)
        if player is None:
            raise InfrastructureError("AI Player no longer exists.")
        return player

    async def close(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._ratings.finalize_pending()
