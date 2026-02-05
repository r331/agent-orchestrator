from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
import uuid


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AgentState(str, Enum):
    IDLE = "idle"
    BUSY = "busy"
    OFFLINE = "offline"


class TaskState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(slots=True)
class TaskEvent:
    at: datetime
    event: str
    agent_id: str | None = None
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "at": self.at.isoformat(),
            "event": self.event,
            "agent_id": self.agent_id,
            "note": self.note,
        }


@dataclass(slots=True)
class Agent:
    agent_id: str
    role: str
    capabilities: set[str] = field(default_factory=set)
    metadata: dict[str, Any] = field(default_factory=dict)
    state: AgentState = AgentState.IDLE
    active_task_id: str | None = None
    registered_at: datetime = field(default_factory=utc_now)
    last_seen_at: datetime = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "role": self.role,
            "capabilities": sorted(self.capabilities),
            "metadata": self.metadata,
            "state": self.state.value,
            "active_task_id": self.active_task_id,
            "registered_at": self.registered_at.isoformat(),
            "last_seen_at": self.last_seen_at.isoformat(),
        }


@dataclass(slots=True)
class Task:
    title: str
    created_by: str
    payload: dict[str, Any] = field(default_factory=dict)
    required_role: str | None = None
    required_capabilities: set[str] = field(default_factory=set)
    priority: int = 0
    dependencies: list[str] = field(default_factory=list)
    max_attempts: int = 3
    task_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    state: TaskState = TaskState.PENDING
    attempt: int = 0
    owner_agent_id: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    lease_expires_at: datetime | None = None
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    history: list[TaskEvent] = field(default_factory=list)

    def add_event(
        self,
        event: str,
        *,
        agent_id: str | None = None,
        note: str | None = None,
        at: datetime | None = None,
    ) -> None:
        timestamp = at or utc_now()
        self.updated_at = timestamp
        self.history.append(TaskEvent(at=timestamp, event=event, agent_id=agent_id, note=note))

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
            "state": self.state.value,
            "attempt": self.attempt,
            "owner_agent_id": self.owner_agent_id,
            "result": self.result,
            "error": self.error,
            "lease_expires_at": self.lease_expires_at.isoformat() if self.lease_expires_at else None,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "history": [event.to_dict() for event in self.history],
        }
