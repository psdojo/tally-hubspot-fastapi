# Tally → HubSpot Integration (FastAPI)

A clean, self-hostable **Tally.so → HubSpot** reference integration built with Python and FastAPI. It receives Tally `FORM_RESPONSE` webhooks and creates or updates HubSpot CRM contacts without relying on Zapier, Make, or other third-party automation platforms.

---

## 1. Project Overview & Business Use Case

Teams using [Tally.so](https://tally.so) for lead capture, onboarding, or support forms often want submissions synced directly to HubSpot CRM Contacts. This repository provides a lightweight, transparent webhook service that:
- Verifies incoming Tally webhooks using HMAC-SHA256 signatures.
- Maps configurable Tally form fields to HubSpot contact properties.
- Searches HubSpot by email and either updates the existing contact or creates a new one.
- Deduplicates repeated webhook deliveries and persists failed submissions for recovery.

---

## 2. Architecture Diagram

```text
Tally Form Submission
        │
        ▼ (HTTPS POST + Tally-Signature)
FastAPI Receiver (/webhooks/tally)
        │
        ├─► HMAC-SHA256 Signature Check (raw body)
        ├─► Payload Validation & Field Mapping
        ├─► SQLite Idempotency Store (eventId)
        │
        ▼ (CRM Contacts v3 API)
HubSpot Contacts API
  ├── POST /crm/v3/objects/contacts/search (by email)
  ├── PATCH /crm/v3/objects/contacts/{id}  (if found)
  └── POST /crm/v3/objects/contacts        (if new)
```

---

## 3. Features

- **Webhook signature verification**: Validates `Tally-Signature` (HMAC-SHA256, Base64) against raw request bytes.
- **Configurable field mapping**: Map Tally field labels (case-insensitive) or field keys to HubSpot contact properties via `FIELD_MAPPING`.
- **Safe field-type normalization**: Handles text, email, phone, numbers, booleans, and option-based fields (`CHECKBOXES`, `MULTIPLE_CHOICE`, `DROPDOWN`).
- **HubSpot CRM v3 upsert**: Searches by email, updates existing contacts, or creates new ones.
- **Bounded retries**: Handles HubSpot `429` rate limits (respecting `Retry-After`) and `5xx`/network errors within Tally's 10-second webhook timeout.
- **Idempotency & recovery**: SQLite store tracks `eventId` to ignore duplicate deliveries and records failed events for replay via `python -m app.replay`.
- **PII-safe structured logging**: JSON logs exclude customer names, emails, phones, and raw payloads.

---

## 4. Prerequisites

- Python 3.13+ (or Docker / Docker Compose)
- A [Tally.so](https://tally.so) account with a published form
- A [HubSpot](https://developers.hubspot.com) account (or Developer Test Account) with a Private App / Service Key having `crm.objects.contacts.read` and `crm.objects.contacts.write` scopes
- A public HTTPS endpoint for local testing (e.g., Cloudflare Quick Tunnel, ngrok, or a reverse proxy)

---

## 5. Tally Form Setup

1. Create or open a form in Tally.
2. Add an **Email** field (required for contact matching in HubSpot).
3. Add any additional fields you want synced (by default: `First Name`, `Last Name`, `Company`, `Phone`).
4. Publish the form.

---

## 6. Tally Webhook Configuration

1. In your Tally form, open **Integrations → Webhooks**.
2. Set the **Endpoint URL** to `https://<your-domain>/webhooks/tally`.
3. Enable **Signing secret** and copy the generated secret into `TALLY_SIGNING_SECRET` in `.env`.
4. Save and test with a real submission.

Reference: [Tally Webhooks Documentation](https://tally.so/help/webhooks)

---

## 7. HubSpot Developer Test Account Setup

1. Sign in to your HubSpot Developer account.
2. Create a **Developer Test Account** for safe integration testing.
3. Verify you can view **CRM → Contacts** in that test portal.

---

## 8. HubSpot Service Key Configuration

1. In your HubSpot portal, go to **Settings → Integrations → Legacy Apps / Private Apps** (or Developer Service Keys).
2. Create an app/key with scopes:
   - `crm.objects.contacts.read`
   - `crm.objects.contacts.write`
3. Copy the access token (`pat-...`) into `HUBSPOT_ACCESS_TOKEN` in `.env`.

Reference: [HubSpot CRM Contacts v3 Guide](https://developers.hubspot.com/docs/api-reference/crm-contacts-v3/guide)

---

## 9. Environment Variables

Copy `.env.example` to `.env` and configure:

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `HUBSPOT_ACCESS_TOKEN` | Yes | `""` | HubSpot Private App / Service Key token |
| `HUBSPOT_BASE_URL` | No | `https://api.hubapi.com` | HubSpot API base URL |
| `TALLY_SIGNING_SECRET` | Yes (when signature required) | `""` | Tally webhook signing secret |
| `TALLY_REQUIRE_SIGNATURE` | No | `true` | Enforce `Tally-Signature` verification |
| `FIELD_MAPPING` | No | 5-field default | JSON object mapping Tally label/key → HubSpot property |
| `DATABASE_PATH` | No | `data/events.db` | SQLite path for idempotency and failed events |
| `HUBSPOT_TIMEOUT_SECONDS` | No | `4.0` | Per-request timeout for HubSpot HTTP calls |
| `HUBSPOT_MAX_RETRIES` | No | `2` | Max retries on `429` / `5xx` / network errors |
| `HUBSPOT_RETRY_BASE_DELAY` | No | `0.5` | Base backoff delay in seconds |
| `LOG_LEVEL` | No | `INFO` | Logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |

---

## 10. Local Installation

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your credentials

uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Verify health:

```bash
curl http://localhost:8000/health
```

---

## 11. Docker Deployment

### Guided VPS Installer (Recommended for Custom VPS)

For a fresh VPS with Docker and Docker Compose v2, run the guided installer:

```bash
./scripts/install.sh
```

It walks you through:
- Choosing built-in automatic HTTPS via Caddy ([compose.vps.yml](compose.vps.yml)), a Cloudflare Named Tunnel ([compose.tunnel.yml](compose.tunnel.yml)), an automated Cloudflare Quick Tunnel ([compose.quicktunnel.yml](compose.quicktunnel.yml)), or an existing reverse proxy.
- Entering and verifying your `HUBSPOT_ACCESS_TOKEN` and `TALLY_SIGNING_SECRET` into `.env` (`chmod 600`).
- Building, starting, and verifying `/health`, then printing the exact `/webhooks/tally` URL to paste into Tally.

### Manual Docker Compose

```bash
cp .env.example .env
# Edit .env with your credentials

docker compose up -d --build
```

The SQLite database is persisted in `./data` via the mounted `/app/data` volume.

To replay any failed submissions stored in SQLite:

```bash
python -m app.replay
```

### One-Click Deploy on Railway

Railway's one-click **Deploy on Railway** button uses a published Railway Template ID (`https://railway.com/new/template/<TEMPLATE_ID>`). Until you publish a template in Railway, users can deploy directly from GitHub:

1. Open [railway.com/new](https://railway.com/new) → **Deploy from GitHub repo** → select `psdojo/tally-hubspot-fastapi` (Railway automatically reads [railway.toml](railway.toml) and [Dockerfile](Dockerfile)).
2. Add `HUBSPOT_ACCESS_TOKEN` and `TALLY_SIGNING_SECRET` under **Variables**.
3. Under **Settings → Networking**, generate a public domain and set your Tally webhook endpoint to `https://<your-domain>.up.railway.app/webhooks/tally`.
4. *(Optional)* Attach a Railway Volume mounted at `/app/data` if you want SQLite deduplication and failed-event storage to persist across redeploys.

*(To add a one-click button later: create a template in Railway from this repo, then embed `[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/new/template/<TEMPLATE_ID>)`.)*

### One-Click Deploy on Render

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/psdojo/tally-hubspot-fastapi)

1. Click **Deploy to Render** above (uses [render.yaml](render.yaml)).
2. Paste your `HUBSPOT_ACCESS_TOKEN` and `TALLY_SIGNING_SECRET` when prompted.
3. Once deployed, copy the generated `https://<your-service>.onrender.com` URL and set your Tally webhook endpoint to `https://<your-service>.onrender.com/webhooks/tally`.

*(Note: Render's free web service tier uses an ephemeral filesystem and spins down on inactivity; for persistent SQLite storage across redeploys, attach a Render Disk at `/app/data` on a paid tier.)*

---

## 12. Testing Instructions

Install dev dependencies and run the mocked test suite (no live Tally or HubSpot credentials required):

```bash
pip install -r requirements-dev.txt
pytest -v
```

---

## 13. Example Webhook Payload

```json
{
  "eventId": "evt_01J...",
  "eventType": "FORM_RESPONSE",
  "createdAt": "2026-12-18T00:00:00.000Z",
  "data": {
    "responseId": "sub_01J...",
    "submissionId": "sub_01J...",
    "formId": "form_123",
    "formName": "Contact Us",
    "fields": [
      { "key": "question_1", "label": "First Name", "type": "INPUT_TEXT", "value": "Ada" },
      { "key": "question_2", "label": "Last Name", "type": "INPUT_TEXT", "value": "Lovelace" },
      { "key": "question_3", "label": "Email", "type": "INPUT_EMAIL", "value": "ada@example.com" },
      { "key": "question_4", "label": "Company", "type": "INPUT_TEXT", "value": "Analytical Engines" },
      { "key": "question_5", "label": "Phone", "type": "INPUT_PHONE_NUMBER", "value": "+15550100" }
    ]
  }
}
```

---

## 14. Field Mapping Configuration

By default, the service maps:

```json
{
  "first name": "firstname",
  "last name": "lastname",
  "email": "email",
  "company": "company",
  "phone": "phone"
}
```

To customize or add HubSpot properties (matching by Tally field `label` or `key`, case-insensitive), set `FIELD_MAPPING` in `.env`:

```env
FIELD_MAPPING={"first name":"firstname","last name":"lastname","email":"email","company":"company","phone":"phone","role":"jobtitle"}
```

---

## 15. Troubleshooting

- **`401 Invalid webhook signature`**: Confirm `TALLY_SIGNING_SECRET` matches Tally's webhook settings and that no proxy modifies the raw request body before it reaches FastAPI.
- **`400 Email is required`**: Ensure your Tally form includes an email field mapped to HubSpot's `email` property.
- **`502 HubSpot authentication error`**: Verify `HUBSPOT_ACCESS_TOKEN` is valid and has `crm.objects.contacts.read` and `crm.objects.contacts.write` scopes.
- **`503 HubSpot rate limit exceeded`**: HubSpot's CRM Search API is limited to 5 requests/second per account. Failed events are saved in SQLite and can be replayed with `python -m app.replay`.

---

## 16. Security Considerations

- Never commit `.env`, access tokens, signing secrets, or `data/*.db` files.
- Keep `TALLY_REQUIRE_SIGNATURE=true` in production.
- Terminate TLS at your reverse proxy or tunnel (Cloudflare Tunnel, Caddy, Nginx) before forwarding to Uvicorn.
- Logs intentionally omit PII; failed payloads are only stored in SQLite when HubSpot sync fails and are cleared upon successful completion.

---

## 17. Known Limitations & Verification Status

### Verified in Live Environment (Original MVP)
- Real Tally form submissions delivered over HTTPS (Cloudflare Quick Tunnel) to FastAPI.
- HubSpot contact creation and email-based contact updates in a HubSpot Developer Test Account.
- End-to-end HTTP `200` webhook acknowledgment on successful sync.

### Verified via Automated Mocked Tests (`pytest` + `httpx.MockTransport`)
- `Tally-Signature` HMAC-SHA256 verification and rejection of invalid signatures.
- Malformed payload and missing-email rejection.
- SQLite `eventId` deduplication and failure persistence.
- HubSpot `401`, `429` (with `Retry-After` retry), and `5xx` error handling.

### Not Yet Live-Tested
- Docker container deployment and `python -m app.replay` against live Tally/HubSpot endpoints.
- High-concurrency load behavior (SQLite is intended for single-instance, low-to-moderate webhook volume).
