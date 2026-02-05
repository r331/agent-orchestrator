from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from threading import RLock
from typing import Any
import uuid

from ..errors import ConflictError, NotFoundError, ValidationError
from ..models import utc_now


@dataclass(slots=True)
class MarketBid:
    bid_id: str
    task_id: str
    agent_id: str
    cost: float
    confidence: float
    eta_seconds: int
    notes: str | None = None
    created_at: datetime = field(default_factory=utc_now)
    score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "bid_id": self.bid_id,
            "task_id": self.task_id,
            "agent_id": self.agent_id,
            "cost": self.cost,
            "confidence": self.confidence,
            "eta_seconds": self.eta_seconds,
            "notes": self.notes,
            "score": round(self.score, 6),
            "created_at": self.created_at.isoformat(),
        }


@dataclass(slots=True)
class MarketTask:
    task_id: str
    title: str
    created_by: str
    required_capabilities: set[str] = field(default_factory=set)
    priority: int = 1
    budget: float = 1.0
    payload: dict[str, Any] = field(default_factory=dict)
    state: str = "open"
    assigned_agent_id: str | None = None
    winner_bid_id: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "title": self.title,
            "created_by": self.created_by,
            "required_capabilities": sorted(self.required_capabilities),
            "priority": self.priority,
            "budget": self.budget,
            "payload": self.payload,
            "state": self.state,
            "assigned_agent_id": self.assigned_agent_id,
            "winner_bid_id": self.winner_bid_id,
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


class MarketOrchestrator:
    """Auction-based orchestration for heterogeneous agent pools."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._agents: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, MarketTask] = {}
        self._bids: dict[str, list[MarketBid]] = {}

    def register_agent(
        self,
        *,
        agent_id: str,
        capabilities: list[str] | None = None,
        reliability: float = 0.8,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if reliability < 0.0 or reliability > 1.0:
            raise ValidationError("reliability must be in range 0..1")

        now = utc_now()
        with self._lock:
            agent = self._agents.get(agent_id)
            if agent is None:
                agent = {
                    "agent_id": agent_id,
                    "capabilities": sorted(set(capabilities or [])),
                    "reliability": reliability,
                    "metadata": metadata or {},
                    "state": "idle",
                    "active_task_id": None,
                    "registered_at": now,
                    "last_seen_at": now,
                }
                self._agents[agent_id] = agent
            else:
                agent["capabilities"] = sorted(set(capabilities or []))
                agent["reliability"] = reliability
                agent["metadata"] = metadata or {}
                agent["last_seen_at"] = now

            return self._agent_payload(agent)

    def post_task(
        self,
        *,
        title: str,
        created_by: str,
        required_capabilities: list[str] | None = None,
        budget: float,
        priority: int = 1,
        payload: dict[str, Any] | None = None,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        if budget <= 0:
            raise ValidationError("budget must be > 0")
        if priority < 1:
            raise ValidationError("priority must be >= 1")

        now = utc_now()
        with self._lock:
            if created_by != "system" and created_by not in self._agents:
                raise ValidationError(
                    f"task creator '{created_by}' is not registered (or use 'system')"
                )

            resolved_id = task_id or uuid.uuid4().hex
            if resolved_id in self._tasks:
                raise ConflictError(f"task '{resolved_id}' already exists")

            task = MarketTask(
                task_id=resolved_id,
                title=title,
                created_by=created_by,
                required_capabilities=set(required_capabilities or []),
                priority=priority,
                budget=float(budget),
                payload=payload or {},
                created_at=now,
                updated_at=now,
            )
            self._tasks[task.task_id] = task
            self._bids[task.task_id] = []
            return task.to_dict()

    def submit_bid(
        self,
        *,
        task_id: str,
        agent_id: str,
        cost: float,
        confidence: float,
        eta_seconds: int,
        notes: str | None = None,
    ) -> dict[str, Any]:
        if cost <= 0:
            raise ValidationError("cost must be > 0")
        if confidence < 0.0 or confidence > 1.0:
            raise ValidationError("confidence must be in range 0..1")
        if eta_seconds < 1:
            raise ValidationError("eta_seconds must be >= 1")

        now = utc_now()
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise NotFoundError(f"task '{task_id}' not found")
            if task.state != "open":
                raise ConflictError(f"task '{task_id}' is not open for bidding")

            agent = self._agents.get(agent_id)
            if agent is None:
                raise NotFoundError(f"agent '{agent_id}' not found")

            capabilities = set(agent["capabilities"])
            if not task.required_capabilities.issubset(capabilities):
                missing = sorted(task.required_capabilities.difference(capabilities))
                raise ValidationError(
                    f"agent '{agent_id}' missing required capabilities: {', '.join(missing)}"
                )

            bids = self._bids[task_id]
            # Replace previous bid from the same agent to keep latest intent.
            bids[:] = [bid for bid in bids if bid.agent_id != agent_id]

            score = self._score_bid(
                cost=cost,
                confidence=confidence,
                eta_seconds=eta_seconds,
                priority=task.priority,
                budget=task.budget,
                reliability=agent["reliability"],
            )

            bid = MarketBid(
                bid_id=uuid.uuid4().hex,
                task_id=task_id,
                agent_id=agent_id,
                cost=float(cost),
                confidence=confidence,
                eta_seconds=eta_seconds,
                notes=notes,
                created_at=now,
                score=score,
            )
            bids.append(bid)
            task.updated_at = now
            return bid.to_dict()

    def award_task(self, *, task_id: str) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise NotFoundError(f"task '{task_id}' not found")
            if task.state != "open":
                raise ConflictError(f"task '{task_id}' cannot be awarded from state '{task.state}'")

            bids = self._bids.get(task_id, [])
            if not bids:
                raise ConflictError(f"task '{task_id}' has no bids")

            eligible = [bid for bid in bids if bid.cost <= task.budget]
            if not eligible:
                raise ConflictError(f"task '{task_id}' has no bids within budget")

            eligible.sort(key=lambda bid: (-bid.score, bid.created_at.timestamp(), bid.bid_id))
            winner = eligible[0]

            task.state = "awarded"
            task.assigned_agent_id = winner.agent_id
            task.winner_bid_id = winner.bid_id
            task.updated_at = now
            return {
                "task": task.to_dict(),
                "winner": winner.to_dict(),
                "bids_considered": [bid.to_dict() for bid in eligible],
            }

    def claim_awarded_task(self, *, agent_id: str) -> dict[str, Any] | None:
        now = utc_now()
        with self._lock:
            agent = self._agents.get(agent_id)
            if agent is None:
                raise NotFoundError(f"agent '{agent_id}' not found")
            if agent["active_task_id"]:
                raise ConflictError(
                    f"agent '{agent_id}' already has active task '{agent['active_task_id']}'"
                )

            candidates = [
                task
                for task in self._tasks.values()
                if task.state == "awarded" and task.assigned_agent_id == agent_id
            ]
            if not candidates:
                return None

            candidates.sort(key=lambda task: (-task.priority, task.created_at.timestamp(), task.task_id))
            task = candidates[0]
            task.state = "running"
            task.updated_at = now
            agent["state"] = "busy"
            agent["active_task_id"] = task.task_id
            agent["last_seen_at"] = now
            return task.to_dict()

    def complete_task(
        self,
        *,
        task_id: str,
        agent_id: str,
        result: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise NotFoundError(f"task '{task_id}' not found")
            if task.state != "running":
                raise ConflictError(f"task '{task_id}' is not running")
            if task.assigned_agent_id != agent_id:
                raise ConflictError(
                    f"task '{task_id}' is assigned to '{task.assigned_agent_id}', not '{agent_id}'"
                )

            task.state = "completed"
            task.result = result or {}
            task.error = None
            task.updated_at = now
            self._release_agent_locked(agent_id=agent_id, now=now)
            return task.to_dict()

    def fail_task(
        self,
        *,
        task_id: str,
        agent_id: str,
        error: str,
        reopen: bool = True,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise NotFoundError(f"task '{task_id}' not found")
            if task.state != "running":
                raise ConflictError(f"task '{task_id}' is not running")
            if task.assigned_agent_id != agent_id:
                raise ConflictError(
                    f"task '{task_id}' is assigned to '{task.assigned_agent_id}', not '{agent_id}'"
                )

            task.error = error
            if reopen:
                task.state = "open"
                task.assigned_agent_id = None
                task.winner_bid_id = None
            else:
                task.state = "failed"
            task.updated_at = now

            self._release_agent_locked(agent_id=agent_id, now=now)
            return task.to_dict()

    def list_tasks(self, *, state: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            tasks = sorted(self._tasks.values(), key=lambda item: item.created_at)
            return [task.to_dict() for task in tasks if not state or task.state == state]

    def list_bids(self, *, task_id: str) -> list[dict[str, Any]]:
        with self._lock:
            if task_id not in self._tasks:
                raise NotFoundError(f"task '{task_id}' not found")
            bids = sorted(
                self._bids.get(task_id, []),
                key=lambda bid: (-bid.score, bid.created_at.timestamp(), bid.bid_id),
            )
            return [bid.to_dict() for bid in bids]

    def metrics(self) -> dict[str, Any]:
        with self._lock:
            states: dict[str, int] = {}
            for task in self._tasks.values():
                states[task.state] = states.get(task.state, 0) + 1
            return {
                "agents_total": len(self._agents),
                "tasks_total": len(self._tasks),
                "bids_total": sum(len(item) for item in self._bids.values()),
                "task_states": states,
            }

    def _score_bid(
        self,
        *,
        cost: float,
        confidence: float,
        eta_seconds: int,
        priority: int,
        budget: float,
        reliability: float,
    ) -> float:
        normalized_cost = cost / budget
        normalized_eta = min(eta_seconds, 86400) / 3600.0
        return (
            priority * 20.0
            + confidence * 100.0
            + reliability * 20.0
            - normalized_cost * 80.0
            - normalized_eta * 5.0
        )

    def _release_agent_locked(self, *, agent_id: str, now: datetime) -> None:
        agent = self._agents.get(agent_id)
        if not agent:
            return
        agent["state"] = "idle"
        agent["active_task_id"] = None
        agent["last_seen_at"] = now

    def _agent_payload(self, agent: dict[str, Any]) -> dict[str, Any]:
        return {
            "agent_id": agent["agent_id"],
            "capabilities": list(agent["capabilities"]),
            "reliability": agent["reliability"],
            "metadata": dict(agent["metadata"]),
            "state": agent["state"],
            "active_task_id": agent["active_task_id"],
            "registered_at": agent["registered_at"].isoformat(),
            "last_seen_at": agent["last_seen_at"].isoformat(),
        }
