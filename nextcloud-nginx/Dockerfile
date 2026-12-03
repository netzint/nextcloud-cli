FROM nginx:alpine
RUN apk add --no-cache openssl \
    && mkdir -p /etc/nginx/nextcloud.d /etc/ssl/private
COPY nginx.conf /etc/nginx/nginx.conf
# Erzeugt beim Start ein selbstsigniertes Zertifikat, falls keins gemountet ist
COPY 15-nextcloud-selfsigned-cert.sh /docker-entrypoint.d/15-nextcloud-selfsigned-cert.sh
RUN chmod +x /docker-entrypoint.d/15-nextcloud-selfsigned-cert.sh

# Prüft nur nginx selbst, nicht Nextcloud (dafür hat nextcloud-fpm einen eigenen Healthcheck)
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1/nginx-health || exit 1
