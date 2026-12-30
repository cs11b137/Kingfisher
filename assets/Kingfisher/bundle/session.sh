#!/bin/bash
set -eu
case "$GC_ROUTE:$BOX_LOCKED_IP" in
  residential:@HOME_IP@|vps:@VPS_IP@) ;;
  *) exit 1 ;;
esac
# Only start the UI after the protected network namespace is ready.
for attempt in {1..25}; do
  if [ "$(ls /sys/class/net | xargs)" = "eth0 lo" ] && ip -4 route | grep -Fq "default via ${GC_PREFIX}.2 dev eth0"; then
    a=$(curl -q -fsS --noproxy '*' -m 8 https://api.ipify.org || true)
    b=$(curl -q -fsS --noproxy '*' -m 8 https://checkip.amazonaws.com/ || true)
    if [ "$a" = "$BOX_LOCKED_IP" ] && [ "$b" = "$BOX_LOCKED_IP" ]; then
      export CUSTOM_USER="$GC_LOGIN" PASSWORD="$(cat /web/password)"
      test -n "$PASSWORD"
      exec /init
    fi
    if [ -n "$a" ] && [ "$a" != "$BOX_LOCKED_IP" ] || [ -n "$b" ] && [ "$b" != "$BOX_LOCKED_IP" ]; then
      echo 'Blocked: unexpected egress IP' >&2
      exit 1
    fi
  fi
  sleep 2
done
exit 1
