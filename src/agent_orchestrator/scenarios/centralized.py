from __future__ import annotations

from typing import Any

from ..store import OrchestratorStore


class CentralizedRoleQueue:
    """Production-oriented facade for role-based centralized orchestration."""

    def __init__(self, lease_seconds: int = 120) -> None:
        self._store = OrchestratorStore(lease_seconds=lease_seconds)

    def register_agent(
        self,
        *,
        agent_id: str,
        role: str,
        capabilities: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self._store.register_agent(
            agent_id=agent_id,
            role=role,
            capabilities=capabilities,
            metadata=metadata,
        ).to_dict()

    def heartbeat_agent(self, *, agent_id: str) -> dict[str, Any]:
        return self._store.heartbeat_agent(agent_id=agent_id).to_dict()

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
        return self._store.create_task(
            title=title,
            created_by=created_by,
            payload=payload,
            required_role=required_role,
            required_capabilities=required_capabilities,
            priority=priority,
            dependencies=dependencies,
            max_attempts=max_attempts,
        ).to_dict()

    def claim_task(self, *, agent_id: str) -> dict[str, Any] | None:
        task = self._store.claim_task(agent_id=agent_id)
        return task.to_dict() if task else None

    def heartbeat_task(self, *, task_id: str, agent_id: str) -> dict[str, Any]:
        return self._store.heartbeat_task(task_id=task_id, agent_id=agent_id).to_dict()

    def complete_task(
        self,
        *,
        task_id: str,
        agent_id: str,
        result: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self._store.complete_task(
            task_id=task_id,
            agent_id=agent_id,
            result=result,
        ).to_dict()

    def fail_task(
        self,
        *,
        task_id: str,
        agent_id: str,
        error: str,
        retryable: bool = True,
    ) -> dict[str, Any]:
        return self._store.fail_task(
            task_id=task_id,
            agent_id=agent_id,
            error=error,
            retryable=retryable,
        ).to_dict()

    def list_agents(self) -> list[dict[str, Any]]:
        return self._store.list_agents()

    def list_tasks(self, *, state: str | None = None) -> list[dict[str, Any]]:
        return self._store.list_tasks(state=state)

    def metrics(self) -> dict[str, Any]:
        return self._store.metrics()
