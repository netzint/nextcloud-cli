#!/bin/sh
# Prüft die PHP_FPM_*-Werte und korrigiert ungültige Kombinationen, bevor der
# normale Nextcloud-Entrypoint startet. Ohne das würde php-fpm z. B. bei
# MAX_SPARE > MAX_CHILDREN gar nicht starten.
set -eu

num() { # num <wert> <standard>: positive Ganzzahl oder Standard
    case "$1" in
        ''|*[!0-9]*) echo "$2" ;;
        *) if [ "$1" -ge 1 ]; then echo "$1"; else echo "$2"; fi ;;
    esac
}

max=$(num "${PHP_FPM_MAX_CHILDREN:-}" 16)
max_spare=$(num "${PHP_FPM_MAX_SPARE_SERVERS:-}" 8)
min_spare=$(num "${PHP_FPM_MIN_SPARE_SERVERS:-}" 2)
start=$(num "${PHP_FPM_START_SERVERS:-}" 4)
requests=$(num "${PHP_FPM_MAX_REQUESTS:-}" 500)

[ "$max_spare" -le "$max" ] || max_spare=$max
[ "$min_spare" -le "$max_spare" ] || min_spare=$max_spare
[ "$start" -ge "$min_spare" ] || start=$min_spare
[ "$start" -le "$max_spare" ] || start=$max_spare

if [ "$max" != "${PHP_FPM_MAX_CHILDREN:-}" ] || [ "$max_spare" != "${PHP_FPM_MAX_SPARE_SERVERS:-}" ] \
   || [ "$min_spare" != "${PHP_FPM_MIN_SPARE_SERVERS:-}" ] || [ "$start" != "${PHP_FPM_START_SERVERS:-}" ] \
   || [ "$requests" != "${PHP_FPM_MAX_REQUESTS:-}" ]; then
    echo "fpm-pool-env: PHP-FPM-Werte angepasst: max_children=$max start=$start min_spare=$min_spare max_spare=$max_spare max_requests=$requests" >&2
fi

export PHP_FPM_MAX_CHILDREN=$max PHP_FPM_MAX_SPARE_SERVERS=$max_spare \
       PHP_FPM_MIN_SPARE_SERVERS=$min_spare PHP_FPM_START_SERVERS=$start \
       PHP_FPM_MAX_REQUESTS=$requests

exec /entrypoint.sh "$@"
