#!/usr/bin/env bash
# 第 2 段决策：按已验证的 PID 或精确进程名迁移任务，并以整进程迁移保护同进程 DDS 线程。
set -euo pipefail

CGROUP_ROOT="${GO2_AIOS_CGROUP_ROOT:-/sys/fs/cgroup}"
PARENT="${GO2_AIOS_PARENT:-${CGROUP_ROOT%/}/go2_aios}"

GROUP=""
DRY_RUN=0
ALLOW_MULTIPLE=0
declare -a PIDS=()
declare -a PROCESS_NAMES=()
declare -a COMMANDLINE_PATTERNS=()

usage() {
  cat <<'EOF'
Usage:
  sudo ./attach_pids.sh --group GROUP --pid PID [--pid PID ...] [--dry-run]
  sudo ./attach_pids.sh --group GROUP --process-name COMM [--all] [--dry-run]
  sudo ./attach_pids.sh --group GROUP --commandline-contains TEXT [--all] [--dry-run]

GROUP: core | essential | opportunistic

Notes:
  --process-name matches /proc/PID/comm exactly. It is not a ROS graph node name.
  Linux truncates comm to 15 characters, so long ROS executable names may not
  match in full. --commandline-contains searches /proc/PID/cmdline, excluding
  this script and its immediate parent; prefer an absolute executable path or
  other unique text. ROS 2 Humble does not expose a portable node-name-to-PID
  lookup. Resolve a PID from launch output or `ros2 node info`, then pass it
  explicitly whenever possible.
  Writing a PID to cgroup.procs moves every thread in that process, including
  its DDS worker threads. Thread-level callback placement needs a separate
  threaded cgroup plus an executor/thread design and is intentionally not
  performed by this script.
EOF
}

while (($#)); do
  case "$1" in
    --group) GROUP="${2:-}"; shift 2 ;;
    --pid) PIDS+=("${2:-}"); shift 2 ;;
    --process-name) PROCESS_NAMES+=("${2:-}"); shift 2 ;;
    --commandline-contains) COMMANDLINE_PATTERNS+=("${2:-}"); shift 2 ;;
    --all) ALLOW_MULTIPLE=1 ;;
    --dry-run) DRY_RUN=1 ;;
    -h|--help) usage; exit 0 ;;
    *) printf 'Unknown argument: %s\n' "$1" >&2; usage >&2; exit 2 ;;
  esac
done

case "$GROUP" in
  core|essential|opportunistic) ;;
  *) printf 'Provide --group core|essential|opportunistic\n' >&2; exit 2 ;;
esac

if ((${#PIDS[@]} + ${#PROCESS_NAMES[@]} + ${#COMMANDLINE_PATTERNS[@]} == 0)); then
  printf 'Provide at least one --pid, --process-name, or --commandline-contains\n' >&2
  exit 2
fi

TARGET="$PARENT/$GROUP/cgroup.procs"
if [[ ! -f "$TARGET" ]] && ((DRY_RUN == 0)); then
  printf 'Target cgroup does not exist: %s/cgroup.procs\nRun setup_groups.sh first.\n' "$PARENT/$GROUP" >&2
  exit 1
fi

declare -a RESOLVED=()

for pid in "${PIDS[@]}"; do
  if [[ ! "$pid" =~ ^[0-9]+$ ]] || [[ ! -d "/proc/$pid" ]]; then
    printf 'Invalid or nonexistent PID: %s\n' "$pid" >&2
    exit 1
  fi
  RESOLVED+=("$pid")
done

for comm in "${PROCESS_NAMES[@]}"; do
  mapfile -t found < <(ps -eo pid=,comm= | awk -v wanted="$comm" '$2 == wanted {print $1}')
  if ((${#found[@]} == 0)); then
    printf 'No process with comm exactly equal to %q\n' "$comm" >&2
    exit 1
  fi
  if ((${#found[@]} > 1)) && ((ALLOW_MULTIPLE == 0)); then
    printf '%q matched %d PIDs: %s\nUse --all only after checking each process.\n' \
      "$comm" "${#found[@]}" "${found[*]}" >&2
    exit 1
  fi
  RESOLVED+=("${found[@]}")
done

for pattern in "${COMMANDLINE_PATTERNS[@]}"; do
  if [[ -z "$pattern" ]]; then
    printf '%s\n' '--commandline-contains cannot be empty' >&2
    exit 2
  fi
  mapfile -t found < <(
    for proc_dir in /proc/[0-9]*; do
      pid="${proc_dir##*/}"
      [[ "$pid" == "$$" || "$pid" == "$PPID" ]] && continue
      [[ -r "$proc_dir/cmdline" ]] || continue
      cmdline="$(tr '\0' ' ' <"$proc_dir/cmdline" 2>/dev/null || true)"
      if [[ "$cmdline" == *"$pattern"* ]]; then
        printf '%s\n' "$pid"
      fi
    done
  )
  if ((${#found[@]} == 0)); then
    printf 'No process command line contains %q\n' "$pattern" >&2
    exit 1
  fi
  if ((${#found[@]} > 1)) && ((ALLOW_MULTIPLE == 0)); then
    printf '%q matched %d PIDs: %s\nUse --all only after checking each process.\n' \
      "$pattern" "${#found[@]}" "${found[*]}" >&2
    exit 1
  fi
  RESOLVED+=("${found[@]}")
done

# Deduplicate targets so the script is safe to rerun with overlapping selectors.
mapfile -t UNIQUE < <(printf '%s\n' "${RESOLVED[@]}" | sort -n -u)

for pid in "${UNIQUE[@]}"; do
  comm="$(tr -d '\n' </proc/"$pid"/comm 2>/dev/null || printf '?')"
  if ((DRY_RUN)); then
    printf '[dry-run] move PID %s (%s) -> %s\n' "$pid" "$comm" "$TARGET"
  else
    if [[ "$(id -u)" -ne 0 ]]; then
      printf 'Root privileges are required for cgroup migration.\n' >&2
      exit 1
    fi
    if ! grep -qw "$pid" "$PARENT/$GROUP/cgroup.procs"; then
      printf '%s\n' "$pid" >"$TARGET"
    fi
    printf 'PID %s (%s) now listed under %s\n' "$pid" "$comm" "$PARENT/$GROUP"
  fi
done

printf 'Moved %d PID(s). Verify with: cat %s\n' "${#UNIQUE[@]}" "$TARGET"
