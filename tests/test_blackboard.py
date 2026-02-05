from __future__ import annotations

import unittest

from agent_orchestrator.scenarios import BlackboardOrchestrator


class BlackboardOrchestratorTest(unittest.TestCase):
    def test_event_log_and_dependency_execution(self) -> None:
        orch = BlackboardOrchestrator(lease_seconds=30)
        orch.register_agent(agent_id="coord", role="coordinator", capabilities=["planning"])
        orch.register_agent(agent_id="parser1", role="parser", capabilities=["grammar"])

        parse_task = orch.create_task(
            title="parse function",
            created_by="coord",
            required_role="parser",
            priority=10,
        )
        type_task = orch.create_task(
            title="type-check function",
            created_by="coord",
            required_role="parser",
            dependencies=[parse_task["task_id"]],
        )

        claim = orch.claim_task(agent_id="parser1")
        self.assertIsNotNone(claim)
        assert claim is not None
        self.assertEqual(parse_task["task_id"], claim["task_id"])
        orch.complete_task(task_id=parse_task["task_id"], agent_id="parser1")

        follow = orch.claim_task(agent_id="parser1")
        self.assertIsNotNone(follow)
        assert follow is not None
        self.assertEqual(type_task["task_id"], follow["task_id"])

        orch.post_message(actor="coord", channel="planning", message="continue to semantic checks")
        events = orch.list_events(since_seq=0)
        self.assertGreaterEqual(len(events), 7)
        self.assertEqual(list(range(1, len(events) + 1)), [event["seq"] for event in events])

    def test_dependency_failure_propagates(self) -> None:
        orch = BlackboardOrchestrator(lease_seconds=30)
        orch.register_agent(agent_id="coord", role="coordinator")
        orch.register_agent(agent_id="worker", role="compiler")

        root = orch.create_task(
            title="root",
            created_by="coord",
            required_role="compiler",
            max_attempts=1,
        )
        child = orch.create_task(
            title="child",
            created_by="coord",
            required_role="compiler",
            dependencies=[root["task_id"]],
        )

        claimed = orch.claim_task(agent_id="worker")
        self.assertEqual(root["task_id"], claimed["task_id"])
        orch.fail_task(task_id=root["task_id"], agent_id="worker", error="boom", retryable=False)

        tasks = orch.list_tasks()
        child_state = next(item["state"] for item in tasks if item["task_id"] == child["task_id"])
        self.assertEqual("failed", child_state)


if __name__ == "__main__":
    unittest.main()
