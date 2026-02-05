from __future__ import annotations

import unittest

from agent_orchestrator.errors import AuthorizationError, ValidationError
from agent_orchestrator.scenarios import HierarchicalPlannerOrchestrator


class HierarchicalPlannerOrchestratorTest(unittest.TestCase):
    def test_executor_claims_ready_leafs(self) -> None:
        orch = HierarchicalPlannerOrchestrator(lease_seconds=30)
        orch.register_agent(agent_id="planner1", role="planner")
        orch.register_agent(agent_id="exec1", role="executor", capabilities=["parse", "type"])

        plan = orch.create_plan(
            planner_id="planner1",
            goal="compile module",
            steps=[
                {"step_id": "parse", "title": "Parse", "required_capabilities": ["parse"]},
                {
                    "step_id": "type",
                    "title": "Type check",
                    "required_capabilities": ["type"],
                    "dependencies": ["parse"],
                },
            ],
        )

        assignment1 = orch.claim_step(agent_id="exec1")
        self.assertIsNotNone(assignment1)
        assert assignment1 is not None
        self.assertEqual("parse", assignment1["step"]["step_id"])

        orch.complete_step(
            plan_id=plan["plan_id"],
            step_id="parse",
            agent_id="exec1",
            result={"ok": True},
        )

        assignment2 = orch.claim_step(agent_id="exec1")
        self.assertIsNotNone(assignment2)
        assert assignment2 is not None
        self.assertEqual("type", assignment2["step"]["step_id"])

    def test_only_planner_can_create_plan(self) -> None:
        orch = HierarchicalPlannerOrchestrator()
        orch.register_agent(agent_id="exec1", role="executor", capabilities=["a"])

        with self.assertRaises(AuthorizationError):
            orch.create_plan(
                planner_id="exec1",
                goal="bad",
                steps=[{"step_id": "x", "title": "X"}],
            )

    def test_cycle_detection(self) -> None:
        orch = HierarchicalPlannerOrchestrator()
        orch.register_agent(agent_id="planner1", role="planner")

        with self.assertRaises(ValidationError):
            orch.create_plan(
                planner_id="planner1",
                goal="cycle",
                steps=[
                    {"step_id": "a", "title": "A", "dependencies": ["b"]},
                    {"step_id": "b", "title": "B", "dependencies": ["a"]},
                ],
            )

    def test_failure_blocks_dependents(self) -> None:
        orch = HierarchicalPlannerOrchestrator(lease_seconds=30)
        orch.register_agent(agent_id="planner1", role="planner")
        orch.register_agent(agent_id="exec1", role="executor", capabilities=["build"])

        plan = orch.create_plan(
            planner_id="planner1",
            goal="two-stage",
            steps=[
                {
                    "step_id": "build",
                    "title": "Build",
                    "required_capabilities": ["build"],
                    "max_attempts": 1,
                },
                {
                    "step_id": "verify",
                    "title": "Verify",
                    "required_capabilities": ["build"],
                    "dependencies": ["build"],
                },
            ],
        )

        assignment = orch.claim_step(agent_id="exec1")
        self.assertEqual("build", assignment["step"]["step_id"])

        updated = orch.fail_step(
            plan_id=plan["plan_id"],
            step_id="build",
            agent_id="exec1",
            error="compile error",
            retryable=False,
        )

        verify = next(step for step in updated["steps"] if step["step_id"] == "verify")
        self.assertEqual("blocked", verify["state"])
        self.assertEqual("failed", updated["state"])


if __name__ == "__main__":
    unittest.main()
