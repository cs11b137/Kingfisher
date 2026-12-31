#!/bin/sh
set -eu
umask 077
test -s /identity/ready
test "$(cat /identity/route)" = "$GC_ROUTE"
case "$GC_ROUTE" in
  residential) port=@HOME_PORT@; template=/kit/template.json ;;
  vps) port=@DIRECT_PORT@; template=/kit/template-vps.json ;;
  *) exit 1 ;;
esac
gw=$(ip -4 route show default | awk 'NR==1 {print $3}')
echo "$gw" | grep -Eq '^[0-9]+(\.[0-9]+){3}$'
# Only net sees this per-instance secret. Keep it off argv and the environment.
{ read -r relay_port; read -r relay_key; } </run/kingfisher-relay
case "$relay_port" in ""|*[!0-9]*|0*) exit 1 ;; esac
test "$relay_port" -ge 1024 && test "$relay_port" -le 65535 || exit 1
case "$relay_key" in *[!a-f0-9]*) exit 1 ;; esac
test "${#relay_key}" = 64
ssh_rule=""
hostip=$(awk '$2=="host.docker.internal" && $1 ~ /^[0-9.]+$/ {print $1;exit}' /etc/hosts)
echo "$hostip" | grep -Eq '^[0-9]+(\.[0-9]+){3}$'
printf '%s\n' "$hostip" >/run/gc/host-ip
if [ "${GC_HOSTRUN:-0}" = 1 ]; then
ssh_rule="iifname lan0 oifname eth0 ip daddr $hostip tcp dport 22 counter accept"
fi
test "$(cat /proc/sys/net/ipv4/ip_forward)" = 1
ip link show lan0 >/dev/null
nft -f - <<NFT
table inet gc
flush table inet gc
table inet gc {
 chain out {
  type filter hook output priority filter; policy drop;
  ip daddr 127.0.0.11 drop
  oifname "lo" accept
  oifname "tun0" accept
  oifname "eth0" ip daddr $hostip tcp dport $relay_port counter accept
  counter drop
 }
 chain in {
  type filter hook input priority filter; policy drop;
  iifname "lo" accept
  ct state established,related accept
  iifname "tun0" accept
 }
 chain web {
  type nat hook prerouting priority dstnat; policy accept;
  iifname "eth0" tcp dport 3000 dnat ip to ${GC_PREFIX}.3:3000
 }
 chain markreply {
  type filter hook prerouting priority mangle; policy accept;
  iifname "lan0" ct direction reply meta mark set 77
 }
 chain forward {
  type filter hook forward priority filter; policy drop;
  ct state invalid drop
  iifname "lan0" ether saddr != ${GC_MAC}:03 counter drop
  iifname "lan0" ip saddr != ${GC_PREFIX}.3 counter drop
  ct state established,related ct direction reply ip daddr ${GC_PREFIX}.3 oifname "lan0" counter accept
  iifname "eth0" oifname "lan0" ct status dnat ip daddr ${GC_PREFIX}.3 tcp dport 3000 counter accept
  iifname "lan0" oifname "eth0" tcp sport 3000 ct direction reply ct state established counter accept
  $ssh_rule
  iifname "lan0" ip daddr { @VPS_IP@, @HOME_IP@ } counter drop
  iifname "lan0" ip daddr { 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16, 224.0.0.0/4 } counter drop
  iifname "lan0" oifname "tun0" ip saddr ${GC_PREFIX}.3 counter accept
  counter drop
 }
 chain postrouting_gc {
  type nat hook postrouting priority srcnat; policy accept;
  oifname "lan0" ct status dnat masquerade
  oifname "eth0" ip daddr $hostip tcp dport 22 masquerade
  oifname "tun0" ip saddr ${GC_PREFIX}.3 masquerade
 }
}
NFT
ip rule add pref 101 to ${GC_PREFIX}.0/29 lookup main
ip rule add pref 102 fwmark 77 lookup main
ip rule add pref 103 iif lan0 to "$hostip/32" lookup main
ip rule add pref 104 iif lan0 lookup 202
# Read credentials using shell built-ins. No client ID in argv or Docker environment.
{ read -r user; read -r sid; } </identity/ready
while IFS= read -r line; do
 line=${line//HOSTIP/$hostip}
 line=${line//\"RELAY_PORT\"/$relay_port}
 line=${line//RELAY_KEY/$relay_key}
 line=${line//INSTANCE_UUID/$user}
 line=${line//INSTANCE_SID/$sid}
 printf '%s\n' "${line//GATEWAY/$gw}"
done <"$template" >/run/gc/config.json
unset user sid line relay_key
sing-box check -c /run/gc/config.json
# This MAC is the desktop's permanent next hop. Claim it only after nft validation.
ip link set dev lan0 address ${GC_MAC}:02
arp -i lan0 -s ${GC_PREFIX}.3 ${GC_MAC}:03
exec sing-box run -c /run/gc/config.json
