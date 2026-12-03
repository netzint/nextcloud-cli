#!/bin/bash

cd "$(dirname "${BASH_SOURCE[0]}")" || exit 1

set -a
# shellcheck source=/dev/null
source ./nextcloud.env
set +a

occ() { docker exec --user www-data nextcloud-fpm php occ "$@"; }

occ db:add-missing-indices
occ maintenance:repair
occ maintenance:mimetype:update-db
occ maintenance:mimetype:update-js
occ maintenance:repair --include-expensive
occ config:system:set trusted_proxies 0 --value="$TRUSTED_PROXY" --type=string
occ config:system:set forwarded_for_headers 0 --value="HTTP_X_FORWARDED_FOR" --type=string
occ config:system:set maintenance_window_start --value=2 --type=integer
occ config:system:set default_phone_region --value="DE" --type=string
docker exec --user www-data nextcloud-fpm bash -c 'echo "# Nextcloud data directory" > /var/www/html/data/.ncdata'
# Früher gesetzte Schlüssel ohne Wirkung entfernen (Nextcloud kennt sie nicht).
# Der Brute-Force-Schutz bleibt aktiv; er braucht korrekte trusted_proxies (siehe oben).
occ config:system:delete login_protection_enabled
occ config:system:delete brute_force_protection_enabled
occ config:system:set logtimezone --value="Europe/Berlin"
occ config:system:set overwrite.cli.url --value="$NEXTCLOUD_URL"
occ config:system:set overwriteprotocol --value="https"

occ config:system:set customcss --value="body-login .notecard { display: none; visibility : hidden; height : 0px !important; width : 0px !important; margin : 0px; padding : 0px; overflow : hidden; }" --type=string

occ config:system:set allow_user_to_change_display_name --value=false
occ config:system:set allow_user_to_change_password --value=false
occ config:system:set allow_user_to_change_email_address --value=false
occ config:system:set allow_user_to_change_username --value=false


echo "✅ Nextcloud Konfiguration abgeschlossen."