vm="gch-$id"
keys="$HOME/.ssh/authorized_keys"
options=no-agent-forwarding,no-port-forwarding,no-X11-forwarding
# A valid compose path is required even for enrollment and stop.
export GC_WORKSPACE="$HOME/.gc-unused-$id"
mac_workspace(){
  local base="$GC_USER-workspace" leaf
  if [ -f instance.workspace ]; then
    leaf=$(cat instance.workspace)
    [[ "$leaf" = "$base" || "$leaf" = "$base-$id" ]] || return 1
  else
    leaf=$base
    if [ -e "$HOME/$leaf" ] || [ -L "$HOME/$leaf" ]; then leaf="$base-$id"; fi
    mkdir -m 700 "$HOME/$leaf" || return 1
    printf '%s\n' "$leaf" >instance.workspace
  fi
  export GC_WORKSPACE="$HOME/$leaf"
  [[ -d "$GC_WORKSPACE" && ! -L "$GC_WORKSPACE" && -O "$GC_WORKSPACE" ]] || { echo '工作目录丢失或为链接，请核对 instance.workspace'; return 1; }
  echo "共享目录 $GC_WORKSPACE → /workspace/code"
}
export GC_PROPAGATION=rprivate
if [ "$(docker info --format '{{.OperatingSystem}}')" = OrbStack ]; then export GC_PROPAGATION=rslave; fi
files+=(-f bundle/hostrun.yaml)
mac_remove(){
  [ -f "$keys" ] || return 0
  [ ! -L "$keys" ] || return 1
  local tmp
  tmp=$(mktemp "$keys.XXXXXXXX")
  awk -v tag="hostrun:$vm" -v opt="$options" '!($1==opt && $2=="ssh-ed25519" && $4==tag && NF==4)' "$keys" >"$tmp" && mv "$tmp" "$keys"
}
mac_prepare(){
  if ! nc -z -G 2 127.0.0.1 22; then
    echo '请在「系统设置 → 通用 → 共享 → 远程登录」允许当前用户登录，然后重新运行。'
    if [ "$1" = start ]; then open 'x-apple.systempreferences:com.apple.Sharing-Settings.extension'; fi
    exit 4
  fi
  mac_workspace
}
mac_connect(){
  local ip pub record
  ip=$(dc exec -T net cat /run/gc/host-ip)
  [[ "$ip" =~ ^[0-9]+(\.[0-9]+){3}$ ]]
  pub=$(dc exec -T -u "$GC_USER" desktop box-hostrun-setup --print-pubkey --vm-name "$vm")
  [[ "$pub" =~ ^ssh-ed25519\ AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}\ hostrun:gch-[a-f0-9]{16}$ && "${pub##* }" = "hostrun:$vm" ]] || { echo '实例公钥不匹配'; exit 5; }
  mkdir -p "$HOME/.ssh"
  [ ! -L "$keys" ]
  touch "$keys"
  chmod 700 "$HOME/.ssh"
  chmod 600 "$keys"
  record="$options $pub"
  if ! grep -Fqx "$record" "$keys"; then
    if grep -Fq " hostrun:$vm" "$keys"; then echo '同名密钥冲突，请核实后执行 disconnect'; exit 5; fi
    printf '\n%s\n' "$record" >>"$keys"
    trap 'mac_remove' EXIT
  fi
  dc exec -T -u "$GC_USER" desktop box-hostrun-setup --vm-name "$vm" --host-user "$(id -un)" --host-ip "$ip" --keychain off \
    --map "/workspace/code=$GC_WORKSPACE" >/dev/null
  dc exec -T -u "$GC_USER" desktop bash /kit/check-hostrun.sh darwin
  trap - EXIT
}
