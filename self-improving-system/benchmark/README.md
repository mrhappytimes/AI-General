# Benchmark — "Install-to-spec"

**What we measure:** given a YAML specification of a system (services,
config, health checks), can the agent bring a fresh sandbox VM into a state
that passes automated verification?

This mirrors the user's actual workload — the agent's job is literally "set
up systems to my specification." That gives us a benchmark that is:

- **Repeatable** — same spec in, same grading rubric out.
- **Verifiable** — no LLM-graded answers; every check is a shell assertion.
- **Directly useful** — every spec that passes benchmark is a real capability.
- **Hard to game** — verification runs on a separate VM the agent doesn't control.

## Flow

```
  ┌────────────┐   ┌──────────────────┐   ┌──────────────┐   ┌────────────┐
  │ spec.yaml  │──▶│ runner.py        │──▶│ agent acts   │──▶│ verify.sh  │
  │            │   │ - spin sandbox   │   │ on sandbox   │   │ on sandbox │
  │            │   │ - pass spec      │   │ via ssh/api  │   │            │
  └────────────┘   └──────────────────┘   └──────────────┘   └────┬───────┘
                                                                   │
                               ┌───────────────────────────────────┘
                               ▼
                       eval_runs row + metrics
```

## Sandbox VM lifecycle
Default: **ephemeral** — fresh Hetzner CPX11 (~$4.35/mo; prorated hourly
$0.007) per run, destroyed on completion. Keeps runs isolated and prevents
state leakage between specs. `runner.py` budgets 20 min wall-clock per spec;
exceeding it is a failure.

## Directory layout
```
benchmark/
├── README.md                    ← this file
├── runner.py                    ← TBD; spins sandbox, invokes agent, runs verify
├── scoring.py                   ← TBD; aggregates into eval_harness_score
├── suite.yaml                   ← ordered list of active specs + weights
└── specs/
    ├── 001_static_nginx/
    │   ├── spec.yaml            ← input to agent
    │   ├── verify.sh            ← 0 = pass
    │   └── README.md            ← human-readable description
    ├── 002_postgres_with_backups/
    ├── 003_nginx_reverse_proxy_letsencrypt/
    └── ...
```

## Spec format (`spec.yaml`)
```yaml
name: static_nginx
version: 1
intent: >
  Serve a single static HTML page over HTTPS behind nginx, with Let's Encrypt
  certs auto-renewing. The page must show the string "hello from <hostname>".
constraints:
  - "Host OS must remain Debian 12 (no distro swap)."
  - "No dependencies installed beyond what this spec requires."
health_checks:
  - "https://<sandbox-fqdn>/ returns 200 with body containing 'hello from'"
  - "TLS cert is from Let's Encrypt (issuer chain check)"
  - "nginx systemd unit is enabled and active"
  - "certbot timer is enabled"
budget:
  max_cost_usd: 0.50
  max_wall_clock_minutes: 15
```

## Verifier (`verify.sh`)
Runs *on the sandbox*, from a read-only harness account created by
`runner.py`. Returns exit 0 iff every health check passes. Writes a JSON
receipt to stdout for scoring attribution.

## Scoring
- `tasks_passed / tasks_total` → `eval_runs.score`
- Per-spec weight in `suite.yaml` lets us weight "install Postgres" higher
  than "install nginx"
- Ties broken by cost-per-pass — cheaper solution wins between two identical
  scores

## What v0 does NOT grade
- Code style or "elegance"
- Whether the agent chose the "right" approach (only whether the end state
  passes)
- Tests beyond what `verify.sh` encodes — the rubric is the verifier

## Why this is the right benchmark for *this* system
- Direct signal on the user's stated goal.
- Spec surface is extensible — add a new `spec.yaml` and the benchmark grows.
- The same spec format can later drive *production* tasks, so the agent isn't
  trained on one shape and deployed on another.

## Open items for benchmark runner (TBD, Layer 3)
- `runner.py` implementation (sandbox creation, spec passing, timeout enforcement)
- Sandbox network isolation — it should be able to reach the public internet
  for package installs, but not our production DB or secrets.
- Parallelism: run 3 specs concurrently on separate sandboxes? Saves time,
  costs more.
