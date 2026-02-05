# Production Implementation Playbook

This playbook provides production-grade implementation steps for four orchestration models:

1. Centralized Role Queue
2. Event-Sourced Blackboard
3. Hierarchical Planner + Executors
4. Market/Bidding Scheduler

Each model is implemented and exposed through a dedicated MCP server.

## 1) Centralized Role Queue

### Fit
Use when you want predictable operations, clear ownership, and straightforward debugging.

### Step-by-step implementation
1. Define `Agent` contract: `agent_id`, `role`, `capabilities`, heartbeat metadata.
2. Define `Task` contract: role/capability requirements, priority, dependency list, attempts, lease.
3. Implement atomic claim protocol with lease assignment to prevent double work.
4. Implement heartbeat for both agent and task lease renewal.
5. Add dependency gating and auto-fail downstream tasks when dependency is terminally failed.
6. Implement retry policy (`max_attempts`) with terminal transitions.
7. Add metrics (`ready`, `blocked`, `running`, reclaim count, dependency-fail count).
8. Expose operations as MCP tools (`register_agent`, `create_task`, `claim_task`, `complete_task`, etc.).
9. Add scenario tests for role matching, dependencies, retries, and lease expiration.
10. Run canary with bounded task backlog before full rollout.

### Production controls
- AuthN/AuthZ per agent identity.
- Persistent backing store (e.g., Postgres with optimistic locking).
- Dead-letter queue for terminal failures.
- Alerting on queue age and retry storms.

### MCP server
- Module: `agent_orchestrator.mcp_centralized`
- Command: `PYTHONPATH=src python3 -m agent_orchestrator.mcp_centralized`

## 2) Event-Sourced Blackboard

### Fit
Use when replayability, auditability, and forensic reconstruction are primary requirements.

### Step-by-step implementation
1. Define append-only event schema: `seq`, `kind`, `actor`, `at`, `data`.
2. Emit events for every state transition (`task.created`, `task.claimed`, etc.).
3. Build projection state for tasks/agents/messages from events.
4. Enforce monotonic sequence and immutable event retention.
5. Add snapshot endpoint and incremental event feed (`since_seq`, `kinds`, `limit`).
6. Support lease-based claim semantics and failure propagation in projections.
7. Add communication notes channel for cross-agent coordination.
8. Expose event and snapshot operations as MCP tools.
9. Add scenario tests for deterministic event sequence and projection correctness.
10. Add snapshot+replay disaster recovery process.

### Production controls
- Durable write-ahead event persistence.
- Snapshot compaction policy and replay SLAs.
- Event schema versioning and backward compatibility tests.
- Retention + archive strategy.

### MCP server
- Module: `agent_orchestrator.mcp_blackboard`
- Command: `PYTHONPATH=src python3 -m agent_orchestrator.mcp_blackboard`

## 3) Hierarchical Planner + Executors

### Fit
Use when goals need strategic decomposition and dependency-aware multi-stage execution.

### Step-by-step implementation
1. Define planner and executor roles with strict authorization boundaries.
2. Model plans as DAGs of steps (`step_id`, deps, capabilities, retries, priority).
3. Validate DAG integrity (missing deps, self-deps, cycle detection).
4. Schedule only ready leaf steps whose dependencies are complete.
5. Add lease/heartbeat for running steps.
6. Propagate failures to downstream dependent steps (`blocked`).
7. Compute plan state (`active`, `completed`, `failed`) from step states.
8. Expose planner/executor operations via MCP tools.
9. Add tests for authorization, DAG validation, dependency order, and failure propagation.
10. Add planner quality gates to avoid low-quality decomposition.

### Production controls
- Planner output linting (max fanout, max depth, allowed capability tags).
- Per-plan resource quotas.
- Escalation policy for repeated plan failures.
- Governance logging for planner decisions.

### MCP server
- Module: `agent_orchestrator.mcp_hierarchical`
- Command: `PYTHONPATH=src python3 -m agent_orchestrator.mcp_hierarchical`

## 4) Market/Bidding Scheduler

### Fit
Use when agents have heterogeneous costs/performance and dynamic assignment yields better throughput.

### Step-by-step implementation
1. Define auction task model (`budget`, `priority`, capability constraints).
2. Define bid model (`cost`, `confidence`, `eta`, bidder reliability).
3. Validate bid eligibility (capability match, task open state).
4. Implement deterministic scoring policy and winner selection.
5. Separate task states (`open`, `awarded`, `running`, terminal states).
6. Add reopen path for failed executions.
7. Surface bid transparency tools (`list_bids`) for explainability.
8. Expose auction lifecycle via MCP tools.
9. Add tests for selection correctness and budget constraints.
10. Tune scoring coefficients from production telemetry.

### Production controls
- Anti-gaming checks for consistently overconfident bidders.
- Bid quality calibration by historical performance.
- Budget anomaly detection.
- Human approval threshold for high-budget tasks.

### MCP server
- Module: `agent_orchestrator.mcp_market`
- Command: `PYTHONPATH=src python3 -m agent_orchestrator.mcp_market`

## Comparative Selection Guide

- Choose **Centralized Role Queue** for most teams starting in production.
- Choose **Event-Sourced Blackboard** for strict audit/replay requirements.
- Choose **Hierarchical** for long-horizon decomposable projects.
- Choose **Market** for mixed agent pools where dynamic assignment matters.

## Test Matrix

Each scenario has dedicated tests:

- Centralized: `tests/test_centralized.py` and `tests/test_store.py`
- Blackboard: `tests/test_blackboard.py`
- Hierarchical: `tests/test_hierarchical.py`
- Market: `tests/test_market.py`
- MCP tool contracts: `tests/test_mcp_servers.py`

Run all tests:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
