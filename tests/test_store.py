from __future__ import annotations

from datetime import datetime, timedelta, timezone
import unittest

from agent_orchestrator.models import TaskState
from agent_orchestrator.store import OrchestratorStore


class OrchestratorStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.store = OrchestratorStore(lease_seconds=5)
        self.base = datetime(2026, 2, 5, 12, 0, tzinfo=timezone.utc)

    def test_role_and_capability_matching(self) -> None:
        self.store.register_agent(
            agent_id="parser-1",
            role="parser",
            capabilities=["grammar"],
            now=self.base,
        )
        self.store.register_agent(
            agent_id="codegen-1",
            role="codegen",
            capabilities=["x86", "arm"],
            now=self.base,
        )

        parser_task = self.store.create_task(
            title="parse if statement",
            created_by="parser-1",
            required_role="parser",
            priority=1,
            now=self.base,
        )
        expected_task = self.store.create_task(
            title="emit x86 function prologue",
            created_by="parser-1",
            required_role="codegen",
            required_capabilities=["x86"],
            priority=10,
            now=self.base,
        )
        self.store.create_task(
            title="emit riscv function prologue",
            created_by="parser-1",
            required_role="codegen",
            required_capabilities=["riscv"],
            priority=100,
            now=self.base,
        )

        claimed_by_parser = self.store.claim_task(agent_id="parser-1", now=self.base)
        self.assertIsNotNone(claimed_by_parser)
        self.assertEqual(parser_task.task_id, claimed_by_parser.task_id)

        self.store.complete_task(
            task_id=claimed_by_parser.task_id,
            agent_id="parser-1",
            now=self.base + timedelta(seconds=1),
        )

        claimed_by_codegen = self.store.claim_task(
            agent_id="codegen-1", now=self.base + timedelta(seconds=2)
        )
        self.assertIsNotNone(claimed_by_codegen)
        self.assertEqual(expected_task.task_id, claimed_by_codegen.task_id)

    def test_dependency_gating(self) -> None:
        self.store.register_agent(
            agent_id="worker-1",
            role="compiler",
            capabilities=["compiler"],
            now=self.base,
        )

        first = self.store.create_task(
            title="lower AST",
            created_by="worker-1",
            required_role="compiler",
            priority=1,
            now=self.base,
        )
        second = self.store.create_task(
            title="optimize CFG",
            created_by="worker-1",
            required_role="compiler",
            priority=99,
            dependencies=[first.task_id],
            now=self.base,
        )

        claim1 = self.store.claim_task(agent_id="worker-1", now=self.base)
        self.assertIsNotNone(claim1)
        self.assertEqual(first.task_id, claim1.task_id)

        self.store.complete_task(
            task_id=claim1.task_id,
            agent_id="worker-1",
            now=self.base + timedelta(seconds=1),
        )
        claim2 = self.store.claim_task(
            agent_id="worker-1", now=self.base + timedelta(seconds=2)
        )
        self.assertIsNotNone(claim2)
        self.assertEqual(second.task_id, claim2.task_id)

    def test_lease_expiration_requeues_task(self) -> None:
        self.store.register_agent(agent_id="agent-a", role="compiler", now=self.base)
        self.store.register_agent(agent_id="agent-b", role="compiler", now=self.base)

        task = self.store.create_task(
            title="compile file.c",
            created_by="agent-a",
            required_role="compiler",
            now=self.base,
        )

        claim_a = self.store.claim_task(agent_id="agent-a", now=self.base)
        self.assertIsNotNone(claim_a)
        self.assertEqual(task.task_id, claim_a.task_id)
        self.assertEqual(1, claim_a.attempt)

        claim_b_too_soon = self.store.claim_task(
            agent_id="agent-b", now=self.base + timedelta(seconds=2)
        )
        self.assertIsNone(claim_b_too_soon)

        claim_b_after_expiry = self.store.claim_task(
            agent_id="agent-b", now=self.base + timedelta(seconds=6)
        )
        self.assertIsNotNone(claim_b_after_expiry)
        self.assertEqual(task.task_id, claim_b_after_expiry.task_id)
        self.assertEqual(2, claim_b_after_expiry.attempt)

    def test_retry_then_terminal_failure(self) -> None:
        self.store.register_agent(agent_id="agent-a", role="compiler", now=self.base)

        task = self.store.create_task(
            title="compile broken.c",
            created_by="agent-a",
            required_role="compiler",
            max_attempts=2,
            now=self.base,
        )

        first_claim = self.store.claim_task(agent_id="agent-a", now=self.base)
        self.assertIsNotNone(first_claim)
        self.assertEqual(task.task_id, first_claim.task_id)

        first_fail = self.store.fail_task(
            task_id=task.task_id,
            agent_id="agent-a",
            error="first failure",
            retryable=True,
            now=self.base + timedelta(seconds=1),
        )
        self.assertEqual(TaskState.PENDING, first_fail.state)

        second_claim = self.store.claim_task(
            agent_id="agent-a", now=self.base + timedelta(seconds=2)
        )
        self.assertIsNotNone(second_claim)
        self.assertEqual(2, second_claim.attempt)

        terminal_fail = self.store.fail_task(
            task_id=task.task_id,
            agent_id="agent-a",
            error="second failure",
            retryable=True,
            now=self.base + timedelta(seconds=3),
        )
        self.assertEqual(TaskState.FAILED, terminal_fail.state)

    def test_dependency_failure_propagates(self) -> None:
        self.store.register_agent(agent_id="agent-a", role="compiler", now=self.base)

        dep = self.store.create_task(
            title="dependency",
            created_by="agent-a",
            required_role="compiler",
            max_attempts=1,
            now=self.base,
        )
        child = self.store.create_task(
            title="child",
            created_by="agent-a",
            required_role="compiler",
            dependencies=[dep.task_id],
            now=self.base,
        )

        claim = self.store.claim_task(agent_id="agent-a", now=self.base)
        self.assertIsNotNone(claim)
        self.assertEqual(dep.task_id, claim.task_id)

        self.store.fail_task(
            task_id=dep.task_id,
            agent_id="agent-a",
            error="terminal",
            retryable=False,
            now=self.base + timedelta(seconds=1),
        )

        tasks = self.store.list_tasks()
        child_state = next(item["state"] for item in tasks if item["task_id"] == child.task_id)
        self.assertEqual(TaskState.FAILED.value, child_state)


if __name__ == "__main__":
    unittest.main()
