from __future__ import annotations

from typing import Any

from .mcp import MCPServer, ToolDefinition
from .mcp.argparse import (
    optional_bool,
    optional_float,
    optional_int,
    optional_object,
    optional_str,
    optional_str_list,
    require_str,
)
from .scenarios import MarketOrchestrator


def build_server() -> MCPServer:
    orchestrator = MarketOrchestrator()

    def register_agent(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.register_agent(
            agent_id=require_str(args, "agent_id"),
            capabilities=optional_str_list(args, "capabilities"),
            reliability=optional_float(args, "reliability", 0.8),
            metadata=optional_object(args, "metadata"),
        )

    def post_task(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.post_task(
            title=require_str(args, "title"),
            created_by=require_str(args, "created_by"),
            required_capabilities=optional_str_list(args, "required_capabilities"),
            budget=optional_float(args, "budget", 0.0),
            priority=optional_int(args, "priority", 1),
            payload=optional_object(args, "payload"),
            task_id=optional_str(args, "task_id"),
        )

    def submit_bid(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.submit_bid(
            task_id=require_str(args, "task_id"),
            agent_id=require_str(args, "agent_id"),
            cost=optional_float(args, "cost", -1.0),
            confidence=optional_float(args, "confidence", -1.0),
            eta_seconds=optional_int(args, "eta_seconds", -1),
            notes=optional_str(args, "notes"),
        )

    def award_task(args: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.award_task(task_id=require_str(args, "task_id"))

    def claim_awarded_task(args: dict[str, Any]) -> dict[str, Any]:
        return {
            "task": orchestrator.claim_awarded_task(agent_id=require_str(args, "agent_id"))
        }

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
            reopen=optional_bool(args, "reopen", True),
        )

    def list_tasks(args: dict[str, Any]) -> dict[str, Any]:
        return {"tasks": orchestrator.list_tasks(state=optional_str(args, "state"))}

    def list_bids(args: dict[str, Any]) -> dict[str, Any]:
        return {"bids": orchestrator.list_bids(task_id=require_str(args, "task_id"))}

    def metrics(_: dict[str, Any]) -> dict[str, Any]:
        return orchestrator.metrics()

    tools = [
        ToolDefinition(
            name="register_agent",
            description="Register bidder with capabilities and reliability.",
            input_schema={
                "type": "object",
                "required": ["agent_id"],
                "properties": {
                    "agent_id": {"type": "string"},
                    "capabilities": {"type": "array", "items": {"type": "string"}},
                    "reliability": {"type": "number"},
                    "metadata": {"type": "object"},
                },
            },
            handler=register_agent,
        ),
        ToolDefinition(
            name="post_task",
            description="Post auction task with budget and priority.",
            input_schema={
                "type": "object",
                "required": ["title", "created_by", "budget"],
                "properties": {
                    "title": {"type": "string"},
                    "created_by": {"type": "string"},
                    "required_capabilities": {"type": "array", "items": {"type": "string"}},
                    "budget": {"type": "number"},
                    "priority": {"type": "integer"},
                    "payload": {"type": "object"},
                    "task_id": {"type": "string"},
                },
            },
            handler=post_task,
        ),
        ToolDefinition(
            name="submit_bid",
            description="Submit competitive bid for open task.",
            input_schema={
                "type": "object",
                "required": ["task_id", "agent_id", "cost", "confidence", "eta_seconds"],
                "properties": {
                    "task_id": {"type": "string"},
                    "agent_id": {"type": "string"},
                    "cost": {"type": "number"},
                    "confidence": {"type": "number"},
                    "eta_seconds": {"type": "integer"},
                    "notes": {"type": "string"},
                },
            },
            handler=submit_bid,
        ),
        ToolDefinition(
            name="award_task",
            description="Pick highest-scoring in-budget bid and award task.",
            input_schema={
                "type": "object",
                "required": ["task_id"],
                "properties": {"task_id": {"type": "string"}},
            },
            handler=award_task,
        ),
        ToolDefinition(
            name="claim_awarded_task",
            description="Claim awarded task for assigned agent.",
            input_schema={
                "type": "object",
                "required": ["agent_id"],
                "properties": {"agent_id": {"type": "string"}},
            },
            handler=claim_awarded_task,
        ),
        ToolDefinition(
            name="complete_task",
            description="Complete running awarded task.",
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
            description="Fail running awarded task and optionally reopen bidding.",
            input_schema={
                "type": "object",
                "required": ["task_id", "agent_id", "error"],
                "properties": {
                    "task_id": {"type": "string"},
                    "agent_id": {"type": "string"},
                    "error": {"type": "string"},
                    "reopen": {"type": "boolean"},
                },
            },
            handler=fail_task,
        ),
        ToolDefinition(
            name="list_tasks",
            description="List market tasks by state.",
            input_schema={
                "type": "object",
                "properties": {"state": {"type": "string"}},
            },
            handler=list_tasks,
        ),
        ToolDefinition(
            name="list_bids",
            description="List all bids for a market task.",
            input_schema={
                "type": "object",
                "required": ["task_id"],
                "properties": {"task_id": {"type": "string"}},
            },
            handler=list_bids,
        ),
        ToolDefinition(
            name="metrics",
            description="Get market orchestrator metrics.",
            input_schema={"type": "object", "properties": {}},
            handler=metrics,
        ),
    ]

    return MCPServer(name="market-bidding-orchestrator", version="1.0.0", tools=tools)


def main() -> None:
    build_server().run_stdio()


if __name__ == "__main__":
    main()
