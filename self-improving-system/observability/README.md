# Layer 1 — Observability

**Goal:** you can answer, within 30 seconds and without SSHing into anything:
*"What is the agent doing right now, how much has it spent today, and is
anything on fire?"*

## Components

### 1. Structured action log → Postgres
Already wired in `agent/core/action_logger.py`. Every tool call, LLM call,
deploy, and heartbeat writes a row. **Immutable.** This is the single source
of truth; everything else is derived.

### 2. Metrics rollup job (1-minute cadence)
A cron/systemd-timer on the leader node runs `jobs/rollup_metrics.py` (TBD)
every minute and writes `metrics` rows. It computes from the last full
minute of `actions`:
- `api_cost_usd_per_minute`
- `task_success_rate_5m` (rolling)
- `task_latency_p50` / `p95`
- `heartbeat_gap_max_seconds`
- `prompt_cache_hit_rate_5m`

And daily (00:05 UTC):
- `uptime_pct_24h`
- `cost_per_successful_task_24h`
- `lesson_reuse_rate_7d`
- `regression_count_7d`

### 3. Grafana dashboard
Pointed at the Postgres `metrics` + `actions` tables. Six panels, one screen:

| Panel | Query basis | Alert threshold |
|-------|-------------|-----------------|
| Spend today vs cap | `budget_ledger` | ≥80% of daily cap |
| Task success rate (24h, sliding) | `actions` | <60% for 30 min |
| Active incidents | `incidents WHERE resolved_at IS NULL` | any critical |
| Node heartbeat freshness | `actions WHERE kind='heartbeat'` | any node >120s stale |
| Eval harness score trend | `eval_runs` | drop >5% vs prior |
| Proposals pending human review | `proposals WHERE human_decision IS NULL` | count >5 |

Dashboard JSON will live at `observability/dashboards/main.json` once Grafana
is provisioned; for now the panel specs above are the contract.

### 4. Alerts (all route to the same channel)
- Budget breach imminent (≥80%)
- Node heartbeat stale >2 min
- Incident severity high/critical opened
- Eval score drop >5% post-deploy
- Killswitch activated
- Auditor finding severity=critical

**Route:** default to a private Telegram/Discord/Slack channel. Phone-reachable.
Choose one and document in `docs/alerts.md`.

## What we explicitly don't do in Layer 1
- Distributed tracing (overkill for 3 nodes, revisit if we ever hit 10+)
- Log aggregation beyond Postgres (the structured log *is* the aggregation)
- Per-user analytics (no users yet)

## Feeding memory from observability
The same `actions` + `metrics` + `incidents` tables that power the dashboard
also feed Graphiti and pgvector. No separate pipeline — we don't want the
dashboard view of reality to diverge from the memory view. One source, many
queries.

## Gate to Layer 2
The dashboard must show live data for 24 h with <1 minute gaps before we start
building the memory layer on top. This proves the observability substrate is
trustworthy — which it has to be, because memory is built *from it*.
