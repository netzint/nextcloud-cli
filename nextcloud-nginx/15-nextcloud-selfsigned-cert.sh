#!/bin/sh
# Erzeugt ein selbstsigniertes Zertifikat für die interne HTTPS-Verbindung
# (Reverse-Proxy -> nginx), falls unter den Pfaden noch keins liegt.
# Eigenes Zertifikat: beide Dateien per Volume an diese Pfade mounten.
set -eu

CRT=/etc/ssl/certs/nextcloud.local.crt
KEY=/etc/ssl/private/nextcloud.local.key

if [ -s "$CRT" ] && [ -s "$KEY" ]; then
    exit 0
fi

# Erste Domain aus NEXTCLOUD_TRUSTED_DOMAINS (kommt über nextcloud.env), sonst nextcloud.local.
# Nur Zeichen, die in einem Hostnamen vorkommen dürfen, max. 64 Zeichen.
CN=$(printf '%s' "${NEXTCLOUD_TRUSTED_DOMAINS:-}" | tr -d "\"'" | awk '{print $1}' | tr -cd 'A-Za-z0-9.-' | cut -c1-64)
CN=${CN:-nextcloud.local}

gen() {
    openssl req -quiet -x509 -nodes -newkey rsa:2048 -days 3650 \
        -subj "/CN=$1" -addext "subjectAltName=DNS:$1,DNS:nextcloud.local" \
        -keyout "$KEY" -out "$CRT"
}

echo "$0: erzeuge selbstsigniertes Zertifikat für $CN"
umask 077
gen "$CN" || { echo "$0: Fehler mit CN=$CN, nutze nextcloud.local" >&2; gen nextcloud.local; }
chmod 644 "$CRT"
