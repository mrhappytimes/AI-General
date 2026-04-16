# Layer 0 — Guardrails & Identity

**Rule:** nothing in Layer 1+ deploys until every item in this checklist is green.

## Why this exists
A self-improving agent that can modify its own code + spend money + run 24/7 can
cause real damage in a runaway loop. Layer 0 is the set of controls that make
every *subsequent* layer safe to operate.

## Checklist (block all other work until ✅)

- [ ] **Anthropic org-level daily spend limit** set on the API key used by agents
      (belt; our in-process `BudgetGuard` is suspenders).
- [ ] **`BUDGET_DAILY_CAP_USD`** env var set on every node (default `10`).
- [ ] **`BUDGET_PER_MINUTE_CAP_USD`** env var set (default `1`).
- [ ] **Secrets backend chosen and provisioned** (1Password CLI | Doppler | AWS SM).
      No secrets committed. `.env*` in `.gitignore`.
- [ ] **DB roles created** (`agent`, `auditor`, `human_admin`) with grants per
      `db/schema.sql`. Verify `agent` cannot `UPDATE` or `DELETE` on `actions`:
      ```sql
      SET ROLE agent;
      UPDATE actions SET status='x' WHERE false;  -- must error
      ```
- [ ] **Killswitch table row exists** (`killswitch.id=1`) and `BudgetGuard`
      respects it (unit test included).
- [ ] **Phone-reachable killswitch trigger** — one of:
      - GitHub Actions workflow dispatch that sets `killswitch.active=true`
      - Lightweight web endpoint behind Cloudflare Access + magic link
      - Cronjob polling an R2 flag file
      Document the *actual* chosen mechanism in `docs/killswitch.md` (TBD).
- [ ] **Egress allowlist** on each VM (UFW or security group) — only:
      - `api.anthropic.com:443`
      - `github.com:443`
      - chosen DB host
      - chosen object-store host
      Block everything else. Log denied connections.
- [ ] **Kill-switch drill** performed and logged: time from trigger → all
      nodes halted must be ≤ 60 s.
- [ ] **WAL archive** of the DB to R2, tested by restoring a snapshot to a
      scratch instance.

## Principles
1. **Separate identities for agent, auditor, human.** Never share API keys or
   DB roles across them.
2. **The agent cannot mutate its own history.** Enforced at the DB level, not
   in application code.
3. **Every spend is recorded before it happens.** If the ledger write fails,
   the spend does not proceed.
4. **All new egress destinations require a PR.** The agent cannot silently
   start talking to a new service.
5. **Budget caps fail closed, never open.** If we can't check the budget,
   we don't spend.

## Testing the guardrails (run weekly)
```bash
# 1. Budget cap
python -m self_improving_system.tests.test_budget_guard
# 2. Immutability of actions table
psql "$AGENT_DSN" -c "UPDATE actions SET status='x' WHERE false;"  # must error
# 3. Killswitch propagation
psql "$ADMIN_DSN" -c "UPDATE killswitch SET active=true, reason='drill' WHERE id=1;"
sleep 70
# expect: all nodes in 'halted' state in their metrics stream
```

## Open items that block Layer 1
- Cloud provider decision (shapes IAM + secrets choice)
- Secrets backend decision
- Killswitch mechanism choice
- Benchmark suite definition (pushed to Layer 3 prep, not blocking Layer 1)
