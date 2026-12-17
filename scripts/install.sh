#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

# Colors when stdout is a terminal
if [[ -t 1 ]]; then
  BOLD="\033[1m"
  GREEN="\033[0;32m"
  YELLOW="\033[0;33m"
  RED="\033[0;31m"
  RESET="\033[0m"
else
  BOLD="" GREEN="" YELLOW="" RED="" RESET=""
fi

info()  { printf "${GREEN}✓${RESET} %s\n" "$*"; }
warn()  { printf "${YELLOW}!${RESET} %s\n" "$*"; }
error() { printf "${RED}✗${RESET} %s\n" "$*" >&2; }

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    error "Missing required command: $1"
    exit 1
  fi
}

port_in_use() {
  local port="$1"
  if command -v ss >/dev/null 2>&1; then
    ss -tuln 2>/dev/null | grep -qE "[:.]${port}[[:space:]]"
  else
    return 1
  fi
}

printf "${BOLD}=== Tally -> HubSpot VPS Installer ===${RESET}\n\n"

# 1. Pre-flight checks
require_cmd docker
require_cmd curl
if ! docker compose version >/dev/null 2>&1; then
  error "Docker Compose v2 is required ('docker compose version' failed)."
  exit 1
fi
info "Docker and Docker Compose v2 detected"

# 2. Deployment mode
printf "\n${BOLD}1) HTTPS & Exposure${RESET}\n"
printf "  1) Built-in HTTPS with Caddy (own domain / DuckDNS)\n"
printf "  2) Cloudflare Named Tunnel (permanent URL via TUNNEL_TOKEN)\n"
printf "  3) Cloudflare Quick Tunnel (zero-domain temporary URL for testing)\n"
printf "  4) Existing reverse proxy (exposes port 8000)\n"
read -rp "Choose [1]: " DEPLOY_MODE
DEPLOY_MODE="${DEPLOY_MODE:-1}"

DOMAIN=""
TUNNEL_TOKEN=""
TUNNEL_HOST=""

case "$DEPLOY_MODE" in
  1)
    while true; do
      read -rp "Public domain for webhooks (e.g. hooks.example.com): " DOMAIN
      DOMAIN="$(printf '%s' "$DOMAIN" | tr -d '[:space:]')"
      if [[ -n "$DOMAIN" && "$DOMAIN" == *.* ]]; then
        break
      fi
      warn "Please enter a valid domain name (e.g. hooks.example.com)."
    done
    for p in 80 443; do
      if port_in_use "$p"; then
        warn "Port $p appears to be in use. Caddy needs ports 80 and 443 for automatic TLS."
      fi
    done
    ;;
  2)
    read -rp "Configured Cloudflare Tunnel hostname (optional, e.g. hooks.example.com): " TUNNEL_HOST
    TUNNEL_HOST="$(printf '%s' "$TUNNEL_HOST" | tr -d '[:space:]')"
    ;;
  3)
    info "Using automated Cloudflare Quick Tunnel (no domain required)"
    ;;
  4)
    if port_in_use 8000; then
      warn "Port 8000 appears to be in use."
    fi
    ;;
  *)
    error "Invalid selection: $DEPLOY_MODE"
    exit 1
    ;;
esac

# 3. Environment configuration (.env)
WRITE_ENV=true
if [[ -f .env ]]; then
  printf "\n"
  read -rp "Existing .env found. Keep it as-is? [Y/n]: " KEEP_ENV
  KEEP_ENV="${KEEP_ENV:-Y}"
  if [[ "$KEEP_ENV" =~ ^[Yy]$ ]]; then
    WRITE_ENV=false
    info "Keeping existing .env"
  else
    BACKUP_PATH=".env.bak.$(date +%Y%m%d%H%M%S)"
    cp .env "$BACKUP_PATH"
    chmod 600 "$BACKUP_PATH"
    info "Backed up existing .env to $BACKUP_PATH"
  fi
fi

if [[ "$WRITE_ENV" == true ]]; then
  printf "\n${BOLD}2) HubSpot Credentials${RESET}\n"
  while true; do
    read -rsp "HubSpot Private App Token (pat-...): " HUBSPOT_TOKEN
    printf "\n"
    if [[ -z "$HUBSPOT_TOKEN" ]]; then
      warn "HubSpot token cannot be empty."
      continue
    fi
    if curl -fsS -H "Authorization: Bearer ${HUBSPOT_TOKEN}" \
      "https://api.hubapi.com/crm/v3/objects/contacts?limit=1" >/dev/null 2>&1; then
      info "HubSpot token verified"
      break
    else
      warn "Could not verify token against HubSpot API."
      read -rp "Continue with this token anyway? [y/N]: " FORCE_TOKEN
      if [[ "${FORCE_TOKEN:-N}" =~ ^[Yy]$ ]]; then
        break
      fi
    fi
  done

  printf "\n${BOLD}3) Tally Webhook Security${RESET}\n"
  read -rp "Enforce Tally webhook signature verification? [Y/n]: " REQ_SIG
  REQ_SIG="${REQ_SIG:-Y}"
  if [[ "$REQ_SIG" =~ ^[Yy]$ ]]; then
    TALLY_REQUIRE_SIGNATURE="true"
    while true; do
      read -rsp "Tally Signing Secret: " TALLY_SECRET
      printf "\n"
      if [[ -n "$TALLY_SECRET" ]]; then
        break
      fi
      warn "Tally signing secret cannot be empty when signature verification is enabled."
    done
  else
    TALLY_REQUIRE_SIGNATURE="false"
    TALLY_SECRET=""
    warn "Signature verification disabled (not recommended for production)."
  fi

  if [[ "$DEPLOY_MODE" == "2" ]]; then
    printf "\n${BOLD}4) Cloudflare Tunnel Token${RESET}\n"
    while true; do
      read -rsp "Cloudflare Tunnel Token: " TUNNEL_TOKEN
      printf "\n"
      if [[ -n "$TUNNEL_TOKEN" ]]; then
        break
      fi
      warn "Cloudflare Tunnel Token cannot be empty."
    done
  fi

  umask 077
  cat > .env <<EOF
HUBSPOT_ACCESS_TOKEN=${HUBSPOT_TOKEN}
HUBSPOT_BASE_URL=https://api.hubapi.com
TALLY_SIGNING_SECRET=${TALLY_SECRET}
TALLY_REQUIRE_SIGNATURE=${TALLY_REQUIRE_SIGNATURE}
DATABASE_PATH=data/events.db
HUBSPOT_TIMEOUT_SECONDS=4.0
HUBSPOT_MAX_RETRIES=2
HUBSPOT_RETRY_BASE_DELAY=0.5
LOG_LEVEL=INFO
EOF
  if [[ -n "$TUNNEL_TOKEN" ]]; then
    printf "CLOUDFLARE_TUNNEL_TOKEN=%s\n" "$TUNNEL_TOKEN" >> .env
  fi
  chmod 600 .env
  info "Wrote .env (permissions 600)"
elif [[ "$DEPLOY_MODE" == "2" ]] && ! grep -qE '^CLOUDFLARE_TUNNEL_TOKEN=.+' .env; then
  printf "\n${BOLD}Cloudflare Tunnel Token${RESET}\n"
  while true; do
    read -rsp "Cloudflare Tunnel Token: " TUNNEL_TOKEN
    printf "\n"
    if [[ -n "$TUNNEL_TOKEN" ]]; then
      break
    fi
    warn "Cloudflare Tunnel Token cannot be empty."
  done
  printf "CLOUDFLARE_TUNNEL_TOKEN=%s\n" "$TUNNEL_TOKEN" >> .env
  info "Added CLOUDFLARE_TUNNEL_TOKEN to .env"
fi

# 4. Data directory for SQLite idempotency store
mkdir -p data
if [[ "$(id -u)" -eq 0 ]]; then
  chown -R 1000:1000 data
fi

# 5. Build and start Compose stack
printf "\n${BOLD}Building & Starting Containers${RESET}\n"
COMPOSE_ARGS=(-f compose.yml)
case "$DEPLOY_MODE" in
  1)
    cat > Caddyfile <<EOF
${DOMAIN} {
    reverse_proxy tally-hubspot:8000
}
EOF
    info "Wrote Caddyfile for ${DOMAIN}"
    COMPOSE_ARGS+=(-f compose.vps.yml)
    ;;
  2)
    COMPOSE_ARGS+=(-f compose.tunnel.yml)
    ;;
  3)
    COMPOSE_ARGS+=(-f compose.quicktunnel.yml)
    ;;
esac

docker compose "${COMPOSE_ARGS[@]}" up -d --build

# 6. Wait for /health
printf "Waiting for service health"
HEALTHY=false
for _ in {1..20}; do
  if curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1; then
    HEALTHY=true
    break
  fi
  printf "."
  sleep 2
done
printf "\n"

if [[ "$HEALTHY" != true ]]; then
  error "Service did not pass /health in time. Recent logs:"
  docker compose "${COMPOSE_ARGS[@]}" logs --tail=50
  exit 1
fi
info "Service is healthy (/health -> 200 OK)"

# 7. Resolve webhook URL
COMPOSE_CMD="docker compose ${COMPOSE_ARGS[*]}"
case "$DEPLOY_MODE" in
  1)
    WEBHOOK_URL="https://${DOMAIN}/webhooks/tally"
    ;;
  2)
    if [[ -n "$TUNNEL_HOST" ]]; then
      WEBHOOK_URL="https://${TUNNEL_HOST}/webhooks/tally"
    else
      WEBHOOK_URL="https://<your-tunnel-hostname>/webhooks/tally"
    fi
    ;;
  3)
    printf "Waiting for Cloudflare Quick Tunnel URL"
    QUICK_URL=""
    for _ in {1..15}; do
      QUICK_URL="$(docker compose "${COMPOSE_ARGS[@]}" logs cloudflared 2>&1 \
        | grep -oE 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' | head -n1 || true)"
      if [[ -n "$QUICK_URL" ]]; then
        break
      fi
      printf "."
      sleep 2
    done
    printf "\n"
    if [[ -n "$QUICK_URL" ]]; then
      WEBHOOK_URL="${QUICK_URL}/webhooks/tally"
    else
      warn "Could not detect Quick Tunnel URL yet. Check: ${COMPOSE_CMD} logs cloudflared"
      WEBHOOK_URL="https://<check-cloudflared-logs>/webhooks/tally"
    fi
    ;;
  4)
    WEBHOOK_URL="http://<your-vps-ip>:8000/webhooks/tally"
    ;;
esac

printf "\n${BOLD}=== Ready for Tally ===${RESET}\n"
printf "1. Open your Tally form -> Integrations -> Webhooks\n"
printf "2. Set Endpoint URL to:\n     ${BOLD}%s${RESET}\n" "$WEBHOOK_URL"
printf "3. Submit a test form and verify the contact in HubSpot.\n\n"
printf "Useful commands:\n"
printf "  Logs:    %s logs -f\n" "$COMPOSE_CMD"
printf "  Status:  %s ps\n" "$COMPOSE_CMD"
printf "  Stop:    %s down\n" "$COMPOSE_CMD"
