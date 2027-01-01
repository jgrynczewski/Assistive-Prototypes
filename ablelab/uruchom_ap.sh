#!/bin/sh
# Starts AP and writes its start and end to the log (ablelab-plany watki/logi.md).
#
# In ~/start_pisak.sh, instead of "python ap.py" (README.md, "Jednorazowo na komputerze"):
#   sh "$HOME/Assistive-Prototypes/ablelab/uruchom_ap.sh"
#
# - START_LOG: one line per start and per end, "date LEVEL start: ...";
#   every start has its number since the computer was turned on (nr=2 and
#   more: AP was started again), the end - the exit code and how long AP ran;
#   "koniec AP wylaczanie" - the session was closed (SIGHUP/SIGTERM: proper
#   shutdown of the computer), a forced power-off leaves no end line
# - OUT_LOG: what AP prints (stdout and stderr before ap.log takes it over)
# Both rotate. Exits with the exit code of AP.
#
# Before AP: the video call service (wicero_calls.py, ablelab-plany #80 stage
# 3) when AP has Wicero (.wicero_token) - in the background, one per computer
# (it keeps a lock itself), so it keeps working while AP waits for PISAK.

set -u

: "${AP_DIR:=$HOME/Assistive-Prototypes}"
: "${PYTHON:=python}"
: "${PYTHON3:=python3}"
: "${START_LOG:=$HOME/.ablelab/start.log}"
: "${OUT_LOG:=$HOME/.ablelab/ap_wyjscie.log}"
: "${LOG_MAX_KB:=2048}"
: "${LOG_KEEP:=5}"

mkdir -p "$(dirname "$START_LOG")" "$(dirname "$OUT_LOG")" 2>/dev/null

# rotate FILE: FILE -> FILE.1 -> ... -> FILE.LOG_KEEP when it has LOG_MAX_KB or more
rotate() {
    [ -f "$1" ] || return 0
    size=$(wc -c <"$1" 2>/dev/null) || return 0
    [ "$((size / 1024))" -ge "$LOG_MAX_KB" ] || return 0
    i=$LOG_KEEP
    while [ "$i" -gt 1 ]; do
        [ -f "$1.$((i-1))" ] && mv -f "$1.$((i-1))" "$1.$i" 2>/dev/null
        i=$((i-1))
    done
    mv -f "$1" "$1.1" 2>/dev/null
}

line() { echo "$(date '+%Y-%m-%d %H:%M:%S') $1 start: $2" >>"$START_LOG" 2>/dev/null; }

rotate "$START_LOG"
rotate "$OUT_LOG"

# The number of this start since the computer was turned on (boot id from the kernel)
boot=$(cut -c1-8 /proc/sys/kernel/random/boot_id 2>/dev/null)
: "${boot:=?}"
count=$(cat "$START_LOG" "$START_LOG.1" 2>/dev/null | grep -c "start AP .*boot=$boot ")
version=$( cd "$AP_DIR" 2>/dev/null && git rev-parse --short HEAD 2>/dev/null )
free_mb=$(df -Pk "$HOME" 2>/dev/null | awk 'NR==2 {print int($4/1024)}')

line INFO "start AP nr=$((count + 1)) boot=$boot wersja=${version:-?} wolne_MB=${free_mb:-?}"
started=$(date +%s)
# Proper shutdown: the session sends SIGHUP/SIGTERM to AP and to this script;
# sh runs the trap once AP (the foreground command) has ended
on_signal() {
    line INFO "koniec AP wylaczanie sygnal=$1 czas=$(( $(date +%s) - started ))s"
    exit $((128 + $1))
}
trap 'on_signal 1' HUP
trap 'on_signal 15' TERM
echo "=== $(date '+%Y-%m-%d %H:%M:%S') start AP nr=$((count + 1))" >>"$OUT_LOG" 2>/dev/null
cd "$AP_DIR" || { line ERROR "brak katalogu AP"; exit 1; }
if [ -f .wicero_token ] && command -v "$PYTHON3" >/dev/null 2>&1; then
    nohup "$PYTHON3" wicero_calls.py >/dev/null 2>&1 &
fi
"$PYTHON" ap.py >>"$OUT_LOG" 2>&1
rc=$?
seconds=$(( $(date +%s) - started ))

if [ "$rc" -eq 0 ]; then
    line INFO "koniec AP kod=0 czas=${seconds}s"
elif [ "$rc" -gt 128 ]; then
    # killed by a signal (e.g. 137 = 128 + 9, SIGKILL: out of memory or killed by hand)
    line ERROR "koniec AP kod=$rc sygnal=$((rc - 128)) czas=${seconds}s"
else
    line ERROR "koniec AP kod=$rc czas=${seconds}s"
fi
exit "$rc"
