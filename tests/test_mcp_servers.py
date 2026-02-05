from __future__ import annotations

import json
import unittest

from agent_orchestrator.mcp_blackboard import build_server as build_blackboard_server
from agent_orchestrator.mcp_centralized import build_server as build_centralized_server
from agent_orchestrator.mcp_hierarchical import build_server as build_hierarchical_server
from agent_orchestrator.mcp_market import build_server as build_market_server


def extract_payload(response: dict) -> dict:
    if response.get("isError"):
        raise AssertionError(f"tool call failed: {response}")
    content = response.get("content")
    if not isinstance(content, list) or not content:
        raise AssertionError(f"missing content in tool response: {response}")
    text = content[0].get("text")
    if not isinstance(text, str):
        raise AssertionError(f"invalid content payload: {response}")
    payload = json.loads(text)
    if not isinstance(payload, dict):
        raise AssertionError(f"expected dict payload, got {payload}")
    return payload


class MCPServersTest(unittest.TestCase):
    def test_centralized_server_tools(self) -> None:
        server = build_centralized_server(lease_seconds=30)

        extract_payload(
            server.call_tool(
                name="register_agent",
                arguments={"agent_id": "a1", "role": "worker", "capabilities": ["x86"]},
            )
        )
        extract_payload(
            server.call_tool(
                name="register_agent",
                arguments={"agent_id": "mgr", "role": "manager"},
            )
        )
        created = extract_payload(
            server.call_tool(
                name="create_task",
                arguments={
                    "title": "build",
                    "created_by": "mgr",
                    "required_role": "worker",
                    "required_capabilities": ["x86"],
                },
            )
        )
        claimed = extract_payload(
            server.call_tool(name="claim_task", arguments={"agent_id": "a1"})
        )
        self.assertEqual(created["task_id"], claimed["task"]["task_id"])

    def test_blackboard_server_tools(self) -> None:
        server = build_blackboard_server(lease_seconds=30)

        extract_payload(
            server.call_tool(
                name="register_agent",
                arguments={"agent_id": "coord", "role": "coordinator"},
            )
        )
        extract_payload(
            server.call_tool(
                name="post_message",
                arguments={
                    "actor": "coord",
                    "channel": "ops",
                    "message": "sync backlog",
                },
            )
        )
        events = extract_payload(
            server.call_tool(name="list_events", arguments={"since_seq": 0})
        )
        self.assertGreaterEqual(len(events["events"]), 2)

    def test_hierarchical_server_tools(self) -> None:
        server = build_hierarchical_server(lease_seconds=30)

        extract_payload(
            server.call_tool(
                name="register_agent",
                arguments={"agent_id": "p1", "role": "planner"},
            )
        )
        extract_payload(
            server.call_tool(
                name="register_agent",
                arguments={"agent_id": "e1", "role": "executor", "capabilities": ["parse"]},
            )
        )
        plan = extract_payload(
            server.call_tool(
                name="create_plan",
                arguments={
                    "planner_id": "p1",
                    "goal": "compile",
                    "steps": [
                        {
                            "step_id": "parse",
                            "title": "Parse",
                            "required_capabilities": ["parse"],
                        }
                    ],
                },
            )
        )
        assignment = extract_payload(
            server.call_tool(name="claim_step", arguments={"agent_id": "e1"})
        )
        self.assertEqual(plan["plan_id"], assignment["assignment"]["plan_id"])

    def test_market_server_tools(self) -> None:
        server = build_market_server()

        extract_payload(
            server.call_tool(
                name="register_agent",
                arguments={"agent_id": "manager", "capabilities": ["planning"]},
            )
        )
        extract_payload(
            server.call_tool(
                name="register_agent",
                arguments={"agent_id": "bidder", "capabilities": ["x86"], "reliability": 0.9},
            )
        )
        task = extract_payload(
            server.call_tool(
                name="post_task",
                arguments={
                    "title": "compile",
                    "created_by": "manager",
                    "required_capabilities": ["x86"],
                    "budget": 50,
                },
            )
        )
        extract_payload(
            server.call_tool(
                name="submit_bid",
                arguments={
                    "task_id": task["task_id"],
                    "agent_id": "bidder",
                    "cost": 40,
                    "confidence": 0.9,
                    "eta_seconds": 120,
                },
            )
        )
        award = extract_payload(
            server.call_tool(name="award_task", arguments={"task_id": task["task_id"]})
        )
        self.assertEqual("bidder", award["winner"]["agent_id"])


if __name__ == "__main__":
    unittest.main()
