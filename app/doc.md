# Tally → HubSpot Integration (FastAPI)

[![CI](https://github.com/psdojo/tally-hubspot-fastapi/actions/workflows/ci.yml/badge.svg)](https://github.com/psdojo/tally-hubspot-fastapi/actions/workflows/ci.yml)

A clean, self-hostable **Tally.so → HubSpot** integration built with Python and FastAPI. It receives Tally `FORM_RESPONSE` webhooks and creates or updates HubSpot CRM contacts without Zapier, Make, or another automation platform.

The service supports **multiple Tally forms** in one deployment. Out of the box every form uses the built-in Lead Generation template; each form can optionally override field mapping, required fields, and static HubSpot properties via `FORM_CONFIGS` keyed by `formId`.

Teams use [Tally.so](https://tally.so) for lead capture, onboarding, and support forms. This service:

- Verifies incoming Tally webhooks with HMAC-SHA256 signatures.
- Routes each submission to a per-form configuration using `data.formId`.
- Maps Tally field labels or keys to HubSpot contact properties.
- Validates per-form required fields before calling HubSpot.
- Searches HubSpot by email, then updates the existing contact or creates a new one.
- Deduplicates repeated webhook deliveries and records failed attempts for inspection.


# 2. How to setup

```Shell
curl -fsSL https://raw.githubusercontent.com/psdojo/tally-hubspot-fastapi/main/scripts/install.sh | sudo bash
```



## 2. Architecture

```text
Tally form submission
        │
        ▼ (HTTPS POST + Tally-Signature)
FastAPI receiver (/webhooks/tally)
        │
        ├─► HMAC-SHA256 signature check (raw body)
        ├─► Payload validation
        ├─► explicit FormConfig lookup or default Lead Generation template
        ├─► Field mapping + required-field validation ──► 400 if incomplete
        ├─► SQLite idempotency claim (eventId)
        │
        ▼ (hard 8s budget, below Tally's 10s timeout)
HubSpot Contacts API
  ├── POST /crm/v3/objects/contacts/search (by email)
  ├── PATCH /crm/v3/objects/contacts/{id}  (if found)
  └── POST /crm/v3/objects/contacts        (if new)
```

Processing is synchronous so Tally receives a truthful `200` only after HubSpot succeeds. If HubSpot is unavailable, the service returns a non-2xx response and Tally retries the delivery.

Prerequisites

- Python 3.12+ (3.13 is used by the Docker image), or Docker / Docker Compose.
- A [Tally.so](https://tally.so) account with a published form.
- A [HubSpot](https://developers.hubspot.com) account or Developer Test Account with a Private App / Service Key that has:
  - `crm.objects.contacts.read`
  - `crm.objects.contacts.write`
- A public HTTPS endpoint for local testing (Cloudflare Tunnel, ngrok, or a reverse proxy).

## 6. Local installation

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your HubSpot token and Tally signing secret

uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Verify both probes:

```bash
curl http://localhost:8000/health   # {"status":"ok"}
curl http://localhost:8000/ready    # {"status":"ready"} once credentials and a form are configured
```

`/health` is a liveness probe. `/ready` returns `503` until the HubSpot token, required Tally secret, a usable form template, and SQLite store are usable.

## 13. Deployment

### Guided VPS installer (recommended for a custom VPS)

For a fresh VPS with Docker and Docker Compose v2:

```bash
./scripts/install.sh
```

It prompts only for missing values — existing `.env` tokens and `HUBSPOT_ACCESS_TOKEN` / `TALLY_SIGNING_SECRET` env vars are reused, so it also works non-interactively. Then it:

- writes `.env` (`chmod 600`) and `Caddyfile`
- starts the stack with Caddy automatic HTTPS (`compose.vps.yml`)
- waits for `/ready` and prints your `https://<domain>/webhooks/tally` URL

Point your domain's DNS A record at the VPS and allow ports 80/443 before running.

### Cloudflare Tunnel (optional overrides)

- **Permanent URL (Named Tunnel):** Add `CLOUDFLARE_TUNNEL_TOKEN=...` to `.env`, route your hostname to `http://tally-hubspot:8000` in Cloudflare Zero Trust, and run:
  ```bash
  docker compose -f compose.yml -f compose.tunnel.yml up -d --build
  ```
- **Temporary testing only (Quick Tunnel, no domain needed):** Generates an ephemeral `*.trycloudflare.com` URL (not for production, because the URL changes on container restart):
  ```bash
  docker compose -f compose.yml -f compose.quicktunnel.yml up -d --build
  docker compose -f compose.yml -f compose.quicktunnel.yml logs -f cloudflared
  ```

### Manual Docker Compose

```bash
cp .env.example .env
# Edit .env with your credentials

docker compose up -d --build
```

The SQLite database is persisted in `./data` via the mounted `/app/data` volume. The Compose health check calls `/ready`.

### One-click deploy on Railway

Railway's one-click **Deploy on Railway** button uses a published Railway Template ID (`https://railway.com/new/template/<TEMPLATE_ID>`). Until you publish a template, deploy directly from GitHub:

1. Open [railway.com/new](https://railway.com/new) → **Deploy from GitHub repo** → select `psdojo/tally-hubspot-fastapi` (Railway reads [railway.toml](railway.toml) and [Dockerfile](Dockerfile)).
2. Add `HUBSPOT_ACCESS_TOKEN` and `TALLY_SIGNING_SECRET` under **Variables**.
3. Under **Settings → Networking**, generate a public domain and set your Tally webhook endpoint to `https://<your-domain>.up.railway.app/webhooks/tally`.
4. *(Optional)* Attach a Railway Volume mounted at `/app/data` to persist SQLite deduplication and failure records across redeploys.

### One-click deploy on Render

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/psdojo/tally-hubspot-fastapi)

1. Click **Deploy to Render** above (uses [render.yaml](render.yaml)).
2. Paste your `HUBSPOT_ACCESS_TOKEN` and `TALLY_SIGNING_SECRET` when prompted.
3. Once deployed, set your Tally webhook endpoint to `https://<your-service>.onrender.com/webhooks/tally`.

> Render's free web service tier uses an ephemeral filesystem and spins down on inactivity. For persistent SQLite storage across redeploys, attach a Render Disk at `/app/data` on a paid tier.
