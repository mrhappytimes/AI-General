# Hetzner provisioning runbook (3-node quorum)

**Goal:** stand up 3 Debian 12 VMs in 3 regions, with agent runtime installed,
secrets fetched via `bws`, talking to Neon Postgres, reporting to the Telegram bot.

Estimated time: 60–90 min for the first node; ~15 min each for nodes 2–3
(they copy from node 1's cloud-init).

## Prerequisites (you, manually, once)
1. Hetzner Cloud account + project → generate API token → store as
   `HETZNER_API_TOKEN` in Bitwarden SM.
2. Neon account → create project `self-improving-system` → enable `pgvector`
   → generate three roles (`agent`, `auditor`, `admin`) → store DSNs.
3. Cloudflare account → R2 bucket `sis-artifacts` → access key → store.
4. Bitwarden Secrets Manager → project `self-improving-system` → machine
   account → populate keys per `docs/secrets-manifest.md`.
5. Telegram → create bot with `@BotFather` → get token → DM the bot once →
   get your `chat_id` via `https://api.telegram.org/bot<TOKEN>/getUpdates`.
6. Apply schema to Neon: `psql "$ADMIN_DSN" -f db/schema.sql`.

## Node layout
| Node | Region | Role wk1 | DNS |
|------|--------|----------|-----|
| sis-1 | ash (Ashburn, US) | leader candidate | sis-1.internal |
| sis-2 | hil (Hillsboro, US) | follower | sis-2.internal |
| sis-3 | fsn (Falkenstein, DE) | follower | sis-3.internal |

Cross-region placement means a single region outage never costs quorum.

## Server spec
- Image: `debian-12`
- Type: `cpx21` (3 vCPU, 4 GB RAM, 80 GB disk, ~$8.09/mo)
- Network: Hetzner Cloud Firewall — inbound only SSH (from a known IP) + ICMP.
  Outbound: `api.anthropic.com:443`, `*.neon.tech:5432`, `api.telegram.org:443`,
  `api.cloudflare.com:443`, `*.r2.cloudflarestorage.com:443`, `github.com:443`,
  `vault.bitwarden.com:443`. Deny-all default.

## Cloud-init (`cloud-init.yaml`)
```yaml
#cloud-config
package_update: true
packages:
  - git
  - python3.12
  - python3-pip
  - postgresql-client
  - ufw
  - curl
users:
  - name: agent
    sudo: false
    shell: /bin/bash
    ssh_authorized_keys:
      - ssh-ed25519 AAAA... (your pubkey)
write_files:
  - path: /etc/systemd/system/sis-agent.service
    content: |
      [Unit]
      Description=Self-Improving System agent
      After=network-online.target
      Wants=network-online.target
      [Service]
      Type=simple
      User=agent
      EnvironmentFile=/etc/sis/env
      ExecStart=/home/agent/venv/bin/python -m self_improving_system.agent.main
      Restart=always
      RestartSec=5
      [Install]
      WantedBy=multi-user.target
runcmd:
  # 1. Install bws CLI
  - curl -fsSL https://bws.bitwarden.com/install.sh | bash
  # 2. Clone repo
  - sudo -u agent git clone https://github.com/mrhappytimes/AI-General.git /home/agent/sis
  - sudo -u agent python3.12 -m venv /home/agent/venv
  - sudo -u agent /home/agent/venv/bin/pip install -r /home/agent/sis/self-improving-system/requirements.txt
  # 3. Firewall (deny-all, allowlist by domain requires egress proxy — start with IP allowlist, tighten later)
  - ufw default deny incoming
  - ufw default allow outgoing
  - ufw allow from <your-ip> to any port 22
  - ufw --force enable
  # 4. Fetch env from Bitwarden, drop to /etc/sis/env (600 root:agent)
  - mkdir -p /etc/sis
  - bws secret list $BWS_PROJECT_ID --output env > /etc/sis/env
  - chown root:agent /etc/sis/env && chmod 640 /etc/sis/env
  # 5. Start
  - systemctl daemon-reload
  - systemctl enable --now sis-agent
```

**Note:** `BWS_ACCESS_TOKEN` and `BWS_PROJECT_ID` must be passed via Hetzner's
user-data at VM creation time (they bootstrap the secret fetch). Both are
scoped to this project only — if leaked, revoke and rotate in Bitwarden.

## Creation command (example, via `hcloud` CLI)
```bash
hcloud server create \
  --name sis-1 \
  --type cpx21 \
  --image debian-12 \
  --location ash \
  --ssh-key "$KEY_NAME" \
  --user-data-from-file cloud-init.yaml \
  --label role=sis,node=1
```
Repeat for `sis-2` (hil) and `sis-3` (fsn).

## Post-creation checks (each node)
```bash
ssh agent@<ip> systemctl status sis-agent   # active (running)
psql "$AGENT_DSN" -c "SELECT kind, count(*) FROM actions WHERE node_id='sis-1' GROUP BY kind;"
# expect at least one 'heartbeat' row within 60s
```

## Day-2 concerns (deferred)
- Replace IP-based SSH allowlist with Tailscale or Cloudflare Tunnel.
- Move from domain-guess egress allowlist to a proper egress proxy (e.g. Squid on a
  dedicated node, or Cloudflare Gateway).
- TLS for inter-node heartbeat (currently implicit — nodes only talk to DB + APIs).
