#!/bin/sh
set -eu
ip link show eth0 >/dev/null
nft -f - <<RULES
table inet workstation
flush table inet workstation
table inet workstation {
 chain out {
  type filter hook output priority -210; policy drop;
  ip daddr 127.0.0.11 counter drop
  oifname "lo" accept
  oifname "eth0" ip saddr ${GC_PREFIX}.3 accept
 }
 chain in {
  type filter hook input priority filter; policy drop;
  iifname "lo" accept
  ct state established,related accept
  iifname "eth0" ip saddr ${GC_PREFIX}.2 tcp dport 3000 accept
 }
}
RULES
arp -i eth0 -s ${GC_PREFIX}.2 ${GC_MAC}:02
ip route replace default via ${GC_PREFIX}.2 dev eth0
exec sleep infinity
