#!/bin/sh
set -eu

ip="$(docker inspect -f "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}" postgres)"
[ -n "$ip" ]
printf "PG_UPSTREAM_HOST=%s\n" "$ip" >/run/twilight-pg-bridge.env
