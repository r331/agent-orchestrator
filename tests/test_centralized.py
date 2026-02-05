from __future__ import annotations

import unittest

from agent_orchestrator.scenarios import CentralizedRoleQueue


class CentralizedRoleQueueTest(unittest.TestCase):
    def test_role_and_dependency_flow(self) -> None:
        orch = CentralizedRoleQueue(lease_seconds=30)
        orch.register_agent(agent_id="planner", role="planner", capabilities=["planning"])
        orch.register_agent(agent_id="parser1", role="parser", capabilities=["grammar"])
        orch.register_agent(agent_id="codegen1", role="codegen", capabilities=["x86"])

        parse_task = orch.create_task(
            title="parse translation unit",
            created_by="planner",
            required_role="parser",
            priority=10,
        )
        lower_task = orch.create_task(
            title="emit x86",
            created_by="planner",
            required_role="codegen",
            required_capabilities=["x86"],
            dependencies=[parse_task["task_id"]],
            priority=9,
        )

        claim_parser = orch.claim_task(agent_id="parser1")
        self.assertIsNotNone(claim_parser)
        assert claim_parser is not None
        self.assertEqual(parse_task["task_id"], claim_parser["task_id"])

        claim_codegen_early = orch.claim_task(agent_id="codegen1")
        self.assertIsNone(claim_codegen_early)

        orch.complete_task(task_id=parse_task["task_id"], agent_id="parser1")

        claim_codegen = orch.claim_task(agent_id="codegen1")
        self.assertIsNotNone(claim_codegen)
        assert claim_codegen is not None
        self.assertEqual(lower_task["task_id"], claim_codegen["task_id"])

        metrics = orch.metrics()
        self.assertEqual(3, metrics["agents_total"])
        self.assertEqual(2, metrics["tasks_total"])


if __name__ == "__main__":
    unittest.main()
