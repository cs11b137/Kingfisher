#!/bin/bash
set -eu
umask 077
grep -qx "HOST_OS=$1" /config/.config/claude-vm-hostrun/env
timeout 15 ssh -n -S none -o BatchMode=yes -o PreferredAuthentications=publickey host 'echo connected' | tr -d '\r' | grep -qx connected
for old in /skills /workspace/Desktop /workspace/Downloads; do
  if mountpoint -q "$old"; then exit 1; fi
done
( source /config/.config/claude-vm-hostrun/env
  test "${#SHARE_MAPS[@]}" = 1 && [[ ${SHARE_MAPS[0]} = /workspace/code=* ]] )
for dir in /workspace/code; do
  mountpoint -q "$dir"
  marker=$(mktemp "$dir/.gch-check-XXXXXXXXXXXX")
  trap 'rm -f -- "$marker"' EXIT
  token=$(cat /proc/sys/kernel/random/uuid)
  printf '%s\n' "$token" >"$marker"
  cmd=cat
  [ "$1" != windows ] || cmd=Get-Content
  timeout 45 hostrun -C "$dir" "$cmd ${marker##*/}" | tr -d '\r' | grep -Fxq "$token" || { echo "Mapping failed: $dir" >&2; exit 1; }
  rm -f -- "$marker"
  trap - EXIT
done
echo 'PASS hostrun SSH + 1/1 workspace'
