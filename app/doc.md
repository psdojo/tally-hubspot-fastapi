# Tally → HubSpot Integration (FastAPI)

[![CI](https://github.com/psdojo/tally-hubspot-fastapi/actions/workflows/ci.yml/badge.svg)](https://github.com/psdojo/tally-hubspot-fastapi/actions/workflows/ci.yml)

A clean, self-hostable **Tally.so → HubSpot** integration built with Python and FastAPI. It receives Tally `FORM_RESPONSE` webhooks and creates or updates HubSpot CRM contacts without Zapier, Make, or another automation platform.

The service supports **multiple Tally forms** in one deployment. Out of the box every form uses the built-in Lead Generation template; each form can optionally override field mapping, required fields, and static HubSpot properties via `FORM_CONFIGS` keyed by `formId`.

---

## 1. Overview

Teams use [Tally.so](https://tally.so) for lead capture, onboarding, and support forms. This service:

- Verifies incoming Tally webhooks with HMAC-SHA256 signatures.
- Routes each submission to a per-form configuration using `data.formId`.
- Maps Tally field labels or keys to HubSpot contact properties.
- Validates per-form required fields before calling HubSpot.
- Searches HubSpot by email, then updates the existing contact or creates a new one.
- Deduplicates repeated webhook deliveries and records failed attempts for inspection.

---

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

---

## 3. Design decisions

- **Default Lead Generation template.** Every valid `FORM_RESPONSE` is synced with `LEAD_GEN_TEMPLATE`, so setup needs only HubSpot and Tally credentials. No `formId` configuration or code edit is required.
- **Optional per-form overrides.** `FORM_CONFIGS` in `app/tally.py` can override the default for a specific `formId` when you add another template later.
- **Per-form required fields.** A lead-generation form can require `company` while a simple contact form only requires `email`.
- **Synchronous with a hard deadline.** A single `WEBHOOK_TIMEOUT_SECONDS` budget (default `8.0`) caps the whole HubSpot upsert, so retries can never push the response past Tally's 10-second window.
- **Idempotent by `eventId`.** Duplicate deliveries return the original result without calling HubSpot again.
- **No replay CLI.** Failed events are recorded for inspection, but raw payloads are not stored. Tally's retries are the recovery path; a replay CLI would duplicate PII and add operational complexity.
- **Non-destructive updates.** Only mapped, non-empty fields are sent to HubSpot, so existing CRM data is not overwritten with blanks.
- **PII-minimal storage and logs.** Logs omit customer values. The SQLite store keeps event IDs, status, attempt counts, and error messages only.

---

## 4. Features

- **Multi-form routing** by Tally `formId`, with independent mappings, required fields, and static properties.
- **Webhook signature verification** using `Tally-Signature` (HMAC-SHA256, Base64) over raw request bytes.
- **Safe field normalization** for text, email, phone, numbers, booleans, and option-based fields (`CHECKBOXES`, `MULTIPLE_CHOICE`, `DROPDOWN`).
- **HubSpot CRM v3 upsert** by email: update existing contacts or create new ones.
- **Bounded retries** for `429` rate limits (respecting `Retry-After`), `5xx`, and network errors.
- **Hard total deadline** so the webhook stays within Tally's response window.
- **SQLite idempotency** and failed-event tracking with WAL mode.
- **Health and readiness probes** at `/health` and `/ready`.
- **Structured JSON logs** that exclude names, emails, phone numbers, and raw payloads.

---

## 5. Prerequisites

- Python 3.12+ (3.13 is used by the Docker image), or Docker / Docker Compose.
- A [Tally.so](https://tally.so) account with a published form.
- A [HubSpot](https://developers.hubspot.com) account or Developer Test Account with a Private App / Service Key that has:
  - `crm.objects.contacts.read`
  - `crm.objects.contacts.write`
- A public HTTPS endpoint for local testing (Cloudflare Tunnel, ngrok, or a reverse proxy).

---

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

---

## 7. Tally form setup

1. Create or open a form in Tally.
2. Add an **Email** field. Email is always required because HubSpot contact upserts are matched by email.
3. Add any other fields you want to sync (for the lead-generation example: First Name, Last Name, Company, Phone).
4. Publish the form.

### Tally webhook configuration

1. In your Tally form, open **Integrations → Webhooks**.
2. Set the **Endpoint URL** to `https://<your-domain>/webhooks/tally`.
3. Enable **Signing secret** and copy the generated secret into `TALLY_SIGNING_SECRET`.
4. Save and submit a test response.

Reference: [Tally Webhooks Documentation](https://tally.so/help/webhooks)

---

## 8. HubSpot setup

1. Sign in to your HubSpot Developer account and create a **Developer Test Account** for safe testing.
2. In your portal, create a Private App / Service Key with the contact read and write scopes listed above.
3. Copy the access token (`pat-...`) into `HUBSPOT_ACCESS_TOKEN`.
4. Confirm the HubSpot contact properties you map to already exist. The default lead-generation properties (`firstname`, `lastname`, `email`, `company`, `phone`) are standard.

Reference: [HubSpot CRM Contacts v3 Guide](https://developers.hubspot.com/docs/api-reference/crm-contacts-v3/guide)

---

## 9. Lead Generation template and per-form configuration

The service ships with one active template: **Lead Generation** (`LEAD_GEN_TEMPLATE` in [`app/tally.py`](app/tally.py)). Every valid webhook, regardless of `formId`, is synced with it by default:

- maps `First Name`, `Last Name`, `Email`, `Company`, `Phone`, `Message` to HubSpot contact properties
- requires `email`
- sets `lifecyclestage` to `lead`
- allows any extra fields to be ignored

Setup requires only `HUBSPOT_ACCESS_TOKEN` and `TALLY_SIGNING_SECRET`; no `formId` or code edit is needed.

### Adding another form or overriding a mapping

`FORM_CONFIGS` is an optional per-`formId` registry for future templates. An explicit entry overrides the default template for that form:

```python
from app.tally import FormConfig

FORM_CONFIGS = {
    "YOUR_TALLY_FORM_ID": FormConfig(
        name="Support Request",
        field_mapping={
            "Email": "email",
            "Full Name": "firstname",
            "Company": "company",
            "Message": "message",
        },
        required_fields=("email", "company"),
        static_properties={"lifecyclestage": "lead"},
    ),
}
```

Each `FormConfig` defines:

- `name`: a human-readable label used in logs.
- `field_mapping`: Tally field `label` or `key` → HubSpot contact property. Matching is case-insensitive.
- `required_fields`: HubSpot property names that must be present after mapping. `email` is always required automatically.
- `static_properties` (optional): HubSpot properties always sent with every upsert, such as lifecycle stage. Mapped form values take precedence.

> `FIELD_MAPPING` from earlier versions is no longer read. Move that mapping into a `FormConfig` keyed by `data.formId`.

---

## 10. Lead Generation walkthrough

This is the end-to-end path for a typical lead-capture form.

1. **Create the Tally form** with these fields:
   - First Name (short text)
   - Last Name (short text)
   - Email (email, required)
   - Company (short text)
   - Phone (phone)
2. **Create the HubSpot private app** with `crm.objects.contacts.read` and `crm.objects.contacts.write`.
3. **Configure the service** in `.env`:
   ```env
   HUBSPOT_ACCESS_TOKEN=pat-...
   TALLY_SIGNING_SECRET=...
   TALLY_REQUIRE_SIGNATURE=true
   ```
4. **No `formId` step.** The webhook payload already includes `formId`, and every form uses the built-in Lead Generation template by default.
5. **Start the service** and confirm `/ready` returns `200`.
6. **Add the webhook** in Tally with the signing secret enabled.
7. **Submit a test response** and verify:
   - The service returns `200`.
   - A contact appears in HubSpot with the mapped properties and `lifecyclestage=lead`.
   - Submitting the same response again does not create a duplicate contact.
8. **Check failure handling**: temporarily use an invalid HubSpot token. The service should return `502`, record the failed event, and accept a later retry after the token is fixed.

---

## 11. Environment variables

Copy `.env.example` to `.env` and configure:

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `HUBSPOT_ACCESS_TOKEN` | Yes | `""` | HubSpot Private App / Service Key token |
| `HUBSPOT_BASE_URL` | No | `https://api.hubapi.com` | HubSpot API base URL |
| `TALLY_SIGNING_SECRET` | Yes when signatures are required | `""` | Tally webhook signing secret |
| `TALLY_REQUIRE_SIGNATURE` | No | `true` | Enforce `Tally-Signature` verification |
| `DATABASE_PATH` | No | `data/events.db` | SQLite path for idempotency and failure tracking |
| `HUBSPOT_TIMEOUT_SECONDS` | No | `4.0` | Per-request timeout for HubSpot HTTP calls |
| `HUBSPOT_MAX_RETRIES` | No | `2` | Max retries per request on `429` / `5xx` / network errors |
| `HUBSPOT_RETRY_BASE_DELAY` | No | `0.5` | Base backoff delay in seconds |
| `WEBHOOK_TIMEOUT_SECONDS` | No | `8.0` | Hard budget for the whole HubSpot upsert; keep below Tally's 10s timeout |
| `LOG_LEVEL` | No | `INFO` | Logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |

Form mappings and required fields are configured in `app/tally.py`; the built-in Lead Generation template is active by default.

---

## 12. Health and readiness

| Endpoint | Purpose | Behavior |
| --- | --- | --- |
| `GET /health` | Liveness | Always returns `{"status": "ok"}` when the process is up. |
| `GET /ready` | Readiness | Returns `200 {"status": "ready"}` only when the HubSpot token, required Tally secret, a usable form template, and SQLite store are usable. Otherwise returns `503` with the failed check names. |

Docker Compose, Railway, and Render use `/ready` so a deployment with missing credentials is marked unhealthy instead of silently accepting webhooks.

---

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

---

## 14. Testing and CI

Install dev dependencies and run the mocked test suite (no live Tally or HubSpot credentials required):

```bash
pip install -r requirements-dev.txt
pytest -v
```

The suite covers:

- Signature verification and malformed payload rejection.
- Multi-form routing, unknown/missing `formId` rejection, and per-form required fields.
- Duplicate and concurrent deliveries.
- HubSpot `401`, `400`, `429` (with `Retry-After`), `5xx`, and network-error handling.
- Hard webhook timeout behavior.
- SQLite idempotency, failure persistence, and retry-after-failure.
- Readiness checks.

GitHub Actions runs the suite on Python 3.12 and 3.13, validates the Compose configuration, and builds the Docker image. See [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

---

## 15. Example webhook payload

```json
{
  "eventId": "evt_01J...",
  "eventType": "FORM_RESPONSE",
  "createdAt": "2026-12-18T00:00:00.000Z",
  "data": {
    "responseId": "sub_01J...",
    "submissionId": "sub_01J...",
    "formId": "form_123",
    "formName": "Lead Generation",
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

## 16. Troubleshooting

- **`404 Unknown form configuration`**: Only happens when `create_app(default_form_config=None)` is used explicitly; the default app always falls back to the Lead Generation template. The rejection log includes `form_id`.
- **`400 Email is required`**: The form is missing an email field or the email field is not mapped to HubSpot's `email` property.
- **`400 Missing required field: <name>`**: The form's `required_fields` includes a HubSpot property that was not present after mapping. Check the field mapping and the Tally form.
- **`401 Invalid webhook signature`**: Confirm `TALLY_SIGNING_SECRET` matches Tally's webhook settings and that no proxy modifies the raw request body before FastAPI reads it.
- **`502 HubSpot authentication error`**: Verify `HUBSPOT_ACCESS_TOKEN` is valid and has `crm.objects.contacts.read` and `crm.objects.contacts.write` scopes.
- **`502 HubSpot upstream error`**: HubSpot returned a non-retryable client error or persistent `5xx`. Check the structured log's `status_code`.
- **`503 HubSpot rate limit exceeded`**: HubSpot's CRM Search API is limited to 5 requests/second per account. Tally retries failed deliveries according to its webhook policy; failed events are recorded in SQLite for inspection.
- **`504 HubSpot request timed out`**: The hard `WEBHOOK_TIMEOUT_SECONDS` budget was exhausted. Tally retries the delivery. Consider increasing the budget only if it stays below Tally's 10-second timeout.
- **`503` from `/ready`**: The response names the failed check (`hubspot_access_token`, `tally_signing_secret`, `form_configs`, or `event_store`). Fix the corresponding configuration or storage path.
- **Duplicate contacts**: Contacts are matched by email. Two different emails for the same person will create two contacts; deduplicate in HubSpot if needed.

### Inspecting failed events

Failed events are recorded in SQLite with the event ID, submission ID, error message, and attempt count. Raw payloads are not stored. Use `EventStore.list_failed_events()` or query the `webhook_events` table directly:

```sql
SELECT event_id, submission_id, error_message, attempts, updated_at
FROM webhook_events
WHERE status = 'failed'
ORDER BY updated_at ASC;
```

There is no replay CLI by design. Tally retries failed deliveries automatically; once the underlying issue is fixed, the next retry can reclaim the failed event.

---

## 17. Security considerations

- Never commit `.env`, access tokens, signing secrets, or `data/*.db` files.
- Keep `TALLY_REQUIRE_SIGNATURE=true` in production.
- Terminate TLS at your reverse proxy or tunnel (Cloudflare Tunnel, Caddy, Nginx) before forwarding to Uvicorn.
- Logs intentionally omit PII.
- Failed events store only the event ID, submission ID, error message, and attempt count. Raw request bodies are never persisted.
- Databases created by older versions that stored raw payloads are cleaned automatically on startup.

---

## 18. Known limitations and verification status

### Known limitations

- **Static configuration.** The default Lead Generation template needs no configuration. Adding or changing another template requires editing `app/tally.py` and redeploying.
- **Single-instance SQLite.** The store is intended for one instance with low-to-moderate webhook volume. Horizontal scaling requires a shared database or queue.
- **Synchronous processing.** The webhook waits for HubSpot so it can return an accurate status. The `WEBHOOK_TIMEOUT_SECONDS` budget keeps it within Tally's window, but HubSpot latency directly affects response time.
- **No replay CLI.** Tally's retries are the recovery path. If you need durable replay or background workers, add a queue such as Redis/Celery rather than storing raw payloads in SQLite.
- **Email-based matching only.** Contacts with different emails are not merged.
- **No custom property creation.** Mapped HubSpot properties must already exist in the portal.
- **Private app token only.** OAuth installation flows are not implemented.
- **Tally retry semantics.** Tally retries failed deliveries according to its webhook policy. Unknown forms and validation failures may therefore produce repeated delivery attempts until the configuration is fixed.

### Verified via automated mocked tests (`pytest` + `httpx.MockTransport`)

- `Tally-Signature` HMAC-SHA256 verification and rejection of invalid signatures.
- Malformed payload and unsupported event-type rejection.
- Multi-form routing, unknown/missing `formId` rejection, and per-form required fields.
- SQLite `eventId` deduplication, concurrent claims, and failure persistence.
- HubSpot `401`, `400`, `429` (with `Retry-After`), `5xx`, and network-error handling.
- Hard webhook timeout behavior and retry-after-failure.
- `/health` and `/ready` behavior.

### Not yet live-tested in this repository

- Live Tally and HubSpot endpoints with real credentials.
- High-concurrency load behavior.
- Multi-instance deployment with a shared store.

---

## 19. Project structure

```text
app/
  __init__.py
  hubspot.py             HubSpot contact upsert with retries
  main.py                FastAPI app, webhook pipeline, health/readiness
  storage.py             SQLite idempotency and failure tracking
  tally.py               Payloads, field mapping, form templates and registry
  utils.py               Settings, HMAC verification, JSON log formatter
tests/
  test_config.py         Settings validation and loading
  test_forms.py          Form template and registry validation
  test_hubspot.py        HubSpot client behavior
  test_storage.py        SQLite store behavior
  test_tally.py          Payload, mapping, and HMAC tests
  test_webhook.py        End-to-end webhook tests
.github/workflows/ci.yml  Tests, Compose validation, Docker build
Dockerfile
compose*.yml
railway.toml
render.yaml
scripts/install.sh
```

---

## 20. Upgrading from the single-form version

Earlier versions used a global `FIELD_MAPPING` environment variable and ignored `data.formId`. To upgrade:

1. Remove `FIELD_MAPPING` from `.env` (it is no longer read).
2. Find your Tally form's `data.formId`.
3. Add a `FormConfig` entry in `app/tally.py` with the old mapping.
4. Set any per-form `required_fields` (email is always required).
5. Redeploy and confirm `/ready` returns `200`.
6. Submit a test response and verify the contact in HubSpot.

Existing SQLite databases are upgraded in place. Any raw payloads left by older versions are cleared on startup.
