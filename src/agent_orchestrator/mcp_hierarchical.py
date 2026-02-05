from __future__ import annotations

from typing import Any

from .errors import ValidationError
from .mcp import MCPServer, ToolDefinition
from .mcp.argparse import (
    optional_bool,
    optional_object,
    optional_str,
    optional_str_list,
    require_str,
)
from .scenarios import HierarchicalPlannerOrchestrator


def build_server(lease_seconds: int = 120) -> MCPServer:
    orchestrator = HierarchicalPlannerOrchestrator(lease_seconds=lease_seconds)

    def register_agent(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.register_agent(
            agent_id=require_str(args, "agent_id"),
            role=require_str(args, "role"),
            capabilities=optional_str_list(args, "capabilities"),
            metadata=optional_object(args, "metadata"),
        )

    def create_plan(args: dict[str, Any]) -> dict[str, Any]:
        steps = args.get("steps")
        if not isinstance(steps, list) or not all(isinstance(item, dict) for item in steps):
            raise ValidationError("'steps' must be a list of objects")

        return orchestrator.create_plan(
            planner_id=require_str(args, "planner_id"),
            goal=require_str(args, "goal"),
            steps=steps,
            plan_id=optional_str(args, "plan_id"),
        )

    def claim_step(args: dict[str, Any]) -> dict[str, Any]:
        return {"assignment": orchestrator.claim_step(agent_id=require_str(args, "agent_id"))}

    def heartbeat_step(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.heartbeat_step(
            plan_id=require_str(args, "plan_id"),
            step_id=require_str(args, "step_id"),
            agent_id=require_str(args, "agent_id"),
        )

    def complete_step(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.complete_step(
            plan_id=require_str(args, "plan_id"),
            step_id=require_str(args, "step_id"),
            agent_id=require_str(args, "agent_id"),
            result=optional_object(args, "result"),
        )

    def fail_step(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.fail_step(
            plan_id=require_str(args, "plan_id"),
            step_id=require_str(args, "step_id"),
            agent_id=require_str(args, "agent_id"),
            error=require_str(args, "error"),
            retryable=optional_bool(args, "retryable", True),
        )

    def list_plans(args: dict[str, Any]) -> dict[str, Any]:
        return {"plans": orchestrator.list_plans(state=optional_str(args, "state"))}

    def get_plan(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.get_plan(plan_id=require_str(args, "plan_id"))

    def metrics(_: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.metrics()

    tools = [
        ToolDefinition(
            name="register_agent",
            description="Register planner or executor agent for hierarchical orchestration.",
            input_schema={
                "type": "object",
                "required": ["agent_id", "role"],
                "properties": {
                    "agent_id": {"type": "string"},
                    "role": {"type": "string", "enum": ["planner", "executor"]},
                    "capabilities": {"type": "array", "items": {"type": "string"}},
                    "metadata": {"type": "object"},
                },
            },
            handler=register_agent,
        ),
        ToolDefinition(
            name="create_plan",
            description="Create a DAG plan from planner with dependency-aware steps.",
            input_schema={
                "type": "object",
                "required": ["planner_id", "goal", "steps"],
                "properties": {
                    "planner_id": {"type": "string"},
                    "goal": {"type": "string"},
                    "plan_id": {"type": "string"},
                    "steps": {
                        "type": "array",
                        "items": {"type": "object"},
                    },
                },
            },
            handler=create_plan,
        ),
        ToolDefinition(
            name="claim_step",
            description="Claim the next ready leaf step for executor.",
            input_schema={
                "type": "object",
                "required": ["agent_id"],
                "properties": {"agent_id": {"type": "string"}},
            },
            handler=claim_step,
        ),
        ToolDefinition(
            name="heartbeat_step",
            description="Renew lease for running step.",
            input_schema={
                "type": "object",
                "required": ["plan_id", "step_id", "agent_id"],
                "properties": {
                    "plan_id": {"type": "string"},
                    "step_id": {"type": "string"},
                    "agent_id": {"type": "string"},
                },
            },
            handler=heartbeat_step,
        ),
        ToolDefinition(
            name="complete_step",
            description="Complete step execution and unblock dependents.",
            input_schema={
                "type": "object",
                "required": ["plan_id", "step_id", "agent_id"],
                "properties": {
                    "plan_id": {"type": "string"},
                    "step_id": {"type": "string"},
                    "agent_id": {"type": "string"},
                    "result": {"type": "object"},
                },
            },
            handler=complete_step,
        ),
        ToolDefinition(
            name="fail_step",
            description="Fail step execution with optional retry.",
            input_schema={
                "type": "object",
                "required": ["plan_id", "step_id", "agent_id", "error"],
                "properties": {
                    "plan_id": {"type": "string"},
                    "step_id": {"type": "string"},
                    "agent_id": {"type": "string"},
                    "error": {"type": "string"},
                    "retryable": {"type": "boolean"},
                },
            },
            handler=fail_step,
        ),
        ToolDefinition(
            name="list_plans",
            description="List plans filtered by state.",
            input_schema={
                "type": "object",
                "properties": {"state": {"type": "string"}},
            },
            handler=list_plans,
        ),
        ToolDefinition(
            name="get_plan",
            description="Fetch full plan state including steps.",
            input_schema={
                "type": "object",
                "required": ["plan_id"],
                "properties": {"plan_id": {"type": "string"}},
            },
            handler=get_plan,
        ),
        ToolDefinition(
            name="metrics",
            description="Get planner/executor orchestration metrics.",
            input_schema={"type": "object", "properties": {}},
            handler=metrics,
        ),
    ]

    return MCPServer(name="hierarchical-planner-executors", version="1.0.0", tools=tools)


def main() -> None:
    build_server().run_stdio()


if __name__ == "__main__":
    main()
