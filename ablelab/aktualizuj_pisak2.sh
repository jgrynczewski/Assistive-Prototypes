#!/bin/sh
# PISAK2 (gitlab.com/fuw_software/pisak2, main) on the user's computer: updated only to a
# version somebody asked to test. The sign is a new entry in DO_SPRAWDZENIA.md
# on main ("test main now", added at any time). Without a new entry nothing
# changes, even when main moved on: between the tests the user writes with a
# version that does not change under them (owner's decision 2026-12-22).
#
# start_pisak.sh, after aktualizuj.sh, before AP:
#   timeout 120 sh "$HOME/Assistive-Prototypes/ablelab/aktualizuj_pisak2.sh" || true
#
# 1. git fetch origin main;
# 2. the version to test: the last commit on main that changed DO_SPRAWDZENIA.md
#    (entries are only added on top, so it is the commit of the newest entry);
# 3. git checkout of that commit (detached); pip install only when
#    pyproject.toml changed (the dependencies);
# 4. smoke test: the launcher imports;
# 5. any error or the time limit: back to the version before.
# 6. the newest entry goes to the news of this computer (co_nowego.py,
#    NEWS_FILE): AP says it once at the start - what is new, what to check.
# The result: PISAK2_RESULT (one JSON line), the log like aktualizuj.sh
# (prefix "pisak2:"); a failure is filed in ablelab-plany when a token exists.
#
# Never blocks the start: always exit 0.

set -u

CONF="${ABLELAB_CONF:-/etc/ablelab/aktualizacja.conf}"
[ -f "$CONF" ] && . "$CONF"
: "${PISAK2_DIR:=$HOME/pisak2-main}"
: "${PISAK2_BRANCH:=main}"
: "${PISAK2_NOTES:=DO_SPRAWDZENIA.md}"
: "${PISAK2_PYTHON:=$PISAK2_DIR/.venv/bin/python}"
: "${PISAK2_RESULT:=$HOME/.ablelab/pisak2_result.json}"
: "${LOG:=$HOME/.ablelab/aktualizacja.log}"
: "${NET_TIMEOUT:=30}"
: "${FETCH_TRIES:=6}"
: "${FETCH_WAIT:=10}"
: "${TOKEN_FILE:=/etc/ablelab/token}"
: "${NEWS_FILE:=$HOME/.ap/co_nowego_lokalne.json}"
: "${ISSUE_REPO:=jgrynczewski/ablelab-plany}"

mkdir -p "$(dirname "$LOG")" 2>/dev/null
line() { echo "$(date '+%Y-%m-%d %H:%M:%S') $1 pisak2: $2" >>"$LOG" 2>/dev/null; echo "$2"; }
log()   { line INFO "$*"; }
warn()  { line WARNING "$*"; }
error() { line ERROR "$*"; }
say() { command -v milena_say >/dev/null 2>&1 && milena_say "$1" >/dev/null 2>&1 & }

OLD=""; NEW=""; DEPS=0

# The result for AP and for checking: ok | rolled_back | no_change | no_network | skipped
save_result() {
    mkdir -p "$(dirname "$PISAK2_RESULT")" 2>/dev/null
    printf '{"time": "%s", "result": "%s", "commit": "%s"}\n' \
        "$(date '+%Y-%m-%dT%H:%M:%S')" "$1" "$(git -C "$PISAK2_DIR" rev-parse --short HEAD 2>/dev/null)" \
        >"$PISAK2_RESULT.tmp" 2>/dev/null && mv -f "$PISAK2_RESULT.tmp" "$PISAK2_RESULT" 2>/dev/null
}

# A failure goes to the log and, with a token, to ablelab-plany (REST, no gh)
raport() {
    warn "WYNIK: $1"
    [ -f "$TOKEN_FILE" ] || return 0
    token=$(cat "$TOKEN_FILE" 2>/dev/null)
    [ -n "$token" ] || return 0
    body=$(printf '**[Aktualizacja]** %s\n\n<!-- petla: {"rodzaj": "wydanie"} -->' "$2")
    GH_BOT_TOKEN="$token" python3 - "$ISSUE_REPO" "$1" "$body" <<'PY' 2>/dev/null || true
import json,os,sys,urllib.request
repo,title,body=sys.argv[1:4]
data=json.dumps({"title":title,"body":body,"labels":["z:radek","czeka-na-ciebie"]}).encode()
req=urllib.request.Request("https://api.github.com/repos/%s/issues"%repo,data=data,
    headers={"Authorization":"token %s"%os.environ["GH_BOT_TOKEN"],
             "Accept":"application/vnd.github+json","User-Agent":"ablelab-aktualizacja"})
urllib.request.urlopen(req,timeout=20).read()
PY
}

# The newest entry of DO_SPRAWDZENIA.md as a news item for AP (id pisak2-SHA,
# added once): "Co nowego" and the questions of "Do sprawdzenia"; the
# preparation is for the helper, not said
announce() {
    python3 - "$PISAK2_DIR/$PISAK2_NOTES" "$NEWS_FILE" "$(echo "$NEW" | cut -c1-7)" <<'PY'
# -*- coding: utf-8 -*-
import io, json, os, re, sys, datetime
notes, news, sha = sys.argv[1:4]
text = io.open(notes, encoding="utf-8").read()
entry = re.split(r"^## ", text, flags=re.M)[1]
paragraphs = [" ".join(p.split()) for p in entry.split("\n\n")[1:]]
new = [p for p in paragraphs if p.startswith(u"Co nowego:")]
# The list under "Do sprawdzenia:", also after a blank line and with blank
# lines between the points; it ends at the first other paragraph
checks, inside, blank = [], False, False
for line in entry.splitlines():
    if line.strip().startswith(u"Do sprawdzenia:"):
        inside, checks = True, []
    elif inside and re.match(r"\s*- ", line):
        checks.append(line.strip()[2:].strip())
    elif inside and line.strip() and checks and not blank:
        checks[-1] += " " + line.strip()
    elif inside and line.strip() and (checks or not blank):
        inside = False
    blank = not line.strip()
checks = [" ".join(c.split()) for c in checks]
said = u"Nowa wersja PISAKa do sprawdzenia."
if new:
    said += u" " + new[0]
if checks:
    said += u" Do sprawdzenia: " + u" ".join(u"%d. %s" % (n, c) for n, c in enumerate(checks, 1))
items = []
if os.path.exists(news):
    with io.open(news, encoding="utf-8") as f:
        items = json.load(f)
if any(i.get("id") == "pisak2-" + sha for i in items):
    sys.exit(0)
items.append({"id": "pisak2-" + sha, "data": datetime.date.today().isoformat(), "tekst": said})
if not os.path.isdir(os.path.dirname(news)):
    os.makedirs(os.path.dirname(news))
out = json.dumps(items, ensure_ascii=False, indent=1)
if isinstance(out, bytes):
    out = out.decode("utf-8")
with io.open(news + ".tmp", "w", encoding="utf-8") as f:
    f.write(out)
os.replace(news + ".tmp", news)
PY
}

deps() { PYTHONPATH= "$PISAK2_DIR/.venv/bin/pip" install --quiet -e "$PISAK2_DIR" >/dev/null 2>&1; }

# Back to the version before (and its dependencies, when they changed)
back() {
    [ -n "$OLD" ] || return 0
    git -C "$PISAK2_DIR" checkout --quiet --detach "$OLD" 2>/dev/null
    [ "$DEPS" = 1 ] && deps
    log "Cofnieto do $(echo "$OLD" | cut -c1-7)."
}

fail() {
    error "BLAD: $1"
    back
    raport "PISAK2: aktualizacja nieudana" "Nie udalo sie zainstalowac wersji PISAK2 do sprawdzenia ($(echo "$NEW" | cut -c1-7)): $1. Dziala poprzednia wersja."
    save_result rolled_back
    exit 0
}

on_time_limit() {
    trap '' TERM
    fail "limit czasu"
}
trap on_time_limit TERM

if [ ! -d "$PISAK2_DIR/.git" ]; then
    log "Brak $PISAK2_DIR - pomijam."
    exit 0
fi
if ! nm-online -q -t "$NET_TIMEOUT" >/dev/null 2>&1; then
    warn "Brak sieci - bez sprawdzania."
    save_result no_network
    exit 0
fi

attempt=1
until git -C "$PISAK2_DIR" fetch --quiet origin "$PISAK2_BRANCH" 2>/dev/null; do
    if [ "$attempt" -ge "$FETCH_TRIES" ]; then
        warn "Blad pobierania z origin/$PISAK2_BRANCH po $attempt probach."
        save_result no_network
        exit 0
    fi
    attempt=$((attempt+1)); sleep "$FETCH_WAIT"
done

NEW=$(git -C "$PISAK2_DIR" log -1 --format=%H "origin/$PISAK2_BRANCH" -- "$PISAK2_NOTES" 2>/dev/null)
OLD_NOW=$(git -C "$PISAK2_DIR" rev-parse HEAD 2>/dev/null)
if [ -z "$NEW" ]; then
    log "Na origin/$PISAK2_BRANCH nie ma $PISAK2_NOTES - bez zmian."
    save_result no_change
    exit 0
fi
if [ "$NEW" = "$OLD_NOW" ]; then
    log "Bez nowego wpisu do sprawdzenia ($(echo "$NEW" | cut -c1-7))."
    save_result no_change
    exit 0
fi
if [ -n "$(git -C "$PISAK2_DIR" status --porcelain --untracked-files=no)" ]; then
    warn "UWAGA: lokalne zmiany w $PISAK2_DIR - pomijam (zostaje stara wersja)."
    save_result skipped
    exit 0
fi

say "Instaluję nową wersję PISAKa."
OLD=$OLD_NOW
log "Nowy wpis do sprawdzenia: $(echo "$OLD" | cut -c1-7) -> $(echo "$NEW" | cut -c1-7)"
git -C "$PISAK2_DIR" checkout --quiet --detach "$NEW" 2>/dev/null || fail "git checkout"
if ! git -C "$PISAK2_DIR" diff --quiet "$OLD" "$NEW" -- pyproject.toml; then
    DEPS=1
    log "Zmienione zaleznosci (pyproject.toml) - pip install."
    deps || fail "pip install"
fi
( cd "$PISAK2_DIR" && PYTHONPATH= QT_QPA_PLATFORM=offscreen "$PISAK2_PYTHON" -c "import pisak.apps.launcher.app" ) \
    >/dev/null 2>&1 || fail "test dymny (import pisak.apps.launcher.app)"

trap '' TERM
log "WYNIK: Zainstalowano wersje do sprawdzenia $(echo "$NEW" | cut -c1-7)."
announce 2>/dev/null || warn "Nie udalo sie dopisac nowosci dla AP ($NEWS_FILE)."
save_result ok
exit 0
