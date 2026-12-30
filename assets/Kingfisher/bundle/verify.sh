#!/bin/bash
set -eu
case "$GC_ROUTE:$BOX_LOCKED_IP" in
  residential:@HOME_IP@|vps:@VPS_IP@) ;;
  *) exit 1 ;;
esac
test "$(ls /sys/class/net | xargs)" = "eth0 lo"
ip -4 route | grep -Fq "default via ${GC_PREFIX}.2 dev eth0"
test ! -e /dev/net/tun
for tool in sing-box clash mihomo; do if command -v "$tool" >/dev/null; then exit 1; fi; done
test "$(id -un 1000)" = "$GC_LOGIN"
test "$(id -gn 1000)" = "$GC_LOGIN"
test "$(cat /run/s6/container_environment/SELKIES_WEB_ROOT)" = /usr/share/selkies/web-fixed
test -x /usr/local/bin/alex-solid
test "$SELKIES_SCALING_DPI:$GDK_SCALE:$QT_SCALE_FACTOR:$SELKIES_USE_CSS_SCALING" = 96:2:2:false
runuser -u "$GC_LOGIN" -- env XAUTHORITY=/config/.XDG/Xauthority xdpyinfo -display :1 | grep -E 'resolution: +96x96 ' >/dev/null
test "$(curl -qs -o /dev/null -m 3 -w '%{http_code}' http://127.0.0.1:3000/)" = 401
printf 'user = "%s:%s"\n' "$GC_LOGIN" "$(cat /web/password)" | curl -q -K - -fsS -m 3 -o /dev/null http://127.0.0.1:3000/
test "$(curl -qfsS -m 10 https://api.ipify.org)" = "$BOX_LOCKED_IP"
test "$(curl -qfsS -m 10 https://checkip.amazonaws.com/)" = "$BOX_LOCKED_IP"
