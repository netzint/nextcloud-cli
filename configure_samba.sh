#!/bin/bash

cd "$(dirname "${BASH_SOURCE[0]}")" || exit 1

docker cp sambaConfig.json nextcloud-fpm:/
docker exec --user www-data nextcloud-fpm php occ files_external:import /sambaConfig.json