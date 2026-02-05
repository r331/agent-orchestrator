from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from threading import RLock
from typing import Any

from .errors import ConflictError, NotFoundError, OrchestratorError, ValidationError
from .models import Agent, AgentState, Task, TaskState, utc_now


class OrchestratorStore:
    def __init__(self, lease_seconds: int = 120) -> None:
        self._lock = RLock()
        self._agents: dict[str, Agent] = {}
        self._tasks: dict[str, Task] = {}
        self._lease_seconds = lease_seconds

    def register_agent(
        self,
        *,
        agent_id: str,
        role: str,
        capabilities: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> Agent:
        timestamp = now or utc_now()
        capabilities_set = set(capabilities or [])
        metadata_map = metadata or {}

        with self._lock:
            if agent_id in self._agents:
                agent = self._agents[agent_id]
                agent.role = role
                agent.capabilities = capabilities_set
                agent.metadata = metadata_map
                agent.last_seen_at = timestamp
                return agent

            agent = Agent(
                agent_id=agent_id,
                role=role,
                capabilities=capabilities_set,
                metadata=metadata_map,
                registered_at=timestamp,
                last_seen_at=timestamp,
            )
            self._agents[agent_id] = agent
            return agent

    def heartbeat_agent(self, *, agent_id: str, now: datetime | None = None) -> Agent:
        timestamp = now or utc_now()
        with self._lock:
            agent = self._agents.get(agent_id)
            if agent is None:
                raise NotFoundError(f"agent '{agent_id}' not found")
            agent.last_seen_at = timestamp
            return agent

    def list_agents(self) -> list[dict[str, Any]]:
        with self._lock:
            agents = sorted(self._agents.values(), key=lambda item: item.registered_at)
            return [agent.to_dict() for agent in agents]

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
        now: datetime | None = None,
    ) -> Task:
        if max_attempts < 1:
            raise ValidationError("max_attempts must be >= 1")

        timestamp = now or utc_now()
        dependencies = dependencies or []

        with self._lock:
            if created_by != "system" and created_by not in self._agents:
                raise ValidationError(
                    f"task creator '{created_by}' is not registered (or use 'system')"
                )
            missing = [task_id for task_id in dependencies if task_id not in self._tasks]
            if missing:
                raise ValidationError(
                    f"unknown dependency task ids: {', '.join(sorted(missing))}"
                )

            task = Task(
                title=title,
                created_by=created_by,
                payload=payload or {},
                required_role=required_role,
                required_capabilities=set(required_capabilities or []),
                priority=priority,
                dependencies=dependencies,
                max_attempts=max_attempts,
                created_at=timestamp,
                updated_at=timestamp,
            )
            task.add_event("created", agent_id=created_by, at=timestamp)
            self._tasks[task.task_id] = task
            return task

    def claim_task(self, *, agent_id: str, now: datetime | None = None) -> Task | None:
        timestamp = now or utc_now()
        with self._lock:
            self._reclaim_expired_locked(timestamp)
            self._sweep_dependency_failures_locked(timestamp)

            agent = self._agents.get(agent_id)
            if agent is None:
                raise NotFoundError(f"agent '{agent_id}' not found")

            if agent.active_task_id:
                current = self._tasks.get(agent.active_task_id)
                if (
                    current
                    and current.state == TaskState.RUNNING
                    and current.owner_agent_id == agent_id
                    and current.lease_expires_at
                    and current.lease_expires_at > timestamp
                ):
                    raise ConflictError(
                        f"agent '{agent_id}' already has active task '{agent.active_task_id}'"
                    )
                agent.active_task_id = None
                agent.state = AgentState.IDLE

            candidates = self._ready_tasks_for_agent_locked(agent)
            if not candidates:
                agent.state = AgentState.IDLE
                agent.last_seen_at = timestamp
                return None

            task = candidates[0]
            task.state = TaskState.RUNNING
            task.attempt += 1
            task.owner_agent_id = agent_id
            task.error = None
            task.lease_expires_at = timestamp + timedelta(seconds=self._lease_seconds)
            task.add_event("claimed", agent_id=agent_id, at=timestamp)

            agent.state = AgentState.BUSY
            agent.active_task_id = task.task_id
            agent.last_seen_at = timestamp
            return task

    def heartbeat_task(
        self, *, task_id: str, agent_id: str, now: datetime | None = None
    ) -> Task:
        timestamp = now or utc_now()
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise NotFoundError(f"task '{task_id}' not found")
            if task.state != TaskState.RUNNING:
                raise ConflictError(f"task '{task_id}' is not running")
            if task.owner_agent_id != agent_id:
                raise ConflictError(
                    f"task '{task_id}' is owned by '{task.owner_agent_id}', not '{agent_id}'"
                )

            agent = self._agents.get(agent_id)
            if agent is None:
                raise NotFoundError(f"agent '{agent_id}' not found")

            task.lease_expires_at = timestamp + timedelta(seconds=self._lease_seconds)
            task.add_event("heartbeat", agent_id=agent_id, at=timestamp)
            agent.last_seen_at = timestamp
            return task

    def complete_task(
        self,
        *,
        task_id: str,
        agent_id: str,
        result: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> Task:
        timestamp = now or utc_now()
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise NotFoundError(f"task '{task_id}' not found")
            if task.state != TaskState.RUNNING:
                raise ConflictError(f"task '{task_id}' is not running")
            if task.owner_agent_id != agent_id:
                raise ConflictError(
                    f"task '{task_id}' is owned by '{task.owner_agent_id}', not '{agent_id}'"
                )

            task.state = TaskState.COMPLETED
            task.owner_agent_id = None
            task.lease_expires_at = None
            task.result = result or {}
            task.add_event("completed", agent_id=agent_id, at=timestamp)

            agent = self._agents.get(agent_id)
            if agent:
                agent.state = AgentState.IDLE
                agent.active_task_id = None
                agent.last_seen_at = timestamp

            return task

    def fail_task(
        self,
        *,
        task_id: str,
        agent_id: str,
        error: str,
        retryable: bool = True,
        now: datetime | None = None,
    ) -> Task:
        timestamp = now or utc_now()
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise NotFoundError(f"task '{task_id}' not found")
            if task.state != TaskState.RUNNING:
                raise ConflictError(f"task '{task_id}' is not running")
            if task.owner_agent_id != agent_id:
                raise ConflictError(
                    f"task '{task_id}' is owned by '{task.owner_agent_id}', not '{agent_id}'"
                )

            task.error = error
            task.owner_agent_id = None
            task.lease_expires_at = None

            if retryable and task.attempt < task.max_attempts:
                task.state = TaskState.PENDING
                task.add_event("failed_retryable", agent_id=agent_id, note=error, at=timestamp)
            else:
                task.state = TaskState.FAILED
                task.add_event("failed_terminal", agent_id=agent_id, note=error, at=timestamp)

            agent = self._agents.get(agent_id)
            if agent:
                agent.state = AgentState.IDLE
                agent.active_task_id = None
                agent.last_seen_at = timestamp

            return task

    def list_tasks(self, state: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            timestamp = utc_now()
            self._reclaim_expired_locked(timestamp)
            self._sweep_dependency_failures_locked(timestamp)

            tasks = sorted(self._tasks.values(), key=lambda item: item.created_at)
            output: list[dict[str, Any]] = []
            for task in tasks:
                if state and task.state.value != state:
                    continue
                payload = task.to_dict()
                if task.state == TaskState.PENDING:
                    blocked_by = self._blocked_by_locked(task)
                    payload["ready"] = not blocked_by
                    payload["blocked_by"] = blocked_by
                output.append(payload)
            return output

    def metrics(self) -> dict[str, Any]:
        with self._lock:
            timestamp = utc_now()
            expired_reclaimed = self._reclaim_expired_locked(timestamp)
            dependency_failed = self._sweep_dependency_failures_locked(timestamp)

            task_counts = Counter(task.state.value for task in self._tasks.values())
            ready_pending = sum(
                1
                for task in self._tasks.values()
                if task.state == TaskState.PENDING and not self._blocked_by_locked(task)
            )
            blocked_pending = sum(
                1
                for task in self._tasks.values()
                if task.state == TaskState.PENDING and self._blocked_by_locked(task)
            )
            agent_counts = Counter(agent.state.value for agent in self._agents.values())

            return {
                "tasks_total": len(self._tasks),
                "agents_total": len(self._agents),
                "task_counts": dict(task_counts),
                "agent_counts": dict(agent_counts),
                "ready_pending": ready_pending,
                "blocked_pending": blocked_pending,
                "expired_reclaimed": expired_reclaimed,
                "dependency_failed": dependency_failed,
            }

    def _ready_tasks_for_agent_locked(self, agent: Agent) -> list[Task]:
        candidates: list[Task] = []
        for task in self._tasks.values():
            if task.state != TaskState.PENDING:
                continue
            if self._blocked_by_locked(task):
                continue
            if task.required_role and task.required_role != agent.role:
                continue
            if not task.required_capabilities.issubset(agent.capabilities):
                continue
            candidates.append(task)

        candidates.sort(
            key=lambda item: (-item.priority, item.created_at.timestamp(), item.task_id)
        )
        return candidates

    def _blocked_by_locked(self, task: Task) -> list[str]:
        blocked_by: list[str] = []
        for dep_task_id in task.dependencies:
            dep = self._tasks.get(dep_task_id)
            if dep is None:
                blocked_by.append(dep_task_id)
                continue
            if dep.state != TaskState.COMPLETED:
                blocked_by.append(dep_task_id)
        return blocked_by

    def _sweep_dependency_failures_locked(self, now: datetime) -> int:
        converted = 0
        for task in self._tasks.values():
            if task.state != TaskState.PENDING:
                continue
            for dep_task_id in task.dependencies:
                dep = self._tasks.get(dep_task_id)
                if dep and dep.state == TaskState.FAILED:
                    task.state = TaskState.FAILED
                    task.error = f"dependency '{dep_task_id}' failed"
                    task.add_event(
                        "dependency_failed",
                        note=f"dependency '{dep_task_id}' failed",
                        at=now,
                    )
                    converted += 1
                    break
        return converted

    def _reclaim_expired_locked(self, now: datetime) -> int:
        reclaimed = 0
        for task in self._tasks.values():
            if task.state != TaskState.RUNNING:
                continue
            if not task.lease_expires_at or task.lease_expires_at > now:
                continue

            owner_agent_id = task.owner_agent_id
            if owner_agent_id:
                owner = self._agents.get(owner_agent_id)
                if owner and owner.active_task_id == task.task_id:
                    owner.active_task_id = None
                    owner.state = AgentState.IDLE

            task.owner_agent_id = None
            task.lease_expires_at = None
            task.error = "task lease expired"
            if task.attempt < task.max_attempts:
                task.state = TaskState.PENDING
                task.add_event("lease_expired_requeued", note="lease expired", at=now)
            else:
                task.state = TaskState.FAILED
                task.add_event("lease_expired_terminal", note="lease expired", at=now)
            reclaimed += 1
        return reclaimed
