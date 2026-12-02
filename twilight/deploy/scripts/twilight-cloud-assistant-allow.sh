#!/usr/bin/env bash
set +e

LO_PATTERN='iifname "lo" ip daddr 100.64.0.0/10'
LO_RULE='iifname "lo" ip daddr 100.64.0.0/10 counter accept'
ALI_PATTERN='ip saddr 100.100.0.0/16 iifname "eth0" ct state established,related'
ALI_RULE='ip saddr 100.100.0.0/16 iifname "eth0" ct state established,related counter accept'

log() {
  printf "twilight-cloud-assistant-allow: %s\n" "$*"
}

wait_chain() {
  local family="$1" table="$2" chain="$3"
  for _ in $(seq 1 60); do
    nft list chain "$family" "$table" "$chain" >/dev/null 2>&1 && return 0
    sleep 0.5
  done
  return 1
}

delete_pattern() {
  local pattern="$1"
  while IFS= read -r handle; do
    [ -n "$handle" ] && nft delete rule ip filter INPUT handle "$handle"
  done < <(
    nft -a list chain ip filter INPUT |
      grep -F "$pattern" |
      sed -n "s/.*# handle //p"
  )
}

ensure_exception() {
  wait_chain ip filter INPUT || return 1
  delete_pattern "$LO_PATTERN"
  delete_pattern "$ALI_PATTERN"
  nft insert rule ip filter INPUT "$ALI_RULE"
  nft insert rule ip filter INPUT "$LO_RULE"
}

ensure_jump() {
  local family="$1" table="$2" chain="$3" target="$4"
  wait_chain "$family" "$table" "$chain" || return 1
  wait_chain "$family" "$table" "$target" || return 1
  nft list chain "$family" "$table" "$chain" 2>/dev/null |
    grep -qF "jump $target" ||
    nft add rule "$family" "$table" "$chain" counter jump "$target"
}

ensure_exception || log "exception setup failed"
ensure_jump ip filter INPUT ts-input || log "ts-input divert failed"
ensure_jump ip filter FORWARD ts-forward || log "ts-forward divert failed"
ensure_jump ip nat POSTROUTING ts-postrouting || log "ts-postrouting divert failed"

check() {
  local url="$1"
  local code
  code="$(curl -sS -o /dev/null -w "%{http_code}" --connect-timeout 5 --max-time 10 "$url" || true)"
  if [ "$code" = "000" ]; then
    log "network check FAILED: $url"
    return 1
  fi
  log "network check PASSED: $url (HTTP $code)"
}

check https://service.axt.aliyuncs.com/
check http://100.100.100.200/latest/meta-data/region-id
exit 0
