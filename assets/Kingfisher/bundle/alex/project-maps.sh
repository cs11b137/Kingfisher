# Paths are data, never shell commands. Match children before the parent workspace.
if [[ -r /run/gc-projects/paths ]]; then
  while IFS=$'\t' read -r gc_leaf gc_src; do
    [[ -n "$gc_leaf" && "$gc_leaf" != */* && "$gc_leaf" != . && "$gc_leaf" != .. ]] || continue
    if mountpoint -q "/workspace/code/$gc_leaf"; then
      SHARE_MAPS=( "/workspace/code/$gc_leaf=$gc_src" "${SHARE_MAPS[@]}" )
    fi
  done </run/gc-projects/paths
  unset gc_leaf gc_src
fi

# OrbStack can retain an existing submount across a desktop restart while
# tmpfs is empty. Do not translate that project as a plain workspace folder.
gc_path_ready() {
  local path=$1 leaf row
  case "$path" in
    /workspace/code/*)
      leaf=${path#/workspace/code/}
      leaf=${leaf%%/*}
      [[ -n "$leaf" && "$leaf" != . && "$leaf" != .. ]] || return 0
      mountpoint -q "/workspace/code/$leaf" || return 0
      for row in "${SHARE_MAPS[@]}"; do
        [[ ${row%%=*} == "/workspace/code/$leaf" ]] && return 0
      done
      echo 'Restore this project in CageDesk or CageProjects first.' >&2
      return 1 ;;
  esac
  return 0
}
