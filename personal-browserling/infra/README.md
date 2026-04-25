# Hetzner host — chromium + cloudflared stack

This is the server-side half of the personal-browserling project. It runs
a persistent Chromium container with a built-in HTML5 VNC client
(KasmVNC, bundled in the linuxserver image) and exposes it through a
Cloudflare Tunnel — no inbound ports on the host.

## One-time setup on the Hetzner box

1. **Create the Cloudflare resources** (Zero Trust dashboard):
   - **Tunnel**: e.g. `personal-browserling`. Copy its token.
   - In the tunnel's *Public Hostname* tab, add an entry:
     - Subdomain: `chrome` (or whatever you prefer)
     - Domain: your Cloudflare-managed domain
     - Service: `HTTP` → `chromium:3001`
   - **Access application** for the public hostname above with a
     single-user policy (your Google/GitHub identity, MFA enforced).
   - **Access application** for the launcher hostname (e.g.
     `browserling.<domain>`, which points at Vercel) with the same
     policy.

2. **Copy this directory to the host** (e.g. `/opt/personal-browserling/`).

3. **Configure**:
   ```bash
   cp .env.example .env
   # set CLOUDFLARE_TUNNEL_TOKEN
   ```

4. **Run**:
   ```bash
   ./bootstrap.sh
   ```

5. **Verify**: open `https://chrome.<your-domain>` in a browser — you
   should hit Cloudflare Access SSO, then land in KasmVNC with Chromium
   running. Log into Gmail/etc.; the profile is persistent (Docker
   volume `chromium_config`).

## Operations

```bash
docker compose ps          # status
docker compose logs -f     # tail logs
docker compose pull && docker compose up -d   # update
docker compose down        # stop (data persists in the volume)
```

To wipe the Chromium profile (start fresh):
```bash
docker compose down
docker volume rm infra_chromium_config
```

## Resource sizing

The Chromium container needs ~1.5–2 GB RAM under typical load and ~2 GB
shared memory (`shm_size`) for sane WebGL/video. A Hetzner CX22
(2 vCPU / 4 GB RAM / 40 GB disk) is comfortable.
