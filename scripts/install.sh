#!/usr/bin/env bash
# One-line VPS installer:
#   curl -fsSL https://raw.githubusercontent.com/psdojo/tally-hubspot-fastapi/main/scripts/install.sh | sudo bash
#
# Environment overrides for non-interactive installs:
#   DOMAIN, HUBSPOT_ACCESS_TOKEN, TALLY_SIGNING_SECRET
# Optional: INSTALL_DIR (default /opt/tally-hubspot), REPO_SLUG, REPO_REF
set -euo pipefail

REPO_SLUG="${REPO_SLUG:-psdojo/tally-hubspot-fastapi}"
REPO_REF="${REPO_REF:-main}"
REPO_TARBALL_URL="${REPO_TARBALL_URL:-https://github.com/${REPO_SLUG}/archive/refs/heads/${REPO_REF}.tar.gz}"

fail() {
	printf "ERROR: %s\n" "$*" >&2
	exit 1
}

if [[ ${EUID:-$(id -u)} -eq 0 ]]; then
	SUDO=""
elif command -v sudo >/dev/null 2>&1; then
	SUDO="sudo"
else
	fail "Run as root or install sudo."
fi

as_root() {
	if [[ -n "$SUDO" ]]; then
		"$SUDO" "$@"
	else
		"$@"
	fi
}

has_tty() {
	( : </dev/tty ) 2>/dev/null
}

env_value() {
	local key="$1" source="$2"
	[[ -f "$source" ]] || return 0
	as_root cat "$source" | sed -n "s/^${key}=//p" | tail -n 1 | tr -d '\r'
}

command -v curl >/dev/null 2>&1 || fail "curl is not installed"

printf "=== Tally -> HubSpot Setup ===\n\n"
printf "Prerequisite: your domain's DNS A record points to this server, and ports 80/443 are open.\n\n"

# When piped from curl, download the repo into INSTALL_DIR. When run from a
# cloned checkout, use the checkout directly.
SCRIPT_PATH="${BASH_SOURCE[0]:-}"
LOCAL_ROOT=""
if [[ -n "$SCRIPT_PATH" && -f "$SCRIPT_PATH" ]]; then
	SCRIPT_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd)"
	CANDIDATE_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
	if [[ -f "$CANDIDATE_ROOT/app/main.py" && -f "$CANDIDATE_ROOT/compose.yml" ]]; then
		LOCAL_ROOT="$CANDIDATE_ROOT"
	fi
fi

TMP_DIR=""
cleanup() {
	if [[ -n "$TMP_DIR" ]]; then
		rm -rf "$TMP_DIR"
	fi
}
trap cleanup EXIT

if [[ -n "$LOCAL_ROOT" ]]; then
	INSTALL_DIR="${INSTALL_DIR:-$LOCAL_ROOT}"
	cd "$INSTALL_DIR"
else
	command -v tar >/dev/null 2>&1 || fail "tar is not installed"
	INSTALL_DIR="${INSTALL_DIR:-/opt/tally-hubspot}"
	TMP_DIR="$(mktemp -d)"
	printf "Downloading application from %s...\n" "$REPO_TARBALL_URL"
	curl -fsSL "$REPO_TARBALL_URL" -o "$TMP_DIR/repo.tar.gz" ||
		fail "Could not download repository archive: $REPO_TARBALL_URL"
	tar -xzf "$TMP_DIR/repo.tar.gz" -C "$TMP_DIR"
	SOURCE_DIR="$(find "$TMP_DIR" -mindepth 1 -maxdepth 1 -type d -print -quit)"
	[[ -n "$SOURCE_DIR" && -f "$SOURCE_DIR/app/main.py" ]] ||
		fail "Downloaded archive does not contain the application"
	as_root mkdir -p "$INSTALL_DIR"
	as_root cp -a "$SOURCE_DIR/." "$INSTALL_DIR/"
	cd "$INSTALL_DIR"
fi

if ! command -v docker >/dev/null 2>&1; then
	printf "Docker not found. Installing Docker...\n"
	if ! curl -fsSL https://get.docker.com | as_root sh; then
		fail "Docker installation failed. Install Docker and Compose v2 manually, then rerun."
	fi
	if command -v systemctl >/dev/null 2>&1; then
		as_root systemctl enable --now docker >/dev/null 2>&1 || true
	fi
fi
as_root docker compose version >/dev/null 2>&1 ||
	fail "Docker Compose v2 is required. Install the docker-compose-plugin and rerun."

# The container runs as uid 1000 and must be able to write the SQLite database.
as_root mkdir -p data
as_root chown -R 1000:1000 data

EXISTING_DOMAIN="$(as_root awk 'NR==1 {print $1}' Caddyfile 2>/dev/null || true)"
DOMAIN="${DOMAIN:-}"
while true; do
	if [[ -z "$DOMAIN" ]]; then
		if has_tty; then
			read -rp "Public domain [${EXISTING_DOMAIN}]: " DOMAIN </dev/tty
		elif [[ -n "$EXISTING_DOMAIN" ]]; then
			DOMAIN="$EXISTING_DOMAIN"
		else
			fail "DOMAIN is required in non-interactive mode (set DOMAIN=example.com)."
		fi
	fi
	DOMAIN="${DOMAIN:-$EXISTING_DOMAIN}"
	DOMAIN="${DOMAIN// /}"
	if [[ "$DOMAIN" =~ ^[A-Za-z0-9.-]+$ && "$DOMAIN" == *.* ]]; then
		break
	fi
	if ! has_tty; then
		fail "Invalid DOMAIN: $DOMAIN"
	fi
	DOMAIN=""
	printf "Enter a valid domain name.\n"
done

HUBSPOT_TOKEN="${HUBSPOT_ACCESS_TOKEN:-$(env_value HUBSPOT_ACCESS_TOKEN .env)}"
VERIFY_HUBSPOT_TOKEN=false
if [[ -z "$HUBSPOT_TOKEN" ]]; then
	has_tty || fail "HUBSPOT_ACCESS_TOKEN is required in non-interactive mode."
	while true; do
		read -rsp "HubSpot Private App Token (pat-...): " HUBSPOT_TOKEN </dev/tty
		printf "\n"
		[[ -n "$HUBSPOT_TOKEN" ]] && break
		printf "Token cannot be empty.\n"
	done
	VERIFY_HUBSPOT_TOKEN=true
fi
if [[ "$VERIFY_HUBSPOT_TOKEN" == true ]]; then
	if ! curl -fsS -H "Authorization: Bearer ${HUBSPOT_TOKEN}" \
		"https://api.hubapi.com/crm/v3/objects/contacts?limit=1" >/dev/null 2>&1; then
		has_tty || fail "Could not verify HubSpot token."
		read -rp "Could not verify HubSpot token. Continue anyway? [y/N]: " FORCE </dev/tty
		[[ "${FORCE:-N}" =~ ^[Yy]$ ]] || fail "Aborted"
	fi
fi

TALLY_SECRET="${TALLY_SIGNING_SECRET:-$(env_value TALLY_SIGNING_SECRET .env)}"
if [[ -z "$TALLY_SECRET" ]]; then
	has_tty || fail "TALLY_SIGNING_SECRET is required in non-interactive mode."
	while true; do
		read -rsp "Tally Signing Secret: " TALLY_SECRET </dev/tty
		printf "\n"
		[[ -n "$TALLY_SECRET" ]] && break
		printf "Signing secret cannot be empty.\n"
	done
fi

as_root tee .env >/dev/null <<EOF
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
COMPOSE_PROFILES=production
EOF
as_root chmod 600 .env

as_root tee Caddyfile >/dev/null <<EOF
${DOMAIN} {
    reverse_proxy tally-hubspot:8000
}
EOF

as_root docker compose --profile production up -d --build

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
	as_root docker compose --profile production logs --tail=50
	fail "Service did not become ready"
fi

printf "\nReady. Tally webhook URL:\n\n  https://%s/webhooks/tally\n\n" "$DOMAIN"
