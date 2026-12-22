# Tally → HubSpot Integration (FastAPI)

[![CI](https://github.com/psdojo/tally-hubspot-fastapi/actions/workflows/ci.yml/badge.svg)](https://github.com/psdojo/tally-hubspot-fastapi/actions/workflows/ci.yml)

Self-hostable **Tally.so to HubSpot** integration built with Python and FastAPI. It receives Tally `FORM_RESPONSE` webhooks and upserts HubSpot CRM contacts.

**Features**:

- Always verifies incoming Tally webhooks with HMAC-SHA256 signatures.
- Routes each submission to a per-form configuration using `data.formId`; unknown/missing forms use the generic template.
- Maps Tally field labels or keys to HubSpot contact properties.
- Validates per-form required fields before calling HubSpot.
- Searches HubSpot by email, then updates the existing contact or creates a new one.
- Deduplicates repeated webhook deliveries and records failed attempts for inspection.

## Setup on a VPS

```bash
curl -fsSL https://raw.githubusercontent.com/psdojo/tally-hubspot-fastapi/main/install.sh | sudo bash
```

The installer:

- Clones the app into `/opt/tally-hubspot` (or updates it with `git pull --ff-only` if already installed).
- Installs Docker if missing.
- Prompts for your public domain, HubSpot token, and Tally signing secret (or uses `DOMAIN`, `HUBSPOT_ACCESS_TOKEN`, `TALLY_SIGNING_SECRET` env vars).
- Writes `.env` and `Caddyfile`, builds the app image tagged with the current commit SHA, and starts Compose with the `production` profile (Caddy automatic HTTPS).
- Waits until `/ready` succeeds and prints your webhook URL: `https://<domain>/webhooks/tally`.

Point your domain's DNS `A` record at the server and open ports `80`/`443`.

## Architecture

```text
Tally form submission
        │
        ▼ (HTTPS POST + Tally-Signature)
FastAPI receiver (/webhooks/tally)
        │
        ├─► HMAC-SHA256 signature check (raw body) ──► 401 if invalid
        ├─► Payload validation ──► 400 if malformed/unsupported
        ├─► FormConfig lookup by formId, or Generic fallback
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

## Templates

Templates live in `app/templates/`:

- `FormConfig` (`app/templates/config.py`) defines `field_mapping`, `required_fields` (always includes `email`), and `static_properties`.
- `GENERIC_TEMPLATE` (`app/templates/generic.py`) is the fallback for unknown or missing `formId`; it requires only `email`.
- `LEAD_GEN_TEMPLATE` (`app/templates/lead_gen.py`) is mapped to Tally form `RW4NkK` in `FORM_CONFIGS` (`app/templates/__init__.py`). It requires `email`, `firstname`, `lastname`, `company`, `jobtitle`, and `company_size`, supports optional `newsletter_opt_in`, and statically sets `lifecyclestage=lead`.

Add a template by defining a `FormConfig` and adding it to `FORM_CONFIGS`.

## Configuration

Environment variables (see `.env.example`):

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `HUBSPOT_ACCESS_TOKEN` | Yes | — | HubSpot Private App token with `crm.objects.contacts.read` and `crm.objects.contacts.write` |
| `TALLY_SIGNING_SECRET` | Yes | — | Tally webhook signing secret; signature verification is always required |
| `DATABASE_PATH` | No | `data/events.db` | SQLite path for idempotency and failure tracking |
| `WEBHOOK_TIMEOUT_SECONDS` | No | `8.0` | Hard budget for the whole HubSpot upsert; keep below Tally's 10s timeout |
| `LOG_LEVEL` | No | `INFO` | Plain-text log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `COMPOSE_PROFILES` | No | unset | `production` for Caddy HTTPS; `development` for a temporary Cloudflare quick tunnel |

HubSpot API base URL and client retry/timeout behavior are fixed in code (no env settings).

## Development

### Python

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your HubSpot token and Tally signing secret

uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Run tests:

```bash
pytest
```

Services can be injected into `create_app()` for tests: `settings`, `hubspot_client`, `event_store`, and `form_configs`.

### Docker Compose

App only on `127.0.0.1:8000` (no exposure services):

```bash
docker compose up -d --build
```

Local testing with a temporary Cloudflare quick tunnel (`development` profile):

```bash
docker compose --profile development up -d --build
docker compose logs cloudflared-quick
```

Staging/VPS with Caddy HTTPS (`production` profile; requires Caddyfile and `.env` with `COMPOSE_PROFILES=production`):

```bash
COMMIT_SHA="$(git rev-parse --short HEAD)" docker compose --profile production up -d --build
```

## Probes

```bash
curl http://localhost:8000/health   # {"status":"ok"}
curl http://localhost:8000/ready    # {"status":"ready"}
```

- `/health` is a liveness probe.
- `/ready` returns `503` until `HUBSPOT_ACCESS_TOKEN`, `TALLY_SIGNING_SECRET`, and the SQLite store are usable.
