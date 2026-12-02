#!/bin/sh
set +e

for _ in $(seq 1 60); do
  if ip link show tailscale0 >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

systemctl --no-block restart fleet-service-vips.service
exit 0
