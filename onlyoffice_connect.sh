#!/bin/bash

# OnlyOffice Connection Monitor & Auto-Reconnect Script
# This script checks and maintains the connection between Nextcloud and OnlyOffice Document Server

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR" || exit 1

set -a
# shellcheck source=/dev/null
source ./nextcloud.env
set +a

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Log function
log() {
    echo -e "${GREEN}[$(date +'%Y-%m-%d %H:%M:%S')]${NC} $1"
}

error() {
    echo -e "${RED}[$(date +'%Y-%m-%d %H:%M:%S')] ERROR:${NC} $1"
}

warning() {
    echo -e "${YELLOW}[$(date +'%Y-%m-%d %H:%M:%S')] WARNING:${NC} $1"
}

occ() {
    docker exec --user www-data nextcloud-fpm php occ "$@"
}

for cmd in docker jq curl; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        error "$cmd ist nicht installiert!"
        exit 1
    fi
done

# Check if required environment variables are set
if [ -z "$ONLYOFFICE_SERVER_URL" ]; then
    error "ONLYOFFICE_SERVER_URL nicht in nextcloud.env gesetzt!"
    exit 1
fi

if [ -z "$ONLYOFFICE_JWT_SECRET" ]; then
    warning "ONLYOFFICE_JWT_SECRET nicht gesetzt - JWT-Authentifizierung deaktiviert"
fi

log "🔍 Prüfe OnlyOffice-Verbindung..."

# Check if OnlyOffice app is installed / enabled
# Leere Listen kommen als [] statt {} – daher der objects-Filter
APP_STATE=$(occ app:list --output=json | jq -r '
    if ((.enabled | objects | has("onlyoffice")) // false) then "enabled"
    elif ((.disabled | objects | has("onlyoffice")) // false) then "disabled"
    else "missing" end')

if [ -z "$APP_STATE" ]; then
    error "App-Liste konnte nicht gelesen werden (läuft nextcloud-fpm?)"
    exit 1
fi

if [ "$APP_STATE" = "missing" ]; then
    warning "OnlyOffice App ist nicht installiert – installiere..."
    if occ app:install onlyoffice; then
        log "✅ OnlyOffice App erfolgreich installiert"
    else
        error "❌ Installation fehlgeschlagen!"
        exit 1
    fi
elif [ "$APP_STATE" = "disabled" ]; then
    log "Aktiviere OnlyOffice App..."
    occ app:enable onlyoffice
fi

# Get current configuration
log "📋 Lese aktuelle Konfiguration..."
CURRENT_URL=$(occ config:app:get onlyoffice DocumentServerUrl)
CURRENT_JWT=$(occ config:app:get onlyoffice jwt_secret)

# Only update URL if it's different
if [ "$CURRENT_URL" != "$ONLYOFFICE_SERVER_URL" ]; then
    log "📝 Aktualisiere Document Server URL: $ONLYOFFICE_SERVER_URL"
    occ config:app:set onlyoffice DocumentServerUrl --value="$ONLYOFFICE_SERVER_URL"
else
    log "✓ Document Server URL ist bereits korrekt gesetzt"
fi

# Only update JWT if explicitly provided in environment
if [ -n "$ONLYOFFICE_JWT_SECRET" ]; then
    if [ "$CURRENT_JWT" != "$ONLYOFFICE_JWT_SECRET" ]; then
        log "🔐 Aktualisiere JWT Secret..."
        occ config:app:set onlyoffice jwt_secret --value="$ONLYOFFICE_JWT_SECRET"
    else
        log "✓ JWT Secret ist bereits korrekt gesetzt"
    fi
else
    if [ -n "$CURRENT_JWT" ]; then
        log "✓ JWT Secret bleibt unverändert (bereits konfiguriert)"
    else
        log "ℹ️  Kein JWT Secret konfiguriert"
    fi
fi

# Simulate the Web-UI "Save" button (PUT /apps/onlyoffice/ajax/settings/address).
# The endpoint is admin-only, so the request goes through nginx with admin basic auth.
# OCS-APIREQUEST skips the CSRF check for non-browser clients.
NC_DOMAIN=$(echo "${NEXTCLOUD_TRUSTED_DOMAINS:-}" | awk '{print $1}')
if [ -z "$NC_DOMAIN" ] && [ -n "${NEXTCLOUD_URL:-}" ]; then
    NC_DOMAIN=$(echo "$NEXTCLOUD_URL" | sed 's|^https\?://||;s|/.*||')
fi

CURRENT_JWT=$(occ config:app:get onlyoffice jwt_secret)
ONLYOFFICE_ENCODED=$(printf %s "$ONLYOFFICE_SERVER_URL" | jq -sRr @uri)
JWT_ENCODED=$(printf %s "$CURRENT_JWT" | jq -sRr @uri)
DATA="documentserver=${ONLYOFFICE_ENCODED}&documentserverInternal=&storageUrl=&verifyPeerOff=false&secret=${JWT_ENCODED}&jwtHeader=&demo=false"

# Fallback ohne Web-Login: occ prüft den Document Server und speichert den Fehlerstatus
check_via_occ() {
    CHECK_OUTPUT=$(occ onlyoffice:documentserver --check 2>&1)
    echo "$CHECK_OUTPUT"
    if ! echo "$CHECK_OUTPUT" | grep -qi "success"; then
        error "❌ Document Server nicht erreichbar"
        exit 1
    fi
}

# Host-Port von nginx (Standard 443, abweichend über NEXTCLOUD_HTTPS_PORT in nextcloud.env)
HTTPS_PORT="${NEXTCLOUD_HTTPS_PORT:-443}"

if [ -n "$NC_DOMAIN" ] && [ -n "${NEXTCLOUD_ADMIN_USER:-}" ] && [ -n "${NEXTCLOUD_ADMIN_PASSWORD:-}" ]; then
    log "📡 Sende Konfiguration an Nextcloud (https://$NC_DOMAIN:$HTTPS_PORT via 127.0.0.1)..."
    RESPONSE_FILE=$(mktemp)
    trap 'rm -f "$RESPONSE_FILE"' EXIT
    HTTP_CODE=$(curl -sS -k -o "$RESPONSE_FILE" -w "%{http_code}" -X PUT \
        --resolve "${NC_DOMAIN}:${HTTPS_PORT}:127.0.0.1" \
        -u "${NEXTCLOUD_ADMIN_USER}:${NEXTCLOUD_ADMIN_PASSWORD}" \
        -H "OCS-APIREQUEST: true" \
        -H "Content-Type: application/x-www-form-urlencoded; charset=UTF-8" \
        --data-raw "$DATA" \
        "https://${NC_DOMAIN}:${HTTPS_PORT}/apps/onlyoffice/ajax/settings/address" 2>&1)

    if [ "$HTTP_CODE" = "200" ]; then
        SAVE_ERROR=$(jq -r '.error // empty' "$RESPONSE_FILE" 2>/dev/null)
        if [ -n "$SAVE_ERROR" ]; then
            error "❌ OnlyOffice meldet: $SAVE_ERROR"
            exit 1
        fi
    else
        warning "Speichern über die Web-Schnittstelle fehlgeschlagen (HTTP $HTTP_CODE)"
        [ "$HTTP_CODE" = "401" ] && warning "Admin-Login abgelehnt – NEXTCLOUD_ADMIN_USER/PASSWORD in nextcloud.env prüfen"
        warning "Nutze stattdessen occ onlyoffice:documentserver --check"
        check_via_occ
    fi
else
    warning "Domain oder Admin-Zugang fehlt in nextcloud.env – nutze occ onlyoffice:documentserver --check"
    check_via_occ
fi

log "✅ OnlyOffice-Verbindung ist eingerichtet!"
log "📊 Aktuelle Konfiguration:"
occ config:app:get onlyoffice DocumentServerUrl | sed 's/^/   URL: /'

ERROR_CHECK=$(occ config:app:get onlyoffice settings_error 2>/dev/null)
if [ -n "$ERROR_CHECK" ]; then
    warning "⚠️  Status: $ERROR_CHECK"
    exit 1
fi
log "   Status: OK ✓"
exit 0
