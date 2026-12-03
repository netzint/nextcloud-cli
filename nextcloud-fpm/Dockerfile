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
    apt-get install -y --no-install-recommends smbclient libfcgi-bin; \
    apt-get purge -y --auto-remove -o APT::AutoRemove::RecommendsImportant=false; \
    rm -rf /var/lib/apt/lists/* /tmp/pear; \
    php -m | grep -qx smbclient

# PHP-FPM-Prozesse. Das Basis-Image erlaubt nur 5 gleichzeitige Anfragen.
# Alle Werte lassen sich in nextcloud.env überschreiben; fpm-pool-env.sh
# korrigiert ungültige Kombinationen beim Start.
ENV PHP_FPM_MAX_CHILDREN=16 \
    PHP_FPM_START_SERVERS=4 \
    PHP_FPM_MIN_SPARE_SERVERS=2 \
    PHP_FPM_MAX_SPARE_SERVERS=8 \
    PHP_FPM_MAX_REQUESTS=500 \
    PHP_OPCACHE_MEMORY_CONSUMPTION=256 \
    PHP_APCU_SHM_SIZE=128M
COPY zz-tuning.conf /usr/local/etc/php-fpm.d/zz-tuning.conf
# Wird nach den ini-Dateien des Basis-Images geladen. JIT, APCu als lokaler Cache
# und Redis für Sperren sind dort schon aktiv (Redis über REDIS_HOST).
COPY zz-nextcloud-tuning.ini /usr/local/etc/php/conf.d/zz-nextcloud-tuning.ini
COPY fpm-pool-env.sh /usr/local/bin/fpm-pool-env.sh
RUN chmod 755 /usr/local/bin/fpm-pool-env.sh

# Der Cron-Container überschreibt den Entrypoint mit /cron.sh, dort greift das nicht.
ENTRYPOINT ["/usr/local/bin/fpm-pool-env.sh"]
CMD ["php-fpm"]

# Kopie der Build-Dateien: nextcloud-cli.py vergleicht sie mit dem Repo und
# erkennt so, ob nach einem git pull neu gebaut werden muss.
COPY . /usr/local/share/nextcloud-fpm-build/
