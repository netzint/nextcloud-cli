FROM nginx:alpine
RUN apk add --no-cache openssl \
    && mkdir -p /etc/nginx/nextcloud.d /etc/ssl/private
COPY nginx.conf /etc/nginx/nginx.conf
# Erzeugt beim Start ein selbstsigniertes Zertifikat, falls keins gemountet ist
COPY 15-nextcloud-selfsigned-cert.sh /docker-entrypoint.d/15-nextcloud-selfsigned-cert.sh
RUN chmod +x /docker-entrypoint.d/15-nextcloud-selfsigned-cert.sh
