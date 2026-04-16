# Self-Improving System — Architecture (v0)

**Status:** Draft · **Branch:** `claude/self-improving-ai-system-yD27t` · **Owner:** @mrhappytimes

This is the single source of truth. Any design change happens here first, in a PR,
before code changes. Both Claude Code sessions (and the auditor agent, once running)
read this file at the start of every task.

---

## 1. Mission

Build a small, observable, *gated* autonomous agent that improves itself — slowly,
measurably, and safely — against a fixed benchmark, while driving operating cost
toward zero and, eventually, generating enough revenue to self-fund expansion.

### Non-goals (v0)
- AGI, unbounded capability growth, or "recursive self-improvement" without humans.
- Autonomous code merges to `main`. Week 1–2: human approves every deploy.
- Self-hosted inference. Inference goes to the Anthropic API.
- Multi-tenant or user-facing product features.

### Success definition (v0, 30 days)
1. Agent runs 24/7 on 3 nodes with quorum, <1 unplanned outage >10 min.
2. Benchmark score improves week-over-week for 3 consecutive weeks.
3. Zero budget breaches, zero audit-log gaps, zero unauthorized actions.
4. Cost-per-successful-task trends down.

---

## 2. Build order (strict — each layer depends on the prior)

| # | Layer | Purpose | Gate to next layer |
|---|-------|---------|---------------------|
| 0 | **Guardrails & Identity** | Budget caps, secrets, IAM, kill switch, immutable audit log | Kill switch tested from phone |
| 1 | **Observability** | Structured logs, metrics, dashboards | Dashboard shows live data for 24h |
| 2 | **Memory** | Episodic (Postgres) + Semantic (graph+vector) + Procedural (lessons) | Agent retrieves relevant memory in >80% of tasks |
| 3 | **Evaluation harness** | Fixed benchmark, automated scoring | Benchmark runs green 3 days in a row |
| 4 | **Governance / Auditor agent** | Separate agent, reads logs, vetoes risky actions | Auditor catches ≥1 seeded violation |
| 5 | **Self-modification loop** | Propose → sandbox → eval → auditor → human → deploy → rollback | 3 merged proposals without rollback |
| 6 | **Self-healing** | Watchdog, quorum health, auto-redeploy | Simulated node kill recovers in <5 min |
| 7 | **Redundancy (3 VMs)** | Multi-region quorum | Surviving-majority test passes |

**Do not skip ahead.** Three VMs with no eval harness is three times the drift.

---

## 3. Component inventory

### Compute
- 3× VMs, multi-region. **Default: Hetzner CPX21** (~$8/mo each, CPU-only) —
  inference is API-side. AWS t4g.medium if we need AWS-native IAM.
- Systemd service per node running the agent worker loop.
- Leader election via Postgres advisory lock (simple, no extra infra).

### Data plane
- **Postgres** (managed: Neon free → Supabase $25/mo) — episodic log,
  metrics, queues, lessons. Schema in `db/schema.sql`.
- **pgvector** on the same Postgres — embeddings for semantic search.
- **Graphiti** (Zep's OSS temporal knowledge graph) — "what did I believe
  when" reasoning. Chosen over Cognee for temporal edges, which matter for a
  system that learns from its own history.
- **Mem0** — short-term session/agent memory (layered on top of Postgres).
- **R2** (Cloudflare) — artifacts, snapshots, large log bundles. No egress fees.
- **Cognee** — re-evaluated at day 14 once we know retrieval patterns. Easy to
  add behind the same memory interface.

### Agent runtime
- Python 3.12 worker. Calls Anthropic API.
- **Default model routing:** Sonnet 4.6 for routine, Opus 4.7 for planning /
  hard reasoning, Haiku 4.5 for cheap classification.
- Every action logged to `actions` table *before* execution — a crashed agent
  can replay.
- Hard budget caps enforced in-process (`agent/core/budget_guard.py`) and at
  the API-key level via Anthropic org limits.

### Governance
- **Auditor agent** — separate process, separate API key, separate DB role
  (read-only on `actions`, write-only on `incidents`). Runs on its own
  schedule; can veto proposals before human review.
- **Immutable audit log** — `actions` table uses `REVOKE UPDATE, DELETE` from
  the agent role. WAL-archived off-node daily.

### Secrets
- 1Password CLI or Doppler. No secrets in git, `.env`, or process args.
- Rotated every 30 days via proposal loop (once Layer 5 is stable).

---

## 4. Memory stack rationale

Three distinct memory kinds, do **not** conflate:

| Kind | Stores | Tech | Retrieval |
|------|--------|------|-----------|
| **Episodic** | Raw events: every tool call, prompt, response, cost, outcome | Postgres `actions` | SQL, time-range |
| **Semantic** | Distilled knowledge: entities, relations, facts over time | Graphiti + pgvector | Hybrid graph walk + vector similarity |
| **Procedural** | Actionable lessons: "when X, do Y because Z failed when…" | Postgres `lessons` + embedding | Retrieved before similar tasks by task-fingerprint similarity |

**Why Graphiti over Cognee (for now):** Graphiti's edges carry `valid_from` /
`valid_to` timestamps. A self-improving system needs to ask "what did I believe
last week vs. now, and why did my belief change?" That's native in Graphiti,
patchable but not idiomatic in Cognee. We keep Cognee on the shortlist and
benchmark both against the same eval set at day 14.

---

## 5. Self-improvement loop (gated)

```
 ┌──────────────┐   ┌───────────┐   ┌──────────┐   ┌─────────┐   ┌──────────┐
 │ Agent drafts │──▶│ Sandbox   │──▶│ Eval     │──▶│ Auditor │──▶│ Human    │
 │ proposal PR  │   │ CI tests  │   │ harness  │   │ review  │   │ approval │
 └──────────────┘   └───────────┘   └──────────┘   └─────────┘   └────┬─────┘
                                                                      │
                       ┌────────────────┐   ┌───────────────┐         │
                       │ Post-deploy    │◀──│ Rolling       │◀────────┘
                       │ eval + rollback│   │ deploy        │
                       └────────────────┘   └───────────────┘
```

- Week 1–2: config/prompt changes only.
- Week 3+: code changes allowed once zero rollbacks for 14 consecutive days.
- Rollback is triggered by: eval score drop >5%, cost/task up >20%, incident count >0.

---

## 6. Governance model

- **Agent role**: `INSERT` on `actions`, `proposals`, `metrics`. No `UPDATE` / `DELETE`.
- **Auditor role**: `SELECT` on everything, `INSERT` on `incidents` and
  `audit_findings`. Cannot modify agent code.
- **Human role**: approves PRs, holds kill switch, reviews weekly metrics.
- **Kill switch**: a cron-checked file in R2. If `/killswitch/stop` exists, all
  nodes halt within 60 s. Reachable from phone.

---

## 7. Cost model (target)

| Month | Infra | API | Total target | Notes |
|-------|-------|-----|--------------|-------|
| 1 | ~$50 | ≤$250 | **≤$300** | Hard cap enforced |
| 2 | ~$50 | ≤$200 | ≤$250 | Expect API efficiency gains |
| 3 | ~$50 | ≤$150 | ≤$200 | Prompt caching + model routing matures |
| 6 | ~$75 | variable | **revenue ≥ cost** | Self-sustainability target |

Revenue path is deliberately undefined in v0 — we don't want the system
optimizing for revenue before it can reliably complete a benchmark task. See
`docs/METRICS.md` for the revenue metrics we *measure* from day 1 so we have a
baseline when we turn that loop on.

---

## 8. Locked decisions (v0)

| # | Decision | Choice | Rationale |
|---|----------|--------|-----------|
| 1 | Cloud provider | **Hetzner Cloud** (3× CPX21, multi-region: ash, hil, fsn) | $24/mo vs $75+ elsewhere → more API budget → more loop iterations. Good multi-region coverage. |
| 2 | Managed Postgres | **Neon** (free → Launch $19/mo) | pgvector built in, serverless, point-in-time recovery. |
| 3 | Object storage | **Cloudflare R2** | Zero egress; same account as Access/Workers. |
| 4 | Secrets backend | **Bitwarden Secrets Manager** via `bws` CLI | Open source, per-secret access, free personal tier. |
| 5 | Killswitch + alerts | **Telegram bot** (long-poll on leader) | Phone-reachable; dual-use (receives `/stop`, sends alerts). |
| 6 | Benchmark suite | **"Install-to-spec"** — YAML spec of a system (service, config, health check) → agent provisions a sandbox VM to match → automated verifier scores | Directly mirrors user's intended workload; easy to extend; repeatable. |
| 7 | Human approval channel | **GitHub mobile PR review** (primary) + Telegram notification | Leverages existing infra; defers merge semantics to GitHub. |

### Still open (non-blocking for Layer 0)
- **Revenue hypothesis** — deferred to end of week 2; measured as baseline `$0` until then.
- **Sandbox VM lifecycle for benchmark** — reuse-and-reset vs fresh-per-run; decide when writing benchmark runner.

---

## 9. Glossary

- **Episodic memory**: append-only record of what literally happened.
- **Semantic memory**: distilled, queryable knowledge with typed relations.
- **Procedural memory**: "if-then" lessons the agent consults before acting.
- **Quorum**: majority of nodes (2 of 3) agreeing before a state change.
- **Proposal**: a PR the agent opens against itself to change its own behavior.
- **Rollback**: automatic revert to the last known-good git SHA on regression.
