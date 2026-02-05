from __future__ import annotations

import unittest

from agent_orchestrator.errors import ConflictError
from agent_orchestrator.scenarios import MarketOrchestrator


class MarketOrchestratorTest(unittest.TestCase):
    def test_award_and_complete_flow(self) -> None:
        orch = MarketOrchestrator()
        orch.register_agent(agent_id="a1", capabilities=["x86"], reliability=0.7)
        orch.register_agent(agent_id="a2", capabilities=["x86"], reliability=0.95)
        orch.register_agent(agent_id="manager", capabilities=["planning"])

        task = orch.post_task(
            title="compile unit",
            created_by="manager",
            required_capabilities=["x86"],
            budget=100.0,
            priority=5,
        )

        orch.submit_bid(
            task_id=task["task_id"],
            agent_id="a1",
            cost=70.0,
            confidence=0.8,
            eta_seconds=120,
        )
        orch.submit_bid(
            task_id=task["task_id"],
            agent_id="a2",
            cost=60.0,
            confidence=0.95,
            eta_seconds=90,
        )

        award = orch.award_task(task_id=task["task_id"])
        self.assertEqual("a2", award["winner"]["agent_id"])

        claimed = orch.claim_awarded_task(agent_id="a2")
        self.assertIsNotNone(claimed)
        assert claimed is not None
        self.assertEqual(task["task_id"], claimed["task_id"])

        completed = orch.complete_task(task_id=task["task_id"], agent_id="a2", result={"ok": True})
        self.assertEqual("completed", completed["state"])

    def test_failure_can_reopen(self) -> None:
        orch = MarketOrchestrator()
        orch.register_agent(agent_id="a1", capabilities=["x86"], reliability=0.9)
        orch.register_agent(agent_id="manager", capabilities=["planning"])

        task = orch.post_task(
            title="compile with retries",
            created_by="manager",
            required_capabilities=["x86"],
            budget=100.0,
            priority=3,
        )
        orch.submit_bid(
            task_id=task["task_id"],
            agent_id="a1",
            cost=40.0,
            confidence=0.9,
            eta_seconds=100,
        )
        orch.award_task(task_id=task["task_id"])
        orch.claim_awarded_task(agent_id="a1")

        failed = orch.fail_task(
            task_id=task["task_id"],
            agent_id="a1",
            error="segfault",
            reopen=True,
        )
        self.assertEqual("open", failed["state"])

    def test_award_requires_in_budget_bid(self) -> None:
        orch = MarketOrchestrator()
        orch.register_agent(agent_id="a1", capabilities=["x86"], reliability=0.9)
        orch.register_agent(agent_id="manager", capabilities=["planning"])

        task = orch.post_task(
            title="tiny budget",
            created_by="manager",
            required_capabilities=["x86"],
            budget=10.0,
            priority=1,
        )
        orch.submit_bid(
            task_id=task["task_id"],
            agent_id="a1",
            cost=50.0,
            confidence=0.9,
            eta_seconds=60,
        )

        with self.assertRaises(ConflictError):
            orch.award_task(task_id=task["task_id"])


if __name__ == "__main__":
    unittest.main()
