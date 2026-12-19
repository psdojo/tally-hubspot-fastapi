#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

fail() { printf "ERROR: %s\n" "$*" >&2; exit 1; }

env_value() {
  local key="$1" source="$2"
  [[ -f "$source" ]] || return 0
  sed -n "s/^${key}=//p" "$source" | tail -n 1 | tr -d '\r'
}

command -v docker >/dev/null 2>&1 || fail "docker is not installed"
command -v curl >/dev/null 2>&1 || fail "curl is not installed"
docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 is required"

printf "=== Tally -> HubSpot Setup ===\n\n"
printf "Prerequisite: your domain's DNS A record points to this server, and ports 80/443 are open.\n\n"

EXISTING_DOMAIN="$(awk 'NR==1 {print $1}' Caddyfile 2>/dev/null || true)"
while [[ -z "${DOMAIN:-}" ]]; do
  read -rp "Public domain [${EXISTING_DOMAIN}]: " DOMAIN
  DOMAIN="${DOMAIN:-$EXISTING_DOMAIN}"
  DOMAIN="${DOMAIN// /}"
  [[ "$DOMAIN" == *.* ]] || { DOMAIN=""; printf "Enter a valid domain name.\n"; }
done

HUBSPOT_TOKEN="${HUBSPOT_ACCESS_TOKEN:-$(env_value HUBSPOT_ACCESS_TOKEN .env)}"
if [[ -z "$HUBSPOT_TOKEN" ]]; then
  while true; do
    read -rsp "HubSpot Private App Token (pat-...): " HUBSPOT_TOKEN
    printf "\n"
    [[ -n "$HUBSPOT_TOKEN" ]] && break
    printf "Token cannot be empty.\n"
  done
  if ! curl -fsS -H "Authorization: Bearer ${HUBSPOT_TOKEN}" \
    "https://api.hubapi.com/crm/v3/objects/contacts?limit=1" >/dev/null 2>&1; then
    read -rp "Could not verify HubSpot token. Continue anyway? [y/N]: " FORCE
    [[ "${FORCE:-N}" =~ ^[Yy]$ ]] || fail "Aborted"
  fi
fi

TALLY_SECRET="${TALLY_SIGNING_SECRET:-$(env_value TALLY_SIGNING_SECRET .env)}"
if [[ -z "$TALLY_SECRET" ]]; then
  while true; do
    read -rsp "Tally Signing Secret: " TALLY_SECRET
    printf "\n"
    [[ -n "$TALLY_SECRET" ]] && break
    printf "Signing secret cannot be empty.\n"
  done
fi

umask 077
cat > .env <<EOF
HUBSPOT_ACCESS_TOKEN=${HUBSPOT_TOKEN}
HUBSPOT_BASE_URL=https://api.hubapi.com
TALLY_SIGNING_SECRET=${TALLY_SECRET}
TALLY_REQUIRE_SIGNATURE=true
DATABASE_PATH=data/events.db
HUBSPOT_TIMEOUT_SECONDS=4.0
HUBSPOT_MAX_RETRIES=2
HUBSPOT_RETRY_BASE_DELAY=0.5
WEBHOOK_TIMEOUT_SECONDS=8.0
LOG_LEVEL=INFO
EOF
chmod 600 .env

cat > Caddyfile <<EOF
${DOMAIN} {
    reverse_proxy tally-hubspot:8000
}
EOF

docker compose -f compose.yml -f compose.vps.yml up -d --build

printf "Waiting for service"
READY=false
for _ in {1..30}; do
  if curl -fsS http://127.0.0.1:8000/ready >/dev/null 2>&1; then
    READY=true
    break
  fi
  printf "."
  sleep 2
done
printf "\n"

if [[ "$READY" != true ]]; then
  docker compose -f compose.yml -f compose.vps.yml logs --tail=50
  fail "Service did not become ready"
fi

printf "\nReady. Tally webhook URL:\n\n  https://%s/webhooks/tally\n\n" "$DOMAIN"
