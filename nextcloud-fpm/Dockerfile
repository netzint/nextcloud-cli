# Nextcloud-FPM mit SMB-Unterstützung und angepasstem PHP-FPM.
# Wird lokal von docker compose gebaut (siehe docker-compose.yml), die Version
# kommt aus NEXTCLOUD_VERSION in nextcloud.env.
ARG NEXTCLOUD_VERSION=stable
FROM nextcloud:${NEXTCLOUD_VERSION}-fpm

# smbclient-PHP-Erweiterung für externe SMB-Speicher (Muster aus den
# offiziellen Nextcloud-Beispielen). Die Build-Abhängigkeiten werden danach
# wieder entfernt, nur die benötigten Laufzeitbibliotheken bleiben.
RUN set -ex; \
    savedAptMark="$(apt-mark showmanual)"; \
    apt-get update; \
    apt-get install -y --no-install-recommends libsmbclient-dev; \
    pecl install smbclient; \
    docker-php-ext-enable smbclient; \
    apt-mark auto '.*' > /dev/null; \
    apt-mark manual $savedAptMark; \
    ldd "$(php -r 'echo ini_get("extension_dir");')"/*.so \
        | awk '/=>/ { so = $(NF-1); if (index(so, "/usr/local/") == 1) { next }; gsub("^/(usr/)?", "", so); printf "*%s\n", so }' \
        | sort -u \
        | xargs -r dpkg-query --search \
        | cut -d: -f1 \
        | sort -u \
        | xargs -rt apt-mark manual; \
    apt-get install -y --no-install-recommends smbclient; \
    apt-get purge -y --auto-remove -o APT::AutoRemove::RecommendsImportant=false; \
    rm -rf /var/lib/apt/lists/* /tmp/pear; \
    php -m | grep -qx smbclient

# PHP-FPM-Prozesse. Das Basis-Image erlaubt nur 5 gleichzeitige Anfragen.
# Alle Werte lassen sich in nextcloud.env überschreiben.
ENV PHP_FPM_MAX_CHILDREN=24 \
    PHP_FPM_START_SERVERS=6 \
    PHP_FPM_MIN_SPARE_SERVERS=4 \
    PHP_FPM_MAX_SPARE_SERVERS=12 \
    PHP_FPM_MAX_REQUESTS=500
COPY zz-tuning.conf /usr/local/etc/php-fpm.d/zz-tuning.conf
