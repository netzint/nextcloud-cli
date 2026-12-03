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

# Erste Domain aus NEXTCLOUD_TRUSTED_DOMAINS (kommt über nextcloud.env), sonst nextcloud.local
CN=$(printf '%s' "${NEXTCLOUD_TRUSTED_DOMAINS:-}" | tr -d "\"'" | awk '{print $1}')
CN=${CN:-nextcloud.local}

echo "$0: erzeuge selbstsigniertes Zertifikat für $CN"
umask 077
openssl req -x509 -nodes -newkey rsa:2048 -days 3650 \
    -subj "/CN=$CN" \
    -addext "subjectAltName=DNS:$CN,DNS:nextcloud.local" \
    -keyout "$KEY" -out "$CRT" 2>/dev/null
chmod 644 "$CRT"
