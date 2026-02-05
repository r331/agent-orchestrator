from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from threading import RLock
from typing import Any
import uuid

from ..errors import ConflictError, NotFoundError, ValidationError
from ..models import utc_now


@dataclass(slots=True)
class BlackboardEvent:
    seq: int
    at: datetime
    kind: str
    actor: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "at": self.at.isoformat(),
            "kind": self.kind,
            "actor": self.actor,
            "data": self.data,
        }


@dataclass(slots=True)
class BlackboardTask:
    task_id: str
    title: str
    created_by: str
    payload: dict[str, Any] = field(default_factory=dict)
    required_role: str | None = None
    required_capabilities: set[str] = field(default_factory=set)
    priority: int = 0
    dependencies: list[str] = field(default_factory=list)
    max_attempts: int = 3
    state: str = "pending"
    attempt: int = 0
    owner_agent_id: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    lease_expires_at: datetime | None = None
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "title": self.title,
            "created_by": self.created_by,
            "payload": self.payload,
            "required_role": self.required_role,
            "required_capabilities": sorted(self.required_capabilities),
            "priority": self.priority,
            "dependencies": list(self.dependencies),
            "max_attempts": self.max_attempts,
            "state": self.state,
            "attempt": self.attempt,
            "owner_agent_id": self.owner_agent_id,
            "result": self.result,
            "error": self.error,
            "lease_expires_at": self.lease_expires_at.isoformat() if self.lease_expires_at else None,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


class BlackboardOrchestrator:
    """Event-sourced blackboard orchestration with replay-friendly log."""

    def __init__(self, lease_seconds: int = 120) -> None:
        self._lock = RLock()
        self._lease_seconds = lease_seconds
        self._events: list[BlackboardEvent] = []
        self._agents: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, BlackboardTask] = {}
        self._messages: list[dict[str, Any]] = []

    def register_agent(
        self,
        *,
        agent_id: str,
        role: str,
        capabilities: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            agent = self._agents.get(agent_id)
            if agent is None:
                agent = {
                    "agent_id": agent_id,
                    "role": role,
                    "capabilities": sorted(set(capabilities or [])),
                    "metadata": metadata or {},
                    "state": "idle",
                    "active_task_id": None,
                    "registered_at": now,
                    "last_seen_at": now,
                }
                self._agents[agent_id] = agent
            else:
                agent["role"] = role
                agent["capabilities"] = sorted(set(capabilities or []))
                agent["metadata"] = metadata or {}
                agent["last_seen_at"] = now

            self._append_event_locked(
                kind="agent.registered",
                actor=agent_id,
                data={"role": role, "capabilities": list(agent["capabilities"])},
                at=now,
            )
            return self._agent_payload(agent)

    def heartbeat_agent(self, *, agent_id: str) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            agent = self._agents.get(agent_id)
            if agent is None:
                raise NotFoundError(f"agent '{agent_id}' not found")
            agent["last_seen_at"] = now
            self._append_event_locked(kind="agent.heartbeat", actor=agent_id, data={}, at=now)
            return self._agent_payload(agent)

    def post_message(self, *, actor: str, channel: str, message: str) -> dict[str, Any]:
        if not message.strip():
            raise ValidationError("message must be non-empty")

        now = utc_now()
        with self._lock:
            if actor != "system" and actor not in self._agents:
                raise ValidationError("actor must be a registered agent or 'system'")
            payload = {
                "channel": channel.strip() or "general",
                "message": message,
                "actor": actor,
                "at": now.isoformat(),
            }
            self._messages.append(payload)
            self._append_event_locked(kind="note.posted", actor=actor, data=payload, at=now)
            return payload

    def create_task(
        self,
        *,
        title: str,
        created_by: str,
        payload: dict[str, Any] | None = None,
        required_role: str | None = None,
        required_capabilities: list[str] | None = None,
        priority: int = 0,
        dependencies: list[str] | None = None,
        max_attempts: int = 3,
    ) -> dict[str, Any]:
        if max_attempts < 1:
            raise ValidationError("max_attempts must be >= 1")

        now = utc_now()
        deps = dependencies or []
        with self._lock:
            if created_by != "system" and created_by not in self._agents:
                raise ValidationError(
                    f"task creator '{created_by}' is not registered (or use 'system')"
                )
            missing = [task_id for task_id in deps if task_id not in self._tasks]
            if missing:
                raise ValidationError(
                    f"unknown dependency task ids: {', '.join(sorted(missing))}"
                )

            task = BlackboardTask(
                task_id=uuid.uuid4().hex,
                title=title,
                created_by=created_by,
                payload=payload or {},
                required_role=required_role,
                required_capabilities=set(required_capabilities or []),
                priority=priority,
                dependencies=deps,
                max_attempts=max_attempts,
                created_at=now,
                updated_at=now,
            )
            self._tasks[task.task_id] = task
            self._append_event_locked(
                kind="task.created",
                actor=created_by,
                data={
                    "task_id": task.task_id,
                    "title": task.title,
                    "required_role": required_role,
                    "required_capabilities": sorted(task.required_capabilities),
                    "priority": priority,
                    "dependencies": deps,
                },
                at=now,
            )
            return task.to_dict()

    def claim_task(self, *, agent_id: str) -> dict[str, Any] | None:
        now = utc_now()
        with self._lock:
            self._reclaim_expired_locked(now)
            self._sweep_dependency_failures_locked(now)

            agent = self._agents.get(agent_id)
            if agent is None:
                raise NotFoundError(f"agent '{agent_id}' not found")

            current_task_id = agent.get("active_task_id")
            if current_task_id:
                current = self._tasks.get(current_task_id)
                if (
                    current
                    and current.state == "running"
                    and current.owner_agent_id == agent_id
                    and current.lease_expires_at
                    and current.lease_expires_at > now
                ):
                    raise ConflictError(
                        f"agent '{agent_id}' already has active task '{current_task_id}'"
                    )
                agent["active_task_id"] = None
                agent["state"] = "idle"

            candidates = self._ready_tasks_for_agent_locked(agent)
            if not candidates:
                agent["state"] = "idle"
                agent["last_seen_at"] = now
                return None

            task = candidates[0]
            task.state = "running"
            task.attempt += 1
            task.owner_agent_id = agent_id
            task.error = None
            task.lease_expires_at = now + timedelta(seconds=self._lease_seconds)
            task.updated_at = now

            agent["state"] = "busy"
            agent["active_task_id"] = task.task_id
            agent["last_seen_at"] = now

            self._append_event_locked(
                kind="task.claimed",
                actor=agent_id,
                data={"task_id": task.task_id, "attempt": task.attempt},
                at=now,
            )
            return task.to_dict()

    def heartbeat_task(self, *, task_id: str, agent_id: str) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise NotFoundError(f"task '{task_id}' not found")
            if task.state != "running":
                raise ConflictError(f"task '{task_id}' is not running")
            if task.owner_agent_id != agent_id:
                raise ConflictError(
                    f"task '{task_id}' is owned by '{task.owner_agent_id}', not '{agent_id}'"
                )

            agent = self._agents.get(agent_id)
            if agent is None:
                raise NotFoundError(f"agent '{agent_id}' not found")

            task.lease_expires_at = now + timedelta(seconds=self._lease_seconds)
            task.updated_at = now
            agent["last_seen_at"] = now
            self._append_event_locked(
                kind="task.heartbeat",
                actor=agent_id,
                data={"task_id": task_id},
                at=now,
            )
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
            if task.owner_agent_id != agent_id:
                raise ConflictError(
                    f"task '{task_id}' is owned by '{task.owner_agent_id}', not '{agent_id}'"
                )

            task.state = "completed"
            task.owner_agent_id = None
            task.lease_expires_at = None
            task.result = result or {}
            task.updated_at = now

            agent = self._agents.get(agent_id)
            if agent:
                agent["state"] = "idle"
                agent["active_task_id"] = None
                agent["last_seen_at"] = now

            self._append_event_locked(
                kind="task.completed",
                actor=agent_id,
                data={"task_id": task_id},
                at=now,
            )
            return task.to_dict()

    def fail_task(
        self,
        *,
        task_id: str,
        agent_id: str,
        error: str,
        retryable: bool = True,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise NotFoundError(f"task '{task_id}' not found")
            if task.state != "running":
                raise ConflictError(f"task '{task_id}' is not running")
            if task.owner_agent_id != agent_id:
                raise ConflictError(
                    f"task '{task_id}' is owned by '{task.owner_agent_id}', not '{agent_id}'"
                )

            task.error = error
            task.owner_agent_id = None
            task.lease_expires_at = None
            task.updated_at = now

            if retryable and task.attempt < task.max_attempts:
                task.state = "pending"
                event_kind = "task.failed_retryable"
            else:
                task.state = "failed"
                event_kind = "task.failed_terminal"

            agent = self._agents.get(agent_id)
            if agent:
                agent["state"] = "idle"
                agent["active_task_id"] = None
                agent["last_seen_at"] = now

            self._append_event_locked(
                kind=event_kind,
                actor=agent_id,
                data={"task_id": task_id, "error": error},
                at=now,
            )
            return task.to_dict()

    def list_tasks(self, *, state: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            now = utc_now()
            self._reclaim_expired_locked(now)
            self._sweep_dependency_failures_locked(now)

            tasks = sorted(self._tasks.values(), key=lambda item: item.created_at)
            output: list[dict[str, Any]] = []
            for task in tasks:
                if state and task.state != state:
                    continue
                payload = task.to_dict()
                if task.state == "pending":
                    blocked_by = self._blocked_by_locked(task)
                    payload["ready"] = not blocked_by
                    payload["blocked_by"] = blocked_by
                output.append(payload)
            return output

    def list_events(
        self,
        *,
        since_seq: int = 0,
        kinds: list[str] | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        if limit < 1 or limit > 5000:
            raise ValidationError("limit must be in range 1..5000")

        with self._lock:
            selected: list[dict[str, Any]] = []
            kind_filter = set(kinds or [])
            for event in self._events:
                if event.seq <= since_seq:
                    continue
                if kind_filter and event.kind not in kind_filter:
                    continue
                selected.append(event.to_dict())
                if len(selected) >= limit:
                    break
            return selected

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "last_seq": self._events[-1].seq if self._events else 0,
                "agents": [self._agent_payload(agent) for agent in self._agents.values()],
                "tasks": [task.to_dict() for task in self._tasks.values()],
                "messages": list(self._messages),
                "metrics": self.metrics(),
            }

    def metrics(self) -> dict[str, Any]:
        with self._lock:
            now = utc_now()
            expired_reclaimed = self._reclaim_expired_locked(now)
            dependency_failed = self._sweep_dependency_failures_locked(now)

            task_counts = Counter(task.state for task in self._tasks.values())
            ready_pending = sum(
                1
                for task in self._tasks.values()
                if task.state == "pending" and not self._blocked_by_locked(task)
            )
            blocked_pending = sum(
                1
                for task in self._tasks.values()
                if task.state == "pending" and self._blocked_by_locked(task)
            )
            agent_counts = Counter(agent["state"] for agent in self._agents.values())

            return {
                "tasks_total": len(self._tasks),
                "agents_total": len(self._agents),
                "events_total": len(self._events),
                "task_counts": dict(task_counts),
                "agent_counts": dict(agent_counts),
                "ready_pending": ready_pending,
                "blocked_pending": blocked_pending,
                "expired_reclaimed": expired_reclaimed,
                "dependency_failed": dependency_failed,
            }

    def _ready_tasks_for_agent_locked(self, agent: dict[str, Any]) -> list[BlackboardTask]:
        agent_role = agent["role"]
        agent_capabilities = set(agent.get("capabilities", []))

        candidates: list[BlackboardTask] = []
        for task in self._tasks.values():
            if task.state != "pending":
                continue
            if self._blocked_by_locked(task):
                continue
            if task.required_role and task.required_role != agent_role:
                continue
            if not task.required_capabilities.issubset(agent_capabilities):
                continue
            candidates.append(task)

        candidates.sort(
            key=lambda item: (-item.priority, item.created_at.timestamp(), item.task_id)
        )
        return candidates

    def _blocked_by_locked(self, task: BlackboardTask) -> list[str]:
        blocked: list[str] = []
        for dep_task_id in task.dependencies:
            dep = self._tasks.get(dep_task_id)
            if dep is None:
                blocked.append(dep_task_id)
                continue
            if dep.state != "completed":
                blocked.append(dep_task_id)
        return blocked

    def _sweep_dependency_failures_locked(self, now: datetime) -> int:
        converted = 0
        for task in self._tasks.values():
            if task.state != "pending":
                continue
            for dep_task_id in task.dependencies:
                dep = self._tasks.get(dep_task_id)
                if dep and dep.state == "failed":
                    task.state = "failed"
                    task.error = f"dependency '{dep_task_id}' failed"
                    task.updated_at = now
                    self._append_event_locked(
                        kind="task.dependency_failed",
                        actor="system",
                        data={"task_id": task.task_id, "dependency": dep_task_id},
                        at=now,
                    )
                    converted += 1
                    break
        return converted

    def _reclaim_expired_locked(self, now: datetime) -> int:
        reclaimed = 0
        for task in self._tasks.values():
            if task.state != "running":
                continue
            if not task.lease_expires_at or task.lease_expires_at > now:
                continue

            owner_agent_id = task.owner_agent_id
            if owner_agent_id:
                owner = self._agents.get(owner_agent_id)
                if owner and owner.get("active_task_id") == task.task_id:
                    owner["active_task_id"] = None
                    owner["state"] = "idle"

            task.owner_agent_id = None
            task.lease_expires_at = None
            task.error = "task lease expired"
            task.updated_at = now
            if task.attempt < task.max_attempts:
                task.state = "pending"
                event_kind = "task.lease_expired_requeued"
            else:
                task.state = "failed"
                event_kind = "task.lease_expired_terminal"

            self._append_event_locked(
                kind=event_kind,
                actor="system",
                data={"task_id": task.task_id},
                at=now,
            )
            reclaimed += 1
        return reclaimed

    def _append_event_locked(
        self,
        *,
        kind: str,
        actor: str,
        data: dict[str, Any],
        at: datetime,
    ) -> BlackboardEvent:
        event = BlackboardEvent(
            seq=len(self._events) + 1,
            at=at,
            kind=kind,
            actor=actor,
            data=data,
        )
        self._events.append(event)
        return event

    def _agent_payload(self, agent: dict[str, Any]) -> dict[str, Any]:
        return {
            "agent_id": agent["agent_id"],
            "role": agent["role"],
            "capabilities": list(agent["capabilities"]),
            "metadata": dict(agent["metadata"]),
            "state": agent["state"],
            "active_task_id": agent["active_task_id"],
            "registered_at": agent["registered_at"].isoformat(),
            "last_seen_at": agent["last_seen_at"].isoformat(),
        }
