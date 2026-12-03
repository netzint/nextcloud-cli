#!/bin/bash

source ./nextcloud.env
docker exec -it --user www-data nextcloud-fpm php occ db:convert-type --all-apps --clear-schema --password="${POSTGRES_PASSWORD}" pgsql "${POSTGRES_USER}" "${POSTGRES_HOST}" "${POSTGRES_DB}"