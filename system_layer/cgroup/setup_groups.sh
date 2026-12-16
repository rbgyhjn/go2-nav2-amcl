#!/usr/bin/env bash
# 第 2 段决策：以 Linux cgroup v2 的 cpuset 与 cpu.weight 建立核心、非核心、可机会三级资源组。
set -euo pipefail

CGROUP_ROOT="${GO2_AIOS_CGROUP_ROOT:-/sys/fs/cgroup}"
PARENT="${GO2_AIOS_PARENT:-${CGROUP_ROOT%/}/go2_aios}"

# 默认值按 8 核平台的逻辑 CPU 编号给出，不据此宣称物理大核位置。
# 部署前必须用 `lscpu -e` 核实拓扑，并通过环境变量覆盖。
CORE_CPUS="${GO2_CORE_CPUS:-4-5}"
ESSENTIAL_CPUS="${GO2_ESSENTIAL_CPUS:-0-3,6-7}"
OPPORTUNISTIC_CPUS="${GO2_OPPORTUNISTIC_CPUS:-0-3,6-7}"
CORE_WEIGHT="${GO2_CORE_WEIGHT:-700}"
ESSENTIAL_WEIGHT="${GO2_ESSENTIAL_WEIGHT:-200}"
OPPORTUNISTIC_WEIGHT="${GO2_OPPORTUNISTIC_WEIGHT:-100}"

DRY_RUN=1
PRINT_LAYOUT=0

usage() {
  cat <<'EOF'
Usage: sudo ./setup_groups.sh [--dry-run | --apply] [--print-layout]

The default is --dry-run. Actual cgroup creation requires an explicit --apply.

Environment overrides:
  GO2_AIOS_PARENT        Parent cgroup path (default: /sys/fs/cgroup/go2_aios)
  GO2_CORE_CPUS          Isolated core cpuset (default: 4-5)
  GO2_ESSENTIAL_CPUS     Planner/costmap cpuset (default: 0-3,6-7)
  GO2_OPPORTUNISTIC_CPUS RViz/log/map-save cpuset (default: 0-3,6-7)
  GO2_CORE_WEIGHT        cpu.weight, 1..10000 (default: 700)
  GO2_ESSENTIAL_WEIGHT   cpu.weight, 1..10000 (default: 200)
  GO2_OPPORTUNISTIC_WEIGHT cpu.weight, 1..10000 (default: 100)
EOF
}

while (($#)); do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --apply) DRY_RUN=0 ;;
    --print-layout) PRINT_LAYOUT=1 ;;
    -h|--help) usage; exit 0 ;;
    *) printf 'Unknown argument: %s\n' "$1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

validate_weight() {
  local name="$1" value="$2"
  if [[ ! "$value" =~ ^[0-9]+$ ]] || ((value < 1 || value > 10000)); then
    printf '%s must be an integer in 1..10000, got %s\n' "$name" "$value" >&2
    exit 2
  fi
}

normalize_cpu_list() {
  local raw="$1"
  local part start end cpu i j key found
  local -a ranges=()
  local -a values=()
  local -a unique=()
  if [[ -z "$raw" || ! "$raw" =~ ^[0-9,-]+$ ]]; then
    printf 'Invalid cpuset list: %q\n' "$raw" >&2
    return 1
  fi
  IFS=',' read -r -a ranges <<<"$raw"
  for part in "${ranges[@]}"; do
    if [[ "$part" =~ ^[0-9]+$ ]]; then
      start="$part"
      end="$part"
    elif [[ "$part" =~ ^([0-9]+)-([0-9]+)$ ]]; then
      start="${BASH_REMATCH[1]}"
      end="${BASH_REMATCH[2]}"
    else
      printf 'Invalid cpuset item: %q\n' "$part" >&2
      return 1
    fi
    if ((start > end)); then
      printf 'Reversed cpuset range: %s\n' "$part" >&2
      return 1
    fi
    for ((cpu = start; cpu <= end; cpu++)); do
      values+=("$cpu")
    done
  done

  for cpu in "${values[@]}"; do
    found=0
    for i in "${unique[@]}"; do
      if [[ "$i" == "$cpu" ]]; then
        found=1
        break
      fi
    done
    if ((found == 0)); then
      unique+=("$cpu")
    fi
  done

  for ((i = 1; i < ${#unique[@]}; i++)); do
    key="${unique[$i]}"
    j=$((i - 1))
    while ((j >= 0 && unique[j] > key)); do
      unique[j + 1]="${unique[$j]}"
      j=$((j - 1))
    done
    unique[j + 1]="$key"
  done

  local output=""
  for cpu in "${unique[@]}"; do
    if [[ -n "$output" ]]; then
      output+=","
    fi
    output+="$cpu"
  done
  printf '%s\n' "$output"
}

write_value() {
  local path="$1" value="$2"
  if ((DRY_RUN)); then
    printf '[dry-run] write "%s" -> %s\n' "$value" "$path"
    return
  fi
  printf '%s\n' "$value" >"$path"
}

enable_controller() {
  local scope="$1"
  local controller="$2"
  local control_file="$scope/cgroup.subtree_control"
  if ((DRY_RUN)); then
    printf '[dry-run] enable %s in %s\n' "$controller" "$control_file"
    return
  fi
  if grep -qw "$controller" "$control_file"; then
    return
  fi
  if ! grep -qw "$controller" "$scope/cgroup.controllers"; then
    printf 'Controller %s is unavailable under %s\n' "$controller" "$scope" >&2
    exit 1
  fi
  printf '+%s\n' "$controller" >"$control_file"
}

validate_weight GO2_CORE_WEIGHT "$CORE_WEIGHT"
validate_weight GO2_ESSENTIAL_WEIGHT "$ESSENTIAL_WEIGHT"
validate_weight GO2_OPPORTUNISTIC_WEIGHT "$OPPORTUNISTIC_WEIGHT"
CORE_CPUS="$(normalize_cpu_list "$CORE_CPUS")"
ESSENTIAL_CPUS="$(normalize_cpu_list "$ESSENTIAL_CPUS")"
OPPORTUNISTIC_CPUS="$(normalize_cpu_list "$OPPORTUNISTIC_CPUS")"

if ((PRINT_LAYOUT)); then
  cat <<EOF
parent=${PARENT}
core cpus=${CORE_CPUS} cpu.weight=${CORE_WEIGHT}
essential cpus=${ESSENTIAL_CPUS} cpu.weight=${ESSENTIAL_WEIGHT}
opportunistic cpus=${OPPORTUNISTIC_CPUS} cpu.weight=${OPPORTUNISTIC_WEIGHT}
EOF
  exit 0
fi

if ((DRY_RUN == 0)); then
  if [[ "$(id -u)" -ne 0 ]]; then
    printf 'Root privileges are required; use sudo (or --dry-run).\n' >&2
    exit 1
  fi
  if [[ ! -f "$CGROUP_ROOT/cgroup.controllers" ]]; then
    printf 'cgroup v2 is not mounted at %s\n' "$CGROUP_ROOT" >&2
    exit 1
  fi
  if [[ "$(stat -fc %T "$CGROUP_ROOT" 2>/dev/null || true)" != "cgroup2fs" ]]; then
    printf '%s does not appear to be a cgroup v2 filesystem\n' "$CGROUP_ROOT" >&2
    exit 1
  fi
  online_count="$(getconf _NPROCESSORS_ONLN)"
  if [[ "$online_count" -ne 8 ]] && [[ "${GO2_ALLOW_NON8:-0}" != "1" ]]; then
    cat >&2 <<EOF
Expected the verified 8-core target, but this host reports ${online_count} online CPUs.
Run \`lscpu -e\`, set all three cpuset variables explicitly, then set GO2_ALLOW_NON8=1 if intended.
EOF
    exit 1
  fi
fi

if ((DRY_RUN == 0)); then
  mkdir -p "$PARENT"
else
  printf '[dry-run] mkdir -p %s\n' "$PARENT"
fi

enable_controller "$CGROUP_ROOT" cpu
enable_controller "$CGROUP_ROOT" cpuset
enable_controller "$PARENT" cpu
enable_controller "$PARENT" cpuset

declare -A GROUP_CPUS=(
  [core]="$CORE_CPUS"
  [essential]="$ESSENTIAL_CPUS"
  [opportunistic]="$OPPORTUNISTIC_CPUS"
)
declare -A GROUP_WEIGHTS=(
  [core]="$CORE_WEIGHT"
  [essential]="$ESSENTIAL_WEIGHT"
  [opportunistic]="$OPPORTUNISTIC_WEIGHT"
)

for group in core essential opportunistic; do
  path="$PARENT/$group"
  if ((DRY_RUN)); then
    printf '[dry-run] mkdir -p %s\n' "$path"
  else
    mkdir -p "$path"
  fi
  write_value "$path/cpuset.cpus" "${GROUP_CPUS[$group]}"
  write_value "$path/cpu.weight" "${GROUP_WEIGHTS[$group]}"
done

if ((DRY_RUN)); then
  printf '[dry-run] hierarchy ready; no running process is moved automatically\n'
else
  for group in core essential opportunistic; do
    path="$PARENT/$group"
    actual_cpus="$(cat "$path/cpuset.cpus")"
    actual_weight="$(cat "$path/cpu.weight")"
    actual_cpus_normalized="$(normalize_cpu_list "$actual_cpus")"
    if [[ "$actual_cpus_normalized" != "${GROUP_CPUS[$group]}" ]] || \
       [[ "$actual_weight" != "${GROUP_WEIGHTS[$group]}" ]]; then
      printf 'Readback mismatch for %s: cpuset=%q weight=%q\n' \
        "$group" "$actual_cpus" "$actual_weight" >&2
      exit 1
    fi
    printf '%s: cpuset=%s cpu.weight=%s\n' "$group" "$actual_cpus" "$actual_weight"
  done
  printf 'Created and configured %s/{core,essential,opportunistic}\n' "$PARENT"
  printf 'No existing process was moved; attach targets explicitly with attach_pids.sh.\n'
fi
