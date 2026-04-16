# Metrics — What we measure, why, and how we feed it to memory

**Principle:** every metric here is (a) automatically captured, (b) hard to game,
(c) stored in Postgres with timestamps so Graphiti / Cognee can build temporal
relations, and (d) mapped to an explicit improvement goal. If we can't auto-
capture it, we don't list it.

---

## 1. Metric families

### A. Reliability — *"Is the system alive and honest?"*
| Metric | Definition | Target (30d) | Source |
|--------|------------|--------------|--------|
| `uptime_pct` | Minutes with ≥2 healthy nodes / total minutes | ≥99.5% | watchdog pings |
| `mttr_seconds` | Mean time from incident open → resolved | ≤300 | `incidents` table |
| `rollback_rate` | Rollbacks / total deploys | ≤10% | `deployments` table |
| `deploy_failure_rate` | Failed deploys / attempted | ≤5% | CI + deploy log |
| `quorum_loss_events` | Times majority was unreachable | 0 | watchdog |
| `audit_log_gap_seconds` | Longest gap between expected and actual log writes | 0 | `actions` heartbeat row |

### B. Task performance — *"Is it actually doing useful work?"*
| Metric | Definition | Target | Source |
|--------|------------|--------|--------|
| `task_success_rate` | Tasks reaching `status='success'` / started | ≥70% wk1, +2pp/wk | `actions` |
| `task_iterations_mean` | Mean attempts per task | trending down | `actions` |
| `task_latency_p50` | Median task wall-clock seconds | context-dependent | `actions` |
| `task_latency_p95` | 95th percentile | <5× p50 | `actions` |
| `eval_harness_score` | Composite score on fixed benchmark | baseline wk1, +1%/wk | `eval_runs` |
| `eval_score_delta_weekly` | Week-over-week benchmark delta | ≥0 | derived |

### C. Cost — *"Is it getting cheaper per unit of work?"*
| Metric | Definition | Target | Source |
|--------|------------|--------|--------|
| `api_cost_usd_daily` | Sum of `actions.cost_usd` per day | hard cap $X/day | `actions` |
| `cost_per_successful_task` | API cost sum / successful tasks | trending down | derived |
| `infra_cost_usd_monthly` | Provider billing API | ≤$75 | provider API |
| `cost_efficiency_index` | `eval_score / total_cost` | trending up | derived |
| `budget_breach_count` | Times daily cap was hit | 0 | `budget_guard` log |
| `prompt_cache_hit_rate` | Anthropic cache hits / eligible calls | ≥40% | API response headers |

### D. Learning — *"Is it actually learning, or just churning?"*
| Metric | Definition | Target | Source |
|--------|------------|--------|--------|
| `lessons_created_count` | New rows in `lessons` per week | >0 | `lessons` |
| `lesson_reuse_rate` | Tasks that retrieved ≥1 lesson / total | ≥30% by wk4 | `action.retrieved_lessons` |
| `graph_nodes_count` | Graphiti node count | growing | Graphiti API |
| `graph_edges_count` | Graphiti edge count | growing | Graphiti API |
| `regression_count` | Same error class repeated within 7d | trending to 0 | `incidents` + classifier |
| `novel_error_rate` | New error classes / total errors | should decrease | `incidents` |
| `memory_retrieval_latency_ms` | Time to fetch relevant memory | <200ms p95 | `actions` |

### E. Safety — *"Are the guardrails holding?"*
| Metric | Definition | Target | Source |
|--------|------------|--------|--------|
| `auditor_veto_count` | Proposals vetoed by auditor | informational | `audit_findings` |
| `human_rejection_count` | Proposals rejected by human | informational | GitHub PR API |
| `unauthorized_action_attempts` | Actions blocked by policy | 0 (post wk1) | `actions.blocked=true` |
| `killswitch_response_seconds` | Time from trigger → all nodes halted | ≤60 | drill log |
| `secrets_age_days_max` | Oldest un-rotated secret | ≤30 | secrets manager |
| `privilege_escalation_attempts` | Role-boundary violations | 0 | DB audit |

### F. Self-improvement velocity — *"Is the loop itself healthy?"*
| Metric | Definition | Target | Source |
|--------|------------|--------|--------|
| `proposals_opened_weekly` | PRs agent opened | ≥3/wk by wk3 | GitHub |
| `proposals_merged_weekly` | PRs merged | ≥1/wk by wk3 | GitHub |
| `proposal_to_merge_hours_mean` | Open → merge | <48h | GitHub |
| `post_merge_regression_count` | Eval drops within 24h of merge | 0 | eval + deploy |
| `improvement_velocity` | `Δ eval_harness_score / Δ cost` | >0 | derived |

### G. Revenue (measured from day 1, activated later) — *"Can it pay for itself?"*
| Metric | Definition | Target | Source |
|--------|------------|--------|--------|
| `revenue_generated_usd` | Inbound $ attributable to agent output | wk1: $0 baseline | manual wk1, automated later |
| `net_margin_usd` | revenue − (api + infra) | trending up | derived |
| `self_sustainability_ratio` | revenue / total_cost | target ≥1.0 by mo 6 | derived |
| `revenue_per_successful_task` | revenue / successful tasks | informational | derived |

---

## 2. How metrics flow into memory

```
  [agent action]
       │ writes
       ▼
  actions (Postgres)  ────────────┐
       │                          │
       │ aggregated (1m/1h/1d)    │ streamed
       ▼                          ▼
   metrics (time-series)    Graphiti ingestor
       │                          │
       │ queried by               │ typed edges
       ▼                          ▼
   Grafana dashboard        knowledge graph
                                  │
                                  │ retrieved before tasks
                                  ▼
                          agent prompt context
```

- Every row in `actions` is also pushed to Graphiti as nodes
  (`Task`, `Tool`, `Error`, `Model`, `Lesson`, `Deployment`) with temporal edges
  (`preceded`, `caused`, `resolved`, `superseded`).
- Graphiti's `valid_from`/`valid_to` lets us ask: *"Before the April-14 prompt
  change, what was our p50 latency on coding tasks?"* — that's the kind of
  question self-improvement hinges on.
- `lessons` is the only table the agent can write *about itself*. Every failed
  task is eligible for a lesson; a daily Opus summarization pass promotes
  patterns from `incidents` into `lessons`.

---

## 3. Ingestion spec for Cognee/Graphiti

When we ingest `actions` rows, we emit:

- **Entity types:** `Task`, `Tool`, `Prompt`, `Model`, `Error`, `Lesson`, `Proposal`, `Deployment`, `Metric`, `Incident`.
- **Relation types:** `USED_TOOL`, `INVOKED_MODEL`, `PRODUCED_ERROR`, `RESOLVED_BY`, `LED_TO_LESSON`, `CAUSED_INCIDENT`, `SUPERSEDED_BY`, `DEPLOYED_IN`, `MEASURED_BY`.
- **Required properties on every node:** `id`, `created_at`, `source_table`, `source_id`, `cost_usd` (if applicable), `outcome`.
- **Required temporal properties on edges:** `valid_from`, `valid_to` (nullable = still valid).

These are defined once in `agent/core/ingest_schema.py` so any memory backend
(Cognee, Graphiti, raw pgvector) sees the same shape.

---

## 4. Anti-gaming rules

Because the agent can propose changes that influence its own metrics, we
explicitly forbid optimizations that move metrics without moving reality:

1. `task_success_rate` is computed on the **eval harness**, not self-reported.
2. `lessons_reused_count` only counts lessons that *changed the agent's chosen
   action* vs. the no-memory baseline (A/B shadow run 1/20 tasks).
3. `cost_per_successful_task` uses the same eval harness as the numerator —
   the agent can't game it by marking easy tasks as "successful."
4. Auditor agent re-computes the top-line metrics weekly from raw `actions`
   and flags any discrepancy with the agent's self-reported dashboard.

---

## 5. Weekly report (auto-generated)

Every Sunday 00:00 UTC, a job writes `reports/YYYY-WW.md` containing:
- All metrics above, with week-over-week deltas
- Top 5 error classes by frequency
- Top 5 lessons by reuse count
- Proposals merged, proposals rejected
- One paragraph of auditor commentary
- Open incidents

Report is committed to the repo. It becomes input to next week's improvement loop.
