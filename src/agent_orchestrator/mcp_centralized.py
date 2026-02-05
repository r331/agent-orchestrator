from __future__ import annotations

from typing import Any

from .mcp import MCPServer, ToolDefinition
from .mcp.argparse import (
    optional_bool,
    optional_int,
    optional_object,
    optional_str,
    optional_str_list,
    require_str,
)
from .scenarios import CentralizedRoleQueue


def build_server(lease_seconds: int = 120) -> MCPServer:
    orchestrator = CentralizedRoleQueue(lease_seconds=lease_seconds)

    def register_agent(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.register_agent(
            agent_id=require_str(args, "agent_id"),
            role=require_str(args, "role"),
            capabilities=optional_str_list(args, "capabilities"),
            metadata=optional_object(args, "metadata"),
        )

    def heartbeat_agent(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.heartbeat_agent(agent_id=require_str(args, "agent_id"))

    def create_task(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.create_task(
            title=require_str(args, "title"),
            created_by=require_str(args, "created_by"),
            payload=optional_object(args, "payload"),
            required_role=optional_str(args, "required_role"),
            required_capabilities=optional_str_list(args, "required_capabilities"),
            priority=optional_int(args, "priority", 0),
            dependencies=optional_str_list(args, "dependencies"),
            max_attempts=optional_int(args, "max_attempts", 3),
        )

    def claim_task(args: dict[str, Any]) -> dict[str, Any]:
        return {"task": orchestrator.claim_task(agent_id=require_str(args, "agent_id"))}

    def heartbeat_task(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.heartbeat_task(
            task_id=require_str(args, "task_id"),
            agent_id=require_str(args, "agent_id"),
        )

    def complete_task(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.complete_task(
            task_id=require_str(args, "task_id"),
            agent_id=require_str(args, "agent_id"),
            result=optional_object(args, "result"),
        )

    def fail_task(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.fail_task(
            task_id=require_str(args, "task_id"),
            agent_id=require_str(args, "agent_id"),
            error=require_str(args, "error"),
            retryable=optional_bool(args, "retryable", True),
        )

    def list_agents(_: dict[str, Any]) -> dict[str, Any]:
        return {"agents": orchestrator.list_agents()}

    def list_tasks(args: dict[str, Any]) -> dict[str, Any]:
        return {"tasks": orchestrator.list_tasks(state=optional_str(args, "state"))}

    def metrics(_: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.metrics()

    tools = [
        ToolDefinition(
            name="register_agent",
            description="Register or update an agent profile in centralized role queue.",
            input_schema={
                "type": "object",
                "required": ["agent_id", "role"],
                "properties": {
                    "agent_id": {"type": "string"},
                    "role": {"type": "string"},
                    "capabilities": {"type": "array", "items": {"type": "string"}},
                    "metadata": {"type": "object"},
                },
            },
            handler=register_agent,
        ),
        ToolDefinition(
            name="heartbeat_agent",
            description="Update agent heartbeat.",
            input_schema={
                "type": "object",
                "required": ["agent_id"],
                "properties": {"agent_id": {"type": "string"}},
            },
            handler=heartbeat_agent,
        ),
        ToolDefinition(
            name="create_task",
            description="Create a task with optional role/capability constraints.",
            input_schema={
                "type": "object",
                "required": ["title", "created_by"],
                "properties": {
                    "title": {"type": "string"},
                    "created_by": {"type": "string"},
                    "payload": {"type": "object"},
                    "required_role": {"type": "string"},
                    "required_capabilities": {"type": "array", "items": {"type": "string"}},
                    "priority": {"type": "integer"},
                    "dependencies": {"type": "array", "items": {"type": "string"}},
                    "max_attempts": {"type": "integer"},
                },
            },
            handler=create_task,
        ),
        ToolDefinition(
            name="claim_task",
            description="Claim next ready task for an idle agent.",
            input_schema={
                "type": "object",
                "required": ["agent_id"],
                "properties": {"agent_id": {"type": "string"}},
            },
            handler=claim_task,
        ),
        ToolDefinition(
            name="heartbeat_task",
            description="Renew task lease for running task.",
            input_schema={
                "type": "object",
                "required": ["task_id", "agent_id"],
                "properties": {
                    "task_id": {"type": "string"},
                    "agent_id": {"type": "string"},
                },
            },
            handler=heartbeat_task,
        ),
        ToolDefinition(
            name="complete_task",
            description="Mark a claimed task as completed.",
            input_schema={
                "type": "object",
                "required": ["task_id", "agent_id"],
                "properties": {
                    "task_id": {"type": "string"},
                    "agent_id": {"type": "string"},
                    "result": {"type": "object"},
                },
            },
            handler=complete_task,
        ),
        ToolDefinition(
            name="fail_task",
            description="Fail a running task and optionally retry.",
            input_schema={
                "type": "object",
                "required": ["task_id", "agent_id", "error"],
                "properties": {
                    "task_id": {"type": "string"},
                    "agent_id": {"type": "string"},
                    "error": {"type": "string"},
                    "retryable": {"type": "boolean"},
                },
            },
            handler=fail_task,
        ),
        ToolDefinition(
            name="list_agents",
            description="List registered agents.",
            input_schema={"type": "object", "properties": {}},
            handler=list_agents,
        ),
        ToolDefinition(
            name="list_tasks",
            description="List tasks by state.",
            input_schema={
                "type": "object",
                "properties": {
                    "state": {"type": "string"},
                },
            },
            handler=list_tasks,
        ),
        ToolDefinition(
            name="metrics",
            description="Get centralized orchestrator metrics.",
            input_schema={"type": "object", "properties": {}},
            handler=metrics,
        ),
    ]

    return MCPServer(name="centralized-role-queue", version="1.0.0", tools=tools)


def main() -> None:
    build_server().run_stdio()


if __name__ == "__main__":
    main()
