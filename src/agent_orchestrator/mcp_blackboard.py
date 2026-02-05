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
from .scenarios import BlackboardOrchestrator


def build_server(lease_seconds: int = 120) -> MCPServer:
    orchestrator = BlackboardOrchestrator(lease_seconds=lease_seconds)

    def register_agent(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.register_agent(
            agent_id=require_str(args, "agent_id"),
            role=require_str(args, "role"),
            capabilities=optional_str_list(args, "capabilities"),
            metadata=optional_object(args, "metadata"),
        )

    def heartbeat_agent(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.heartbeat_agent(agent_id=require_str(args, "agent_id"))

    def post_message(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.post_message(
            actor=require_str(args, "actor"),
            channel=optional_str(args, "channel") or "general",
            message=require_str(args, "message"),
        )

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

    def list_tasks(args: dict[str, Any]) -> dict[str, Any]:
        return {"tasks": orchestrator.list_tasks(state=optional_str(args, "state"))}

    def list_events(args: dict[str, Any]) -> dict[str, Any]:
        return {
            "events": orchestrator.list_events(
                since_seq=optional_int(args, "since_seq", 0),
                kinds=optional_str_list(args, "kinds"),
                limit=optional_int(args, "limit", 200),
            )
        }

    def snapshot(_: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.snapshot()

    def metrics(_: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.metrics()

    tools = [
        ToolDefinition(
            name="register_agent",
            description="Register or update an agent in blackboard orchestrator.",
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
            name="post_message",
            description="Post a collaboration note into the blackboard event stream.",
            input_schema={
                "type": "object",
                "required": ["actor", "message"],
                "properties": {
                    "actor": {"type": "string"},
                    "channel": {"type": "string"},
                    "message": {"type": "string"},
                },
            },
            handler=post_message,
        ),
        ToolDefinition(
            name="create_task",
            description="Create a blackboard task with dependencies and role hints.",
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
            description="Claim next eligible task for an agent.",
            input_schema={
                "type": "object",
                "required": ["agent_id"],
                "properties": {"agent_id": {"type": "string"}},
            },
            handler=claim_task,
        ),
        ToolDefinition(
            name="heartbeat_task",
            description="Renew task lease for an in-flight blackboard task.",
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
            description="Mark a claimed blackboard task completed.",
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
            description="Fail a blackboard task and optionally requeue it.",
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
            name="list_tasks",
            description="List blackboard tasks by state.",
            input_schema={"type": "object", "properties": {"state": {"type": "string"}}},
            handler=list_tasks,
        ),
        ToolDefinition(
            name="list_events",
            description="Read append-only event stream for replay and debugging.",
            input_schema={
                "type": "object",
                "properties": {
                    "since_seq": {"type": "integer"},
                    "kinds": {"type": "array", "items": {"type": "string"}},
                    "limit": {"type": "integer"},
                },
            },
            handler=list_events,
        ),
        ToolDefinition(
            name="snapshot",
            description="Get current blackboard state snapshot.",
            input_schema={"type": "object", "properties": {}},
            handler=snapshot,
        ),
        ToolDefinition(
            name="metrics",
            description="Get blackboard orchestrator metrics.",
            input_schema={"type": "object", "properties": {}},
            handler=metrics,
        ),
    ]

    return MCPServer(name="event-sourced-blackboard", version="1.0.0", tools=tools)


def main() -> None:
    build_server().run_stdio()


if __name__ == "__main__":
    main()
