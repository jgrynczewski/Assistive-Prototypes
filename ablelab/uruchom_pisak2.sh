#!/bin/sh
# Starts PISAK2 from the AP tile (ap.py) and writes its start and end to
# START_LOG, like uruchom_ap.sh: which version the user had, how it ended.
#
# PISAK2 from main in PISAK2_DIR (aktualizuj_pisak2.sh keeps it at the
# version asked to test); without it - the old copy (OLD_SCRIPT), so the tile
# always works.

set -u

CONF="${ABLELAB_CONF:-/etc/ablelab/aktualizacja.conf}"
[ -f "$CONF" ] && . "$CONF"
: "${PISAK2_DIR:=$HOME/pisak2-main}"
: "${OLD_SCRIPT:=$HOME/pisak2/run_pisak2.sh}"
: "${START_LOG:=$HOME/.ablelab/start.log}"

mkdir -p "$(dirname "$START_LOG")" 2>/dev/null
line() { echo "$(date '+%Y-%m-%d %H:%M:%S') $1 start: $2" >>"$START_LOG" 2>/dev/null; }

started=$(date +%s)
if [ -x "$PISAK2_DIR/.venv/bin/python" ]; then
    line INFO "start PISAK2 wersja=$(git -C "$PISAK2_DIR" rev-parse --short HEAD 2>/dev/null || echo ?)"
    ( cd "$PISAK2_DIR" && PYTHONPATH= .venv/bin/python -m pisak.apps.launcher "$@" )
    rc=$?
else
    line WARNING "start PISAK2 stara kopia ($OLD_SCRIPT): brak $PISAK2_DIR/.venv"
    bash "$OLD_SCRIPT" "$@"
    rc=$?
fi
seconds=$(( $(date +%s) - started ))
if [ "$rc" -eq 0 ]; then
    line INFO "koniec PISAK2 kod=0 czas=${seconds}s"
else
    line ERROR "koniec PISAK2 kod=$rc czas=${seconds}s"
fi
exit "$rc"
