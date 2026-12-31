#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
export PATH="/usr/local/bin:/opt/homebrew/bin:$HOME/.docker/bin:$PATH"
if ! docker info >/dev/null 2>&1; then
  if [ "$(uname)" = Darwin ]; then open -a Docker 2>/dev/null || open -a OrbStack; fi
  echo '正在等待 Docker 启动…'
  for i in {1..60}; do docker info >/dev/null 2>&1 && break; sleep 2; done
fi
docker info >/dev/null || { echo '请先安装并启动 Docker Desktop 或 OrbStack'; exit 1; }
base=gc-share-desktop:27f8aa69
export GC_IMAGE=gc-share-desktop:27f8aa69-alex-v1
mode=${1:-start}
route=${2:-}
case "$mode" in
 start|agent|test|prepare)
  if [ -f instance.route ]; then
    saved=$(cat instance.route)
    [ -z "$route" ] || [ "$saved" = "$route" ] || { echo ROUTE_MISMATCH; exit 6; }
    route=$saved
  elif [ -z "$route" ]; then
    [ "$mode" = start ] || { echo 'ROUTE_REQUIRED residential|vps'; exit 6; }
    read -r -p '选择线路（升级时只选原线路） 1 住宅专线 / 2 VPS 直出 > ' choice
    case "$choice" in 1) route=residential ;; 2) route=vps ;; *) exit 6 ;; esac
  fi
  case "$route" in
    residential) export GC_EXIT=@HOME_IP@; admin=Kingfisher-Admin ;;
    vps) export GC_EXIT=@VPS_IP@; admin=Kingfisher-Direct-Admin ;;
    *) echo INVALID_ROUTE; exit 6 ;;
  esac
  login=${3:-}
  if [ -f instance.user ] || [ -f instance.id ]; then
    saved_user=alex
    if [ -f instance.user ]; then saved_user=$(cat instance.user); fi
    [ -z "$login" ] || [ "$login" = "$saved_user" ] || { echo USER_MISMATCH; exit 7; }
    login=$saved_user
  else
    if [ "$mode" = start ] && [ -z "$login" ]; then
      read -r -p '用户名（留空自动生成英文名） > ' login
    fi
    if [ -z "$login" ]; then
      names=(james oliver emma henry lucas mia sophia ethan leo grace liam nora samuel lily daniel claire mason ella owen alice)
      login=${names[$((RANDOM % ${#names[@]}))]}
    fi
  fi
  [[ $login =~ ^[a-z][a-z0-9]{2,23}$ ]] || { echo INVALID_USER; exit 7; }
  case "$login" in root|abc|dockremap|daemon|nobody|admin|sudo|users|docker) echo RESERVED_USER; exit 7 ;; esac
  export GC_USER="$login" GC_IMAGE="gc-share-desktop:27f8aa69-${login}-v4"
  echo "用户名 $GC_USER"
  export GC_ROUTE="$route"
  if ! docker image inspect "$GC_IMAGE" >/dev/null 2>&1; then
    if ! docker image inspect "$base" >/dev/null 2>&1; then
      echo '首次构建桌面，可能需要数十分钟。下载镜像使用本机普通网络。'
      docker build --build-arg BOX_COUNTRY=US --build-arg BOX_TZ=America/Los_Angeles --build-arg BOX_LANG=en_US.UTF-8 -t "$base" bundle/desktop
    fi
    docker build --build-arg "GC_USER=$GC_USER" -t "$GC_IMAGE" bundle/alex
  fi
  printf '%s\n' "$GC_USER" >instance.user
  echo "线路 $route | 目标出口 $GC_EXIT" ;;
 stop|disconnect) ;;
 *) exit 2 ;;
esac
if [ ! -f instance.id ]; then
  case "${1:-}" in stop|disconnect) echo "缺少 instance.id"; exit 2 ;; esac
  if [ "$(uname)" = Darwin ]; then uuidgen | tr -d '-' | tr 'A-F' 'a-f' | cut -c1-16 >instance.id
  else tr -d '-' </proc/sys/kernel/random/uuid | cut -c1-16 >instance.id; fi
fi
id=$(cat instance.id)
[[ $id =~ ^[0-9a-f]{16}$ ]] || exit 2
export GC_NAME="desk-$id"
files=(-f bundle/compose.yaml)
if [ "$(uname)" = Darwin ]; then source bundle/mac.sh; fi
dc(){ docker compose --env-file bundle/empty.env -p "gch-$id" "${files[@]}" "$@"; }
relay(){ python3 -IB bundle/relay.py "$1"; }
case "$mode" in
 stop) dc stop; relay stop; exit 0 ;;
 disconnect) dc stop; relay stop; if [ "$(uname)" = Darwin ]; then mac_remove; fi; exit 0 ;;
 start|agent|test|prepare) ;;
 *) exit 2 ;;
esac
networks=$(docker network ls -q)
plan=$(docker network inspect --format '{{.Name}} {{.Internal}} {{range .IPAM.Config}}{{.Subnet}} {{end}}' $networks | dc run --rm --no-deps -T enroll network "$id")
[[ $plan =~ ^[0-9]+(\.[0-9]+){2}\ 02(:[0-9a-f]{2}){4}$ ]] || exit 2
read -r GC_PREFIX GC_MAC <<<"$plan"
export GC_PREFIX GC_MAC
line=$(dc run --rm --no-deps -T enroll request "$route")
read -r fingerprint pub ready <<<"$line"
[[ $fingerprint =~ ^[0-9a-f]{24}$ ]] || exit 3
printf '%s\n' "$route" >instance.route
echo "实例编号 $fingerprint"
if [ "$ready" != 1 ]; then
  echo "$fingerprint $pub" >"$fingerprint.request"
  echo "请交给管理 Mac 用$admin/Manage.command 动态授权 $fingerprint.request。收到同名 .permit 后放回本目录。"
  if [ "$mode" = agent ] && [ ! -s "$fingerprint.permit" ]; then echo WAIT_PERMIT; exit 3; fi
  if [ "$mode" = prepare ]; then exit 0; fi
  if [ "$(uname)" = Darwin ]; then open -R "$PWD/$fingerprint.request"; fi
  for ((i=0;i<900;i++)); do [ -s "$fingerprint.permit" ] && break; sleep 2; done
  [ -s "$fingerprint.permit" ] || { echo '等待超时，收到批准文件后重新运行即可。'; exit 1; }
fi
if [ "$mode" = prepare ]; then exit 0; fi
if [ -s "$fingerprint.permit" ]; then
  sleep 1
  result=$(dc run --rm --no-deps -T enroll activate "$route" <"$fingerprint.permit")
  if [ "$ready" = 1 ] && [ "$result" = updated ]; then dc down; fi
fi
if [ "$(uname)" = Darwin ]; then
  mac_prepare "$mode"
fi
relay start
dc up -d --wait --wait-timeout 60 net lan
bridge=$(docker network inspect --format '{{.Internal}} {{.EnableIPv6}} {{.Options}}' "gch-${id}_private")
[[ $bridge = "true false "* && $bridge = *"com.docker.network.bridge.gateway_mode_ipv4:isolated"* ]] || { echo '未确认隔离网桥，停止启动桌面。'; exit 2; }
dc up -d desktop
if [ "$(dc exec -T lan readlink /proc/self/ns/net)" != "$(dc exec -T desktop readlink /proc/self/ns/net)" ]; then
  dc up -d --no-deps --force-recreate desktop
fi
echo '正在检查专线及桌面，首次启动需要下载 Claude Code…'
for ((i=0;i<150;i++)); do
  if dc exec -T desktop /bin/bash /kit/verify.sh >/dev/null 2>&1; then
    if [ "$(uname)" = Darwin ]; then
      echo '正在验证 hostrun 和独立工作目录…'
      ( mac_connect )
    fi
    addr=$(dc port net 3000)
    [[ "$addr" = 127.0.0.1:* ]] || exit 1
    echo "桌面 http://$addr  |  出口 $GC_EXIT  |  用户名 $GC_USER"
    if [ "$mode" = start ]; then
      printf '桌面密码（请勿分享） '; dc exec -T desktop cat /web/password; echo
      if [ "$(uname)" = Darwin ]; then open "http://$addr"; elif command -v xdg-open >/dev/null; then xdg-open "http://$addr" || :; fi
      if [ -t 0 ]; then read -r -p '按回车关闭窗口，实例继续运行。'; fi
    fi
    exit 0
  fi
  sleep 4
done
echo '启动未通过校验。请检查 Docker 网络、授权状态和专线，未启用直连。'
exit 1
