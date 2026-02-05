from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from threading import RLock
from typing import Any
import uuid

from ..errors import AuthorizationError, ConflictError, NotFoundError, ValidationError
from ..models import utc_now


@dataclass(slots=True)
class PlanStep:
    step_id: str
    title: str
    required_capabilities: set[str] = field(default_factory=set)
    dependencies: list[str] = field(default_factory=list)
    priority: int = 0
    max_attempts: int = 3
    payload: dict[str, Any] = field(default_factory=dict)
    state: str = "pending"
    attempt: int = 0
    owner_agent_id: str | None = None
    lease_expires_at: datetime | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    created_order: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "title": self.title,
            "required_capabilities": sorted(self.required_capabilities),
            "dependencies": list(self.dependencies),
            "priority": self.priority,
            "max_attempts": self.max_attempts,
            "payload": self.payload,
            "state": self.state,
            "attempt": self.attempt,
            "owner_agent_id": self.owner_agent_id,
            "lease_expires_at": self.lease_expires_at.isoformat() if self.lease_expires_at else None,
            "result": self.result,
            "error": self.error,
        }


@dataclass(slots=True)
class Plan:
    plan_id: str
    goal: str
    created_by: str
    steps: dict[str, PlanStep]
    state: str = "active"
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "goal": self.goal,
            "created_by": self.created_by,
            "state": self.state,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "steps": [
                step.to_dict()
                for step in sorted(self.steps.values(), key=lambda item: item.created_order)
            ],
        }


class HierarchicalPlannerOrchestrator:
    """Planner/executor DAG orchestration model."""

    def __init__(self, lease_seconds: int = 120) -> None:
        self._lock = RLock()
        self._lease_seconds = lease_seconds
        self._agents: dict[str, dict[str, Any]] = {}
        self._plans: dict[str, Plan] = {}

    def register_agent(
        self,
        *,
        agent_id: str,
        role: str,
        capabilities: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if role not in {"planner", "executor"}:
            raise ValidationError("role must be 'planner' or 'executor'")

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
                    "active": None,
                    "registered_at": now,
                    "last_seen_at": now,
                }
                self._agents[agent_id] = agent
            else:
                agent["role"] = role
                agent["capabilities"] = sorted(set(capabilities or []))
                agent["metadata"] = metadata or {}
                agent["last_seen_at"] = now
            return self._agent_payload(agent)

    def create_plan(
        self,
        *,
        planner_id: str,
        goal: str,
        steps: list[dict[str, Any]],
        plan_id: str | None = None,
    ) -> dict[str, Any]:
        if not steps:
            raise ValidationError("steps cannot be empty")

        now = utc_now()
        with self._lock:
            planner = self._agents.get(planner_id)
            if planner is None:
                raise NotFoundError(f"agent '{planner_id}' not found")
            if planner["role"] != "planner":
                raise AuthorizationError("only planner agents can create plans")

            resolved_plan_id = plan_id or uuid.uuid4().hex
            if resolved_plan_id in self._plans:
                raise ConflictError(f"plan '{resolved_plan_id}' already exists")

            plan_steps = self._validate_and_build_steps(steps)
            plan = Plan(
                plan_id=resolved_plan_id,
                goal=goal,
                created_by=planner_id,
                steps=plan_steps,
                created_at=now,
                updated_at=now,
            )
            self._plans[resolved_plan_id] = plan
            return plan.to_dict()

    def claim_step(self, *, agent_id: str) -> dict[str, Any] | None:
        now = utc_now()
        with self._lock:
            self._reclaim_expired_locked(now)

            agent = self._agents.get(agent_id)
            if agent is None:
                raise NotFoundError(f"agent '{agent_id}' not found")
            if agent["role"] != "executor":
                raise AuthorizationError("only executor agents can claim steps")

            current = agent.get("active")
            if current:
                plan = self._plans.get(current["plan_id"])
                step = plan.steps.get(current["step_id"]) if plan else None
                if (
                    step
                    and step.state == "running"
                    and step.owner_agent_id == agent_id
                    and step.lease_expires_at
                    and step.lease_expires_at > now
                ):
                    raise ConflictError(
                        f"agent '{agent_id}' already owns active step '{step.step_id}'"
                    )
                agent["active"] = None
                agent["state"] = "idle"

            candidates = self._ready_steps_for_agent_locked(agent)
            if not candidates:
                agent["state"] = "idle"
                agent["last_seen_at"] = now
                return None

            selected_plan, selected_step = candidates[0]
            selected_step.state = "running"
            selected_step.attempt += 1
            selected_step.owner_agent_id = agent_id
            selected_step.error = None
            selected_step.lease_expires_at = now + timedelta(seconds=self._lease_seconds)
            selected_plan.updated_at = now

            agent["state"] = "busy"
            agent["active"] = {
                "plan_id": selected_plan.plan_id,
                "step_id": selected_step.step_id,
            }
            agent["last_seen_at"] = now

            return {
                "plan_id": selected_plan.plan_id,
                "goal": selected_plan.goal,
                "step": selected_step.to_dict(),
            }

    def heartbeat_step(self, *, plan_id: str, step_id: str, agent_id: str) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            plan, step = self._resolve_step_locked(plan_id=plan_id, step_id=step_id)
            if step.state != "running":
                raise ConflictError(f"step '{step_id}' is not running")
            if step.owner_agent_id != agent_id:
                raise ConflictError(
                    f"step '{step_id}' is owned by '{step.owner_agent_id}', not '{agent_id}'"
                )

            agent = self._agents.get(agent_id)
            if agent is None:
                raise NotFoundError(f"agent '{agent_id}' not found")

            step.lease_expires_at = now + timedelta(seconds=self._lease_seconds)
            plan.updated_at = now
            agent["last_seen_at"] = now
            return step.to_dict()

    def complete_step(
        self,
        *,
        plan_id: str,
        step_id: str,
        agent_id: str,
        result: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            plan, step = self._resolve_step_locked(plan_id=plan_id, step_id=step_id)
            if step.state != "running":
                raise ConflictError(f"step '{step_id}' is not running")
            if step.owner_agent_id != agent_id:
                raise ConflictError(
                    f"step '{step_id}' is owned by '{step.owner_agent_id}', not '{agent_id}'"
                )

            step.state = "completed"
            step.owner_agent_id = None
            step.lease_expires_at = None
            step.result = result or {}
            step.error = None

            self._release_agent_locked(agent_id=agent_id, now=now)
            self._refresh_plan_state_locked(plan, now)
            return plan.to_dict()

    def fail_step(
        self,
        *,
        plan_id: str,
        step_id: str,
        agent_id: str,
        error: str,
        retryable: bool = True,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            plan, step = self._resolve_step_locked(plan_id=plan_id, step_id=step_id)
            if step.state != "running":
                raise ConflictError(f"step '{step_id}' is not running")
            if step.owner_agent_id != agent_id:
                raise ConflictError(
                    f"step '{step_id}' is owned by '{step.owner_agent_id}', not '{agent_id}'"
                )

            step.error = error
            step.owner_agent_id = None
            step.lease_expires_at = None

            if retryable and step.attempt < step.max_attempts:
                step.state = "pending"
            else:
                step.state = "failed"
                self._propagate_failed_dependency_locked(plan, step.step_id, now)

            self._release_agent_locked(agent_id=agent_id, now=now)
            self._refresh_plan_state_locked(plan, now)
            return plan.to_dict()

    def list_plans(self, *, state: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            output = []
            for plan in sorted(self._plans.values(), key=lambda item: item.created_at):
                if state and plan.state != state:
                    continue
                output.append(plan.to_dict())
            return output

    def get_plan(self, *, plan_id: str) -> dict[str, Any]:
        with self._lock:
            plan = self._plans.get(plan_id)
            if plan is None:
                raise NotFoundError(f"plan '{plan_id}' not found")
            return plan.to_dict()

    def metrics(self) -> dict[str, Any]:
        with self._lock:
            step_counts: dict[str, int] = {}
            for plan in self._plans.values():
                for step in plan.steps.values():
                    step_counts[step.state] = step_counts.get(step.state, 0) + 1

            return {
                "plans_total": len(self._plans),
                "agents_total": len(self._agents),
                "plan_states": {
                    "active": sum(1 for p in self._plans.values() if p.state == "active"),
                    "completed": sum(1 for p in self._plans.values() if p.state == "completed"),
                    "failed": sum(1 for p in self._plans.values() if p.state == "failed"),
                },
                "step_states": step_counts,
            }

    def _validate_and_build_steps(self, steps: list[dict[str, Any]]) -> dict[str, PlanStep]:
        step_map: dict[str, PlanStep] = {}
        for index, raw in enumerate(steps):
            step_id = str(raw.get("step_id", "")).strip()
            title = str(raw.get("title", "")).strip()
            if not step_id:
                raise ValidationError("each step must include non-empty step_id")
            if not title:
                raise ValidationError(f"step '{step_id}' must include non-empty title")
            if step_id in step_map:
                raise ValidationError(f"duplicate step_id '{step_id}'")

            dependencies = raw.get("dependencies", [])
            if not isinstance(dependencies, list) or not all(
                isinstance(item, str) for item in dependencies
            ):
                raise ValidationError(f"step '{step_id}' dependencies must be list[str]")

            max_attempts = raw.get("max_attempts", 3)
            if not isinstance(max_attempts, int) or max_attempts < 1:
                raise ValidationError(f"step '{step_id}' max_attempts must be >= 1")

            priority = raw.get("priority", 0)
            if not isinstance(priority, int):
                raise ValidationError(f"step '{step_id}' priority must be an int")

            required_capabilities = raw.get("required_capabilities", [])
            if not isinstance(required_capabilities, list) or not all(
                isinstance(item, str) for item in required_capabilities
            ):
                raise ValidationError(
                    f"step '{step_id}' required_capabilities must be list[str]"
                )

            payload = raw.get("payload", {})
            if not isinstance(payload, dict):
                raise ValidationError(f"step '{step_id}' payload must be object")

            step_map[step_id] = PlanStep(
                step_id=step_id,
                title=title,
                required_capabilities=set(item.strip() for item in required_capabilities if item.strip()),
                dependencies=[item.strip() for item in dependencies if item.strip()],
                priority=priority,
                max_attempts=max_attempts,
                payload=payload,
                created_order=index,
            )

        for step in step_map.values():
            missing = [dep for dep in step.dependencies if dep not in step_map]
            if missing:
                raise ValidationError(
                    f"step '{step.step_id}' has missing dependencies: {', '.join(sorted(missing))}"
                )
            if step.step_id in step.dependencies:
                raise ValidationError(f"step '{step.step_id}' cannot depend on itself")

        self._assert_acyclic(step_map)
        return step_map

    def _assert_acyclic(self, step_map: dict[str, PlanStep]) -> None:
        visiting: set[str] = set()
        visited: set[str] = set()

        def dfs(step_id: str) -> None:
            if step_id in visiting:
                raise ValidationError(f"cycle detected at step '{step_id}'")
            if step_id in visited:
                return
            visiting.add(step_id)
            for dep in step_map[step_id].dependencies:
                dfs(dep)
            visiting.remove(step_id)
            visited.add(step_id)

        for step_id in step_map:
            dfs(step_id)

    def _resolve_step_locked(self, *, plan_id: str, step_id: str) -> tuple[Plan, PlanStep]:
        plan = self._plans.get(plan_id)
        if plan is None:
            raise NotFoundError(f"plan '{plan_id}' not found")
        step = plan.steps.get(step_id)
        if step is None:
            raise NotFoundError(f"step '{step_id}' not found in plan '{plan_id}'")
        return plan, step

    def _ready_steps_for_agent_locked(self, agent: dict[str, Any]) -> list[tuple[Plan, PlanStep]]:
        capabilities = set(agent.get("capabilities", []))
        candidates: list[tuple[Plan, PlanStep]] = []

        for plan in self._plans.values():
            if plan.state != "active":
                continue
            for step in plan.steps.values():
                if step.state != "pending":
                    continue
                if not step.required_capabilities.issubset(capabilities):
                    continue
                if any(plan.steps[dep].state != "completed" for dep in step.dependencies):
                    continue
                candidates.append((plan, step))

        candidates.sort(
            key=lambda pair: (
                -pair[1].priority,
                pair[0].created_at.timestamp(),
                pair[1].created_order,
                pair[1].step_id,
            )
        )
        return candidates

    def _propagate_failed_dependency_locked(self, plan: Plan, failed_step_id: str, now: datetime) -> None:
        changed = True
        while changed:
            changed = False
            for step in plan.steps.values():
                if step.state != "pending":
                    continue
                if any(plan.steps[dep].state in {"failed", "blocked"} for dep in step.dependencies):
                    step.state = "blocked"
                    step.error = f"dependency chain failed due to '{failed_step_id}'"
                    changed = True

        plan.updated_at = now

    def _refresh_plan_state_locked(self, plan: Plan, now: datetime) -> None:
        states = {step.state for step in plan.steps.values()}
        if states == {"completed"}:
            plan.state = "completed"
        elif states.issubset({"completed", "failed", "blocked"}):
            plan.state = "failed"
        else:
            plan.state = "active"
        plan.updated_at = now

    def _release_agent_locked(self, *, agent_id: str, now: datetime) -> None:
        agent = self._agents.get(agent_id)
        if agent:
            agent["state"] = "idle"
            agent["active"] = None
            agent["last_seen_at"] = now

    def _reclaim_expired_locked(self, now: datetime) -> None:
        for plan in self._plans.values():
            for step in plan.steps.values():
                if step.state != "running":
                    continue
                if not step.lease_expires_at or step.lease_expires_at > now:
                    continue

                owner = step.owner_agent_id
                step.owner_agent_id = None
                step.lease_expires_at = None
                step.error = "step lease expired"
                if step.attempt < step.max_attempts:
                    step.state = "pending"
                else:
                    step.state = "failed"
                    self._propagate_failed_dependency_locked(plan, step.step_id, now)

                if owner:
                    self._release_agent_locked(agent_id=owner, now=now)
                self._refresh_plan_state_locked(plan, now)

    def _agent_payload(self, agent: dict[str, Any]) -> dict[str, Any]:
        return {
            "agent_id": agent["agent_id"],
            "role": agent["role"],
            "capabilities": list(agent["capabilities"]),
            "metadata": dict(agent["metadata"]),
            "state": agent["state"],
            "active": agent["active"],
            "registered_at": agent["registered_at"].isoformat(),
            "last_seen_at": agent["last_seen_at"].isoformat(),
        }
