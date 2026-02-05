from __future__ import annotations

import argparse
import json
import random
import time
from dataclasses import dataclass
from typing import Any
from urllib import error, request


@dataclass(slots=True)
class Worker:
    agent_id: str
    role: str
    busy_until_tick: int = -1
    active_task_id: str | None = None
    active_task_title: str | None = None


class OrchestratorClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        req = request.Request(
            f"{self.base_url}{path}",
            data=body,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with request.urlopen(req, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except error.HTTPError as exc:
            msg = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code} {path}: {msg}") from exc

    def get(self, path: str) -> dict[str, Any]:
        req = request.Request(f"{self.base_url}{path}", method="GET")
        try:
            with request.urlopen(req, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except error.HTTPError as exc:
            msg = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code} {path}: {msg}") from exc


def seed_tasks(client: OrchestratorClient, coordinator_id: str, roles: list[str], count: int) -> None:
    for index in range(count):
        role = random.choice(roles)
        client.post(
            "/tasks",
            {
                "title": f"build:{role}:task-{index}",
                "created_by": coordinator_id,
                "required_role": role,
                "priority": random.randint(1, 10),
                "payload": {"kind": "build", "idx": index},
            },
        )


def run_simulation(
    *,
    server: str,
    workers: int,
    ticks: int,
    sleep_seconds: float,
    failure_rate: float,
) -> None:
    random.seed(7)
    client = OrchestratorClient(server)

    role_pool = ["parser", "codegen", "optimizer", "tester", "docs"]
    coordinator_id = "coordinator-1"

    client.post(
        "/agents/register",
        {
            "agent_id": coordinator_id,
            "role": "coordinator",
            "capabilities": ["planning", "triage"],
        },
    )

    team: list[Worker] = []
    for index in range(workers):
        role = role_pool[index % len(role_pool)]
        worker = Worker(agent_id=f"agent-{index+1}", role=role)
        client.post(
            "/agents/register",
            {
                "agent_id": worker.agent_id,
                "role": worker.role,
                "capabilities": [worker.role],
            },
        )
        team.append(worker)

    seed_tasks(client, coordinator_id, role_pool, count=max(15, workers * 3))
    created_followups = 0

    for tick in range(ticks):
        # Coordinator keeps backlog populated.
        if tick > 0 and tick % 10 == 0:
            seed_tasks(client, coordinator_id, role_pool, count=5)

        for worker in team:
            if worker.active_task_id and tick >= worker.busy_until_tick:
                if random.random() < failure_rate:
                    client.post(
                        f"/tasks/{worker.active_task_id}/fail",
                        {
                            "agent_id": worker.agent_id,
                            "error": "simulated compile failure",
                            "retryable": True,
                        },
                    )
                    print(
                        f"tick={tick:03d} {worker.agent_id} failed {worker.active_task_title}"
                    )
                else:
                    client.post(
                        f"/tasks/{worker.active_task_id}/complete",
                        {
                            "agent_id": worker.agent_id,
                            "result": {"duration_ticks": worker.busy_until_tick - tick + 1},
                        },
                    )
                    print(
                        f"tick={tick:03d} {worker.agent_id} completed {worker.active_task_title}"
                    )

                    # Specialists can generate tasks for other roles.
                    if worker.role in {"parser", "codegen", "optimizer"} and random.random() < 0.35:
                        created_followups += 1
                        followup_title = f"verify:{worker.active_task_title}:#{created_followups}"
                        client.post(
                            "/tasks",
                            {
                                "title": followup_title,
                                "created_by": worker.agent_id,
                                "required_role": "tester",
                                "priority": 9,
                                "payload": {
                                    "kind": "verification",
                                    "source_worker": worker.agent_id,
                                },
                            },
                        )
                        print(
                            f"tick={tick:03d} {worker.agent_id} created tester follow-up {followup_title}"
                        )

                worker.active_task_id = None
                worker.active_task_title = None

            if not worker.active_task_id:
                response = client.post("/tasks/claim", {"agent_id": worker.agent_id})
                task = response.get("task")
                if task:
                    worker.active_task_id = task["task_id"]
                    worker.active_task_title = task["title"]
                    worker.busy_until_tick = tick + random.randint(1, 4)
                    print(
                        f"tick={tick:03d} {worker.agent_id} claimed {worker.active_task_title}"
                    )

            if worker.active_task_id and tick % 3 == 0:
                client.post(
                    f"/tasks/{worker.active_task_id}/heartbeat",
                    {"agent_id": worker.agent_id},
                )

        if sleep_seconds > 0:
            time.sleep(sleep_seconds)

    metrics = client.get("/metrics")
    print("\nSimulation finished")
    print(json.dumps(metrics, indent=2, sort_keys=True))


def main() -> None:
    parser = argparse.ArgumentParser(description="Simulate a multi-role autonomous agent team")
    parser.add_argument("--server", default="http://127.0.0.1:8787", help="orchestrator base URL")
    parser.add_argument("--agents", type=int, default=10, help="number of worker agents")
    parser.add_argument("--ticks", type=int, default=60, help="simulation iterations")
    parser.add_argument("--sleep", type=float, default=0.05, help="sleep per tick")
    parser.add_argument(
        "--failure-rate",
        type=float,
        default=0.12,
        help="probability of simulated task failure",
    )
    args = parser.parse_args()

    run_simulation(
        server=args.server,
        workers=args.agents,
        ticks=args.ticks,
        sleep_seconds=args.sleep,
        failure_rate=args.failure_rate,
    )


if __name__ == "__main__":
    main()
