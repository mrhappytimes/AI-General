# Personal Browserling

A small "Browserling-style" personal site: open the launcher, click a
tile, and you're in a persistent Chromium session running on your
Hetzner box, streamed into the browser tab. Cloudflare Access fronts
everything for SSO; Cloudflare Tunnel removes the need to open inbound
ports on the host.

```
   Browser (anywhere)
        │  https://browserling.<your-domain>           (Vercel + CF Access)
        ▼
   Next.js launcher  ──tile click──►  https://chrome.<your-domain>
                                                 │  (CF Access SSO)
                                                 ▼
                                        Cloudflare Tunnel
                                                 │
                                                 ▼
                                        Hetzner box (Docker)
                                        chromium  +  cloudflared
```

## Repo layout

```
apps/launcher/   Next.js 15 app deployed to Vercel (the tile picker)
infra/           docker-compose stack to run on the Hetzner box
```

## Quick start

### 1. Hetzner box

```bash
# On the Hetzner host
git clone <this repo> && cd personal-browserling/infra
cp .env.example .env
# Set CLOUDFLARE_TUNNEL_TOKEN
./bootstrap.sh
```

See `infra/README.md` for the Cloudflare Zero Trust setup (Tunnel +
Access policies).

### 2. Vercel deploy

```bash
cd apps/launcher
npm install
cp .env.example .env.local
# Set NEXT_PUBLIC_CHROMIUM_URL=https://chrome.<your-domain>
npm run dev
```

When you're happy, push and import the `apps/launcher/` directory as a
Vercel project (Root Directory: `personal-browserling/apps/launcher`).
Add `NEXT_PUBLIC_CHROMIUM_URL` to the project's environment variables.
Then put the launcher's hostname behind its own Cloudflare Access
application with the same single-user policy.

## Verification checklist

1. `docker compose ps` on the host shows both `chromium` and
   `cloudflared` healthy.
2. Hitting `https://chrome.<your-domain>` from any device prompts CF
   Access SSO once, then loads KasmVNC with Chromium running.
3. Logging into a site (e.g. Gmail), restarting the container, and
   reopening the tab keeps you logged in (persistence check).
4. The Vercel launcher renders one tile pointing at the Chromium URL;
   tapping it opens the session in a new tab.
5. Mobile (iOS Safari, Android Chrome): tile tappable, KasmVNC accepts
   touch input, on-screen keyboard works.

## Adding a second browser later

The architecture is built for it but v1 is Chromium-only. To add e.g.
Firefox:

1. Add a `firefox` service to `infra/docker-compose.yml` using
   `lscr.io/linuxserver/firefox`.
2. Add a public hostname (`firefox.<your-domain>`) to the same
   Cloudflare Tunnel pointing at `firefox:3001`.
3. Add a Cloudflare Access application for that hostname.
4. Add an entry to `apps/launcher/lib/browsers.ts` and a matching
   `NEXT_PUBLIC_FIREFOX_URL` env var.

## Notes

- This portal speaks plain HTTPS:443 to Cloudflare. It's designed for
  legitimate remote access to your own machines from networks you're
  allowed to use it on. It is **not** a censorship-circumvention tool
  and does not attempt to defeat TLS interception or DPI.
- Single-user by design. Don't expose without Cloudflare Access (or an
  equivalent SSO gate) in front.
