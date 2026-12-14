#!/usr/bin/env bash
# Run a long command detached and wait on it through its own files, never by process name.
#   start <name> [--dir D] [--serial CLASS[:N]] -- <cmd...>
#                                       runs cmd in its own process group; prints the log path
#   wait <log> [--max S]                exit 0 pass, 1 fail, 75 still running after S seconds
#                                       (default 300; 0 waits until the job ends)
#   status [--dir D]                    load against CPU count, each queue's holder, each running job
#   stop <log>                          kills that job's process group and nothing else
#   state                               prints state=<hash> of this tree, to compare with a log
# --serial CLASS[:N]: at most N jobs (default 1) of that class per user on this host.
# One slot uses blocking flock and serves queued waiters in arrival order on the tested kernels.
# Wider classes poll their slot files and keep no order.
# The log names the holder, and ETA history counts execution time.
# `strict:2` is the class for tests/run.sh --strict (two fit on 16
# cores once the suites are on their diet; drop to 1 if the timing tests start failing in queued
# runs); --fast and edit-loop runs stay unqueued.
# A strict start needs the owner's token DT_FULL_SUITE_OK=1 in the environment, else the queue
# refuses it (cost_guard), so the queue cannot bypass the same guard in tests/run.sh.
# A strict start also passes the load gate (strict_load_gate): it refuses when the 1-minute
# load exceeds 2x the CPU count, or a catch-up (a running impact job) holds this checkout,
# unless LONG_RUNNING_STRICT_LOAD_OK=1. Tests rig the load source with LONG_RUNNING_LOADAVG;
# production leaves it unset. Other starts are not gated.
# Log dir: --dir, else $LONGRUN_DIR, else <git toplevel>/.agent-local/logs.
# <dir>/<name>-<yyyymmdd-hhmmss>.log starts with state=; <log>.pid holds "<pid> <start epoch>
# <name> <ps lstart>"; <log>.exit holds the exit code once the job ends.
# History: ${XDG_STATE_HOME:-~/.local/state}/longrun/<name>.tsv, "<end epoch> <seconds> <exit>"
# tab-separated; the ETA is the median of the last 5 runs.
# Runs on macOS /bin/bash 3.2: no setsid, timeout, mapfile or GNU-only date/stat flags.
set -u
unset CDPATH # an exported CDPATH makes cd print the dir, which corrupts $(cd ... && pwd)
# A git hook exports GIT_DIR and friends for its repo; leaked here they steer this script's
# and the job's git calls into that gitdir (a plain `git init` there writes core.bare=true).
unset GIT_DIR GIT_WORK_TREE GIT_NAMESPACE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_COMMON_DIR

self=$(cd "$(dirname "$0")" && pwd)/$(basename "$0")
here=$(dirname "$self")
# Lines worth showing first from a failed log: run.sh suites, shell tests, pytest, TAP.
fail_re='^fail |^[[:space:]]*(FAIL|FAILED|ERROR)([: ]|$)|^E  |^Traceback|^not ok'

usage() {
  echo "usage: longrun.sh start <name> [--dir D] [--serial CLASS[:N]] -- <cmd...> | wait <log> [--max S] | status [--dir D] | stop <log> | state" >&2
  exit 2
}
die() { echo "longrun: $*" >&2; exit 2; }
q() { printf '%q' "$1"; } # paths printed for pasting back into a shell

# The hash a reader compares with a log's first line: the git tree id of the working tree,
# untracked files included. It ignores HEAD, so committing the tested content keeps a log fresh
# and a clean tree matches `git rev-parse HEAD^{tree}`. Logs must live where git ignores them.
# Any failure yields a value no other call repeats, so it never vouches for a log.
tree_state() {
  local top tmp unknown
  unknown=unknown-$$-$(date +%s)
  top=$(git rev-parse --show-toplevel 2>/dev/null) || { echo "$unknown"; return; }
  tmp=$(mktemp -d "${TMPDIR:-/tmp}/longrun-state.XXXXXX") || { echo "$unknown"; return; }
  (
    cd "$top" && objects=$(cd "$(git rev-parse --git-path objects)" && pwd) || exit 1
    # The copy keeps the stat cache, so only changed files are re-hashed; -p keeps the index
    # mtime, without which git trusts a same-size edit made in the second the index was written.
    cp -p "$(git rev-parse --git-path index)" "$tmp/index" 2>/dev/null
    # New blobs and trees go to the temp dir, so hashing never grows the repo's object store.
    export GIT_INDEX_FILE=$tmp/index GIT_OBJECT_DIRECTORY=$tmp/objects GIT_ALTERNATE_OBJECT_DIRECTORIES=$objects
    mkdir "$tmp/objects" && git add -A . 2>/dev/null && git write-tree
  ) || echo "$unknown"
  rm -rf "$tmp"
}

log_dir() { # log_dir <--dir value or empty>
  local dir=${1:-${LONGRUN_DIR:-}} top
  if [ -z "$dir" ]; then
    top=$(git rev-parse --show-toplevel 2>/dev/null) || die "not in a git repo; pass --dir or set LONGRUN_DIR"
    dir=$top/.agent-local/logs
  fi
  { mkdir -p "$dir" && cd "$dir" && pwd; } || die "cannot use log dir $dir"
}

# The strict suite is the owner's call: a PR runs only its blast-radius units (test-impact), so the queue
# refuses a strict start without DT_FULL_SUITE_OK=1. It is an accident brake, not authorization: the token
# is read from the environment only, and anything that can set the environment can set it. Every attempt
# is appended to cost-guard.log in the log dir; logging never blocks, and tests/run.sh refuses the same run.
cost_guard() { # cost_guard <log dir> <name> <argv...>
  local dir=$1 name=$2 result token
  shift 2
  case ${DT_FULL_SUITE_OK:-} in 1) result=accepted token=1 ;; '') result=refused token=unset ;; *) result=refused token=other ;; esac
  { printf '%s pid=%s result=%s token=%s argv=' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$$" "$result" "$token"
    printf '%q ' "$self" start "$name" "$@"; echo
  } >>"$dir/cost-guard.log" 2>/dev/null || true
  [ "$result" = accepted ] && return 0
  echo "longrun: refused: a strict suite run needs the owner's token DT_FULL_SUITE_OK=1 in the environment." >&2
  echo "longrun: the rule is in AGENTS.md, Tests (a PR runs only its blast-radius units); tests/run.sh refuses it too." >&2
  exit 2
}

load1() { # the 1-minute load average, or empty when the host will not say
  if [ -n "${LONG_RUNNING_LOADAVG:-}" ]; then printf '%s\n' "$LONG_RUNNING_LOADAVG"
  elif [ -r /proc/loadavg ]; then cut -d' ' -f1 /proc/loadavg
  else sysctl -n vm.loadavg 2>/dev/null | awk '{ print $2 }'; fi
}

catchup_log() { # catchup_log <dir>: the newest still-running impact job's log in <dir>, else empty
  local p log found='' pid='' t0='' name='' lstart=''
  for p in "$1"/impact-*.log.pid; do
    [ -e "$p" ] || continue
    log=${p%.pid}
    name=''
    # read_job fills pid/t0/name/lstart from the sidecar; the locals keep the caller's state.
    if read_job "$log" && [ "$name" = impact ] && running "$log"; then found=$log; fi
  done
  [ -n "$found" ] && printf '%s\n' "$found"
  return 0
}

strict_load_gate() { # strict_load_gate <start log dir>: refuse a gated strict start, else return
  [ "${LONG_RUNNING_STRICT_LOAD_OK:-}" = 1 ] && return 0
  local load cpus over catch_up='' top checkout_dir
  # A catch-up is read the way status reads jobs (its sidecar, still running), never by scanning
  # processes: the start's own log dir, and this checkout's when --dir sent the log elsewhere.
  catch_up=$(catchup_log "$1")
  if [ -z "$catch_up" ]; then
    top=$(git rev-parse --show-toplevel 2>/dev/null) || top=''
    checkout_dir=${LONGRUN_DIR:-${top:+$top/.agent-local/logs}}
    [ -n "$checkout_dir" ] && [ "$checkout_dir" != "$1" ] && catch_up=$(catchup_log "$checkout_dir")
  fi
  if [ -n "$catch_up" ]; then
    echo "longrun: refused: a strict suite run waits while a catch-up runs in this checkout ($catch_up)." >&2
    echo "longrun: wait for it, or set LONG_RUNNING_STRICT_LOAD_OK=1 to start anyway." >&2
    exit 2
  fi
  load=$(load1)
  cpus=$(getconf _NPROCESSORS_ONLN 2>/dev/null)
  case $cpus in '' | *[!0-9]*) cpus=0 ;; esac
  over=$(awk -v load_avg="$load" -v limit="$((2 * cpus))" \
    'BEGIN { if (load_avg !~ /^[0-9]+\.?[0-9]*$/) print "unreadable"; else print (load_avg + 0 > limit + 0) }')
  if [ "$over" = unreadable ] || [ -z "$over" ]; then
    echo "longrun: refused: a strict suite run needs the 1-minute load, which this host did not report." >&2
    echo "longrun: read longrun.sh status, or set LONG_RUNNING_STRICT_LOAD_OK=1 to start anyway." >&2
    exit 2
  fi
  if [ "$over" = 1 ]; then
    echo "longrun: refused: a strict suite run waits while the 1-minute load is $load on $cpus cpus (over 2x the cpu count)." >&2
    echo "longrun: wait for load to fall, or set LONG_RUNNING_STRICT_LOAD_OK=1 to start anyway." >&2
    exit 2
  fi
}

dur() { # 75 -> 1m15s
  local s=$1
  if [ "$s" -lt 60 ]; then echo "${s}s"
  elif [ "$s" -lt 3600 ]; then echo "$((s / 60))m$((s % 60))s"
  else echo "$((s / 3600))h$((s % 3600 / 60))m"; fi
}
approx() { if [ "$1" -lt 60 ]; then echo "~$1s"; else echo "~$((($1 + 30) / 60))m"; fi; }

clock() { # clock <seconds from now> -> local HH:MM; date -r/-d differ between BSD and GNU
  local h m s t
  read -r h m s <<EOF
$(date '+%H %M %S')
EOF
  t=$(((10#$h * 3600 + 10#$m * 60 + 10#$s + $1) % 86400))
  printf '%02d:%02d\n' $((t / 3600)) $((t % 3600 / 60))
}

history_file() { echo "${XDG_STATE_HOME:-$HOME/.local/state}/longrun/$1.tsv"; }

median() { # median of the last 5 recorded seconds for <name>; empty without history
  local f
  f=$(history_file "$1")
  [ -s "$f" ] || return 0
  tail -n 5 "$f" | cut -f2 | grep -E '^[0-9]+$' | sort -n |
    awk '{ v[NR] = $1 } END { if (NR) print (NR % 2 ? v[(NR + 1) / 2] : int((v[NR / 2] + v[NR / 2 + 1]) / 2)) }'
}

eta() { # eta <name> <elapsed seconds> -> "~4m (14:32)", "overdue 1m2s (median ~4m)" or "unknown"
  local m
  m=$(median "$1")
  if [ -z "$m" ]; then echo unknown
  elif [ "$m" -ge "$2" ]; then echo "$(approx $((m - $2))) ($(clock $((m - $2))))"
  else echo "overdue $(dur $(($2 - m))) (median $(approx "$m"))"; fi
}

read_job() { # read_job <log>: sets pid, t0, name and lstart from <log>.pid; 1 if unreadable
  pid='' t0='' lstart=''
  [ -s "$1.pid" ] && read -r pid t0 name lstart <"$1.pid"
  case "$pid:$t0" in *[!0-9:]* | :* | *:) return 1 ;; esac
  [ "$pid" -gt 1 ]
}

# A job killed before it writes .exit leaves its pid free for reuse, often by another group
# leader; the start time ps reports tells that stranger from the job.
process_state() { ps -o stat= -o lstart= -p "$1" 2>/dev/null | awk '{ $1 = $1; print }'; }
started() { local state; state=$(process_state "$1"); echo "${state#* }"; }
alive() {
  local state
  kill -0 "$pid" 2>/dev/null || return 1
  state=$(process_state "$pid")
  case $state in '' | Z*) return 1 ;; esac
  [ -z "$lstart" ] || [ "${state#* }" = "$lstart" ]
}

# If the leader died, children may still be using the worktree. A reused leader is foreign.
group_running() {
  local state
  kill -0 -- "-$pid" 2>/dev/null || return 1
  state=$(process_state "$pid")
  [ -z "$state" ] || [ -z "$lstart" ] || [ "${state#* }" = "$lstart" ] || return 1
  ps -A -o pgid= -o stat= 2>/dev/null |
    awk -v group="$pid" '$1 == group && $2 !~ /^Z/ { found = 1; exit } END { exit !found }'
}

running() { [ ! -s "$1.exit" ] && { alive || group_running; }; }

queued_behind() { # queued_behind <log>: the holder a --serial job still waits for, else empty
  local waiting waited
  waiting=$(grep -c '^waiting for the .* queue (held by ' "$1")
  waited=$(grep -c '^waited [0-9]*s for the .* queue$' "$1")
  [ "$waiting" -gt "$waited" ] && grep '^waiting for the .* queue (held by ' "$1" | tail -n 1 | sed 's/^waiting for the \(.*\) queue (held by \(.*\))$/\1 queue: \2/'
}

running_line() { # running_line <log>
  local el=$(($(date +%s) - t0)) behind
  behind=$(queued_behind "$1")
  if [ -n "$behind" ]; then
    echo "longrun: $name queued $(dur "$el") for the $behind, log=$(q "$1")"
  else
    echo "longrun: $name running $(dur "$el"), eta $(eta "$name" "$el"), log=$(q "$1")"
  fi
}

lock_path() { echo "/tmp/longrun-$1-$(id -u).lock"; }

queue_lines() { # each class slot with a lock file on this host: free, or held by whom
  local f class slot holder
  for f in /tmp/longrun-*-"$(id -u)".lock.*; do
    [ -e "$f" ] || continue
    slot=${f##*.lock.}; class=${f#/tmp/longrun-}; class=${class%-"$(id -u)".lock.*}
    # A non-blocking flock probe; the holder's label is the file's content.
    if python3 -c 'import fcntl, sys; fcntl.flock(open(sys.argv[1], "r+"), fcntl.LOCK_EX | fcntl.LOCK_NB)' "$f" 2>/dev/null; then
      echo "queue $class slot $slot: free"
    else
      holder=$(head -c 4096 "$f" 2>/dev/null)
      echo "queue $class slot $slot: held by ${holder:-an unknown run}"
    fi
  done
}

cmd_start() {
  local name=${1:-} dir='' serial='' slots=1 stamp log n=1 t0 pid eta_now extra
  [ $# -gt 0 ] && shift
  case $name in '' | [-.]* | *[!A-Za-z0-9._-]*) usage ;; esac
  while [ $# -gt 0 ]; do
    case $1 in
      --dir) [ $# -ge 2 ] || usage; dir=$2; shift 2 ;;
      --serial) [ $# -ge 2 ] || usage; serial=$2; shift 2
                case $serial in *:*) slots=${serial##*:}; serial=${serial%%:*} ;; esac
                case $serial in '' | [-.]* | *[!A-Za-z0-9._-]*) usage ;; esac
                case $slots in '' | *[!0-9]* | 0) usage ;; esac ;;
      --) shift; break ;;
      *) usage ;;
    esac
  done
  [ $# -gt 0 ] || usage
  dir=$(log_dir "$dir") || exit 2
  # The strict queue is the guarded run; an unrelated job that happens to be named strict on another
  # queue (the longrun tests use that name) is not the suite, and tests/run.sh refuses the suite itself.
  # The load gate rides with the token guard: only a strict start is ever refused for load.
  if [ "$serial" = strict ] || { [ "$name" = strict ] && [ -z "$serial" ]; }; then
    cost_guard "$dir" "$name" "$@"
    strict_load_gate "$dir"
  fi
  t0=$(date +%s)
  stamp=$(date +%Y%m%d-%H%M%S)
  log=$dir/$name-$stamp.log
  # noclobber makes the create atomic, so two starts in the same second get separate logs.
  until (set -C; : >"$log") 2>/dev/null; do
    [ "$n" -lt 50 ] || die "cannot create a log in $dir"
    n=$((n + 1)) log=$dir/$name-$stamp-$n.log
  done
  { echo "state=$(tree_state)"; echo "longrun: $name in $PWD: $(printf '%q ' "$@")"; } >>"$log"
  # The queue holds the job's own command line, so a waiter sees what runs ahead of it, not a pid.
  [ -z "$serial" ] || set -- python3 -B -I "$here/gate_lock.py" --report --slots "$slots" "$(lock_path "$serial")" \
    "$serial queue" "$name in $PWD, log $log" "$@"
  # Before the fork: a quick job can record its own run before this line would read the history.
  eta_now=$(eta "$name" 0)
  # Job control puts the job in its own process group, which stop kills; macOS has no setsid.
  set -m
  (
    # An interrupted launcher must leave a findable job or start no work.
    while [ ! -s "$log.pid" ]; do
      kill -0 "$$" 2>/dev/null || exit 1
      sleep 0.02
    done
    "$@"
    rc=$?
    el=$(($(date +%s) - t0))
    # gate_lock --report says how long the turn took to come; the history keeps the run alone.
    waited=$(sed -n 's/^waited \([0-9]*\)s for the .* queue$/\1/p' "$log" | tail -n 1)
    echo "longrun: exit=$rc after $(dur "$el")${waited:+ ($(dur "$waited") of it queued)}"
    f=$(history_file "$name")
    mkdir -p "$(dirname "$f")" && printf '%s\t%s\t%s\n' "$(date +%s)" "$((el - ${waited:-0}))" "$rc" >>"$f"
    # Last, so a reader that sees .exit also sees the history entry.
    echo "$rc" >"$log.exit"
  ) </dev/null >>"$log" 2>&1 &
  pid=$!
  set +m
  # Written whole and renamed, so status never reads a half-written file.
  echo "$pid $t0 $name $(started "$pid")" >"$log.pid.tmp" && mv "$log.pid.tmp" "$log.pid" ||
    die "could not publish job identity: $log.pid"
  extra=''
  [ -z "$serial" ] || extra=" in the $serial queue ($slots wide)"
  echo "longrun: started $name pid=$pid log=$(q "$log") eta=$eta_now$extra; next: $(q "$self") wait $(q "$log")"
}

cmd_wait() {
  local log=${1:-} max=300 begin now last seen=0 new rc took
  [ -n "$log" ] || usage
  shift
  while [ $# -gt 0 ]; do
    case $1 in
      --max) [ $# -ge 2 ] || usage; max=$2; shift 2 ;;
      *) usage ;;
    esac
  done
  case $max in '' | *[!0-9]*) usage ;; esac
  read_job "$log" || die "no readable job file $log.pid"
  begin=$(date +%s) last=$begin
  while :; do
    # Liveness before .exit: a gone leader has already written whatever .exit it ever will.
    rc=''
    if ! alive && { [ -s "$log.exit" ] || ! group_running; }; then rc=died; fi
    [ -s "$log.exit" ] && rc=$(cat "$log.exit")
    new=$(grep -E '^(pass|fail|skip) [^ ]|^(waiting for|waited [0-9]+s for) the .* queue' "$log" | tail -n +$((seen + 1)))
    if [ -n "$new" ]; then
      echo "$new"
      seen=$((seen + $(echo "$new" | wc -l)))
    fi
    [ -n "$rc" ] && break
    now=$(date +%s)
    if [ "$max" -gt 0 ] && [ $((now - begin)) -ge "$max" ]; then
      echo "$(running_line "$log"); next: $(q "$self") wait $(q "$log")"
      exit 75
    fi
    if [ $((now - last)) -ge 60 ]; then running_line "$log"; last=$now; fi
    sleep 1
  done
  took=$(sed -n 's/^longrun: exit=[0-9]* after //p' "$log" | tail -n 1)
  echo "longrun: $name exit=$rc${took:+ after $took} log=$(q "$log")"
  if [ "$rc" != 0 ] && grep -qE "$fail_re" "$log"; then
    echo "first failing lines:"
    grep -nE "$fail_re" "$log" | head -n 20
  else
    echo "last 20 lines:"
    tail -n 20 "$log"
  fi
  [ "$rc" = 0 ]
}

cmd_status() {
  local dir='' load p n=0
  while [ $# -gt 0 ]; do
    case $1 in
      --dir) [ $# -ge 2 ] || usage; dir=$2; shift 2 ;;
      *) usage ;;
    esac
  done
  dir=$(log_dir "$dir") || exit 2
  load=$(load1)
  echo "load $load on $(getconf _NPROCESSORS_ONLN) cpus"
  queue_lines
  for p in "$dir"/*.log.pid; do
    # Skip rather than die: one bad file must not hide the jobs after it.
    if read_job "${p%.pid}" && running "${p%.pid}"; then
      running_line "${p%.pid}"
      n=$((n + 1))
    fi
  done
  [ "$n" -gt 0 ] || echo "no running jobs in $dir"
}

cmd_stop() {
  local log=${1:-} i=0
  [ $# -eq 1 ] || usage
  read_job "$log" || die "no readable job file $log.pid"
  if ! running "$log"; then
    echo "longrun: $name is not running, log=$(q "$log")"
    return 0
  fi
  alive || die "the leader is gone and the group is still active: stop its processes from the owning workflow"
  # A reused pid is rarely a group leader; refuse rather than kill a stranger's group.
  [ "$(ps -o pgid= -p "$pid" | tr -d ' ')" = "$pid" ] || die "pid $pid does not lead its own process group"
  kill -TERM -- "-$pid" 2>/dev/null
  while kill -0 -- "-$pid" 2>/dev/null && [ "$i" -lt 50 ]; do sleep 0.1; i=$((i + 1)); done
  kill -KILL -- "-$pid" 2>/dev/null
  [ -s "$log.exit" ] || { echo "longrun: stopped" >>"$log"; echo 143 >"$log.exit"; }
  echo "longrun: stopped $name pid=$pid log=$(q "$log")"
}

cmd=${1:-}
[ $# -gt 0 ] && shift
case $cmd in
  start | wait | status | stop) "cmd_$cmd" "$@" ;;
  state) [ $# -eq 0 ] || usage; echo "state=$(tree_state)" ;;
  *) usage ;;
esac
