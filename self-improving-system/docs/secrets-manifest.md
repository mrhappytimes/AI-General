# Secrets manifest

All secrets live in a single Bitwarden Secrets Manager project:
`self-improving-system`. Machine accounts:

| Account | Scope | Used by |
|---------|-------|---------|
| `sis-agent` | read-only on project | agent nodes |
| `sis-auditor` | read-only on project | auditor process |
| `sis-bootstrap` | read-only on project, time-limited | cloud-init on first boot |

**Rule:** nothing below ever appears in git, `.env` files, shell history, or
process arguments. Only Bitwarden → process memory → used. No disk writes.

| Key | Purpose | Rotation |
|-----|---------|----------|
| `ANTHROPIC_API_KEY` | Agent LLM calls. Org-level daily cap set to 2× `BUDGET_DAILY_CAP_USD`. | 30 days |
| `ANTHROPIC_API_KEY_AUDITOR` | Auditor LLM calls. Separate key so auditor spend is independently billed + capped. | 30 days |
| `DATABASE_URL_AGENT` | Postgres DSN for `agent` role. | 90 days |
| `DATABASE_URL_AUDITOR` | Postgres DSN for `auditor` role. | 90 days |
| `DATABASE_URL_ADMIN` | Postgres DSN for `human_admin` — only loaded when running migrations; never on an agent node. | 90 days |
| `TELEGRAM_BOT_TOKEN` | Bot that receives `/stop` and sends alerts. | 180 days |
| `TELEGRAM_CHAT_ID_OWNER` | Only chat authorized to issue commands. | n/a (identity) |
| `HETZNER_API_TOKEN` | VM provisioning + sandbox lifecycle for benchmark. Read-write scope. | 60 days |
| `R2_ACCOUNT_ID` | Cloudflare R2 account. | n/a |
| `R2_ACCESS_KEY_ID` | R2 access key. | 60 days |
| `R2_SECRET_ACCESS_KEY` | R2 secret. | 60 days |
| `GITHUB_PAT_AGENT` | PAT used by agent to open PRs on its own repo. Fine-grained, scoped to this repo only, PR + contents write. | 60 days |
| `BWS_ACCESS_TOKEN` | **Bootstrap only.** Passed to cloud-init to fetch the rest. Never stored on disk on a running node. | per-boot |

## Provisioning procedure (one-time, manual)
1. Create Bitwarden organization (or use existing).
2. Enable Secrets Manager on the organization.
3. Create project `self-improving-system`.
4. Add each secret above with a placeholder; replace with real values.
5. Create three machine accounts as listed; grant read access on the project.
6. Copy each access token → safe place (only you see it).
7. `sis-bootstrap`'s token goes into Hetzner cloud-init user-data; **delete
   or rotate it after the node boots successfully.**

## Verification checklist
- [ ] `bws --access-token $SIS_AGENT_TOKEN secret list $PROJECT_ID` returns all keys.
- [ ] `bws --access-token $SIS_AUDITOR_TOKEN secret list $PROJECT_ID` returns all keys.
- [ ] Attempting to *write* a secret with `sis-agent` fails with permission denied.
- [ ] `git grep -E '(ANTHROPIC|TELEGRAM|HETZNER)_[A-Z_]*=' .` returns no hits.
- [ ] No file under `/etc/sis/` on any node contains a plaintext secret (values
      are held only in the sis-agent process memory).
