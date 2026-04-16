# Self-Improving System

A small, gated, autonomous agent that improves itself against a fixed benchmark
while trending its operating cost toward zero.

**Status:** v0 scaffolding. Not runnable yet — see `ARCHITECTURE.md` §8 for
blocking decisions.

## Map of the repo
```
self-improving-system/
├── ARCHITECTURE.md        ← source of truth; read this first
├── docs/
│   └── METRICS.md         ← what we measure and how it feeds memory
├── db/
│   └── schema.sql         ← Postgres schema (actions, lessons, metrics, …)
├── agent/
│   └── core/
│       ├── action_logger.py   ← immutable audit log writer
│       └── budget_guard.py    ← hard budget cap
├── infra/
│   └── guardrails/
│       └── README.md      ← Layer 0 runbook (build this first)
└── observability/
    └── README.md          ← Layer 1 spec (dashboards, alerts, rollups)
```

## Build order (strict)
0. Guardrails & identity — `infra/guardrails/`
1. Observability — `observability/`
2. Memory (episodic + semantic + procedural)
3. Evaluation harness
4. Governance / auditor agent
5. Self-modification loop
6. Self-healing
7. Redundancy (3 VMs)

See `ARCHITECTURE.md` §2 for the gate between each layer.

## Development
- Branch: `claude/self-improving-ai-system-yD27t`
- Every design change: PR against `ARCHITECTURE.md` first, then code.
- Two parallel Claude Code sessions may touch this tree — coordinate via
  the `ARCHITECTURE.md` "Open decisions" section and distinct subdirectories:
  - Session A (infra): `infra/`, `db/`, `observability/`
  - Session B (agent): `agent/`, `docs/`

## Critical non-negotiables
- The agent cannot `UPDATE`/`DELETE` the `actions` table. Ever.
- Every LLM call passes through `BudgetGuard` before the API call.
- No merge to `main` without human approval during weeks 1–2.
- Auditor agent uses a different API key, DB role, and process.

## Open decisions (blocks progress)
1. Cloud provider (Hetzner / AWS / GCP)
2. Secrets backend (1Password / Doppler / AWS SM)
3. Benchmark suite for the eval harness
4. Killswitch mechanism
5. Alert channel
