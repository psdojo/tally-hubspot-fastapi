
# Tally → HubSpot Integration (FastAPI)

[![CI](https://github.com/psdojo/tally-hubspot-fastapi/actions/workflows/ci.yml/badge.svg)](https://github.com/psdojo/tally-hubspot-fastapi/actions/workflows/ci.yml)

Self-hostable **Tally.so to HubSpot** integration built with Python and FastAPI. It receives Tally `FORM_RESPONSE` webhooks and upserts HubSpot CRM contacts.

**Features**:

- Verifies incoming Tally webhooks with HMAC-SHA256 signatures.
- Routes each submission to a per-form configuration using `data.formId`.
- Maps Tally field labels or keys to HubSpot contact properties.
- Validates per-form required fields before calling HubSpot.
- Searches HubSpot by email, then updates the existing contact or creates a new one.
- Deduplicates repeated webhook deliveries and records failed attempts for inspection.


## Demo

https://github.com/user-attachments/assets/ff4252e3-0f8b-43d6-89e1-4b5418d85ac7


## How to setup

```Shell
curl -fsSL https://raw.githubusercontent.com/psdojo/tally-hubspot-fastapi/main/install.sh | sudo bash
```




##  Architecture

```text
Tally form submission
        │
        ▼ (HTTPS POST + Tally-Signature)
FastAPI receiver (/webhooks/tally)
        │
        ├─► HMAC-SHA256 signature check (raw body)
        ├─► Payload validation
        ├─► explicit FormConfig lookup or Generic template fallback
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

## Development

### Python:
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
curl http://localhost:8000/ready    # {"status":"ready"} once credentials and SQLite are usable
```

`/health` is a liveness probe. `/ready` returns `503` until the HubSpot token, Tally signing secret, and SQLite store are usable.

### Using docker compose:
```bash
docker compose --profile development up -d --build
```

## License

MIT License — free to use, modify, distribute, and use commercially. See [LICENSE](LICENSE).





