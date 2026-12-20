#!/bin/sh
# Krok auto-aktualizacji na starcie komputera uzytkownika (petla pracy, P3.1).
#
# Wola go start_pisak.sh na samym poczatku, PRZED startem AP i gier:
#   timeout 180 sh "$HOME/Assistive-Prototypes/ablelab/aktualizuj.sh" || true
#
# Co robi, gdy na main czeka nowa (scalona przez wlasciciela) wersja:
#   1. czeka na siec,          4. przebudowa obrazu ap-gra i restart kontenerow,
#   2. kopia danych Kompana,   5. testy dymne (AP: kompilacja; ap-gra: health),
#   3. git merge --ff-only,    6. przy bledzie: cofniecie do poprzedniej wersji.
# Wynik idzie do logu. Only a failure is also filed as an issue in ablelab-plany (when a token exists).
# The log: one line "date LEVEL aktualizacja: ..." (ablelab-plany watki/logi.md),
# the time of every step, the output of docker compose in BUILD_LOG (the last
# BUILD_KEEP builds), its last lines in the log after a failure; rotated.
#
# Zasady: nic nie blokuje startu (zawsze konczy sie exit 0), zmiany uzytkownika
# sa poza gitem (parameters.local, P3.0), a przy jakimkolwiek bledzie wraca
# sprawdzona, stara wersja.

set -u

# --- re-exec z kopii: aktualizacja AP nie zmieni skryptu w trakcie dzialania ---
if [ -z "${ABLELAB_REEXEC:-}" ]; then
    tmp=$(mktemp /tmp/ablelab-aktualizuj.XXXXXX) || exit 0
    if cp "$0" "$tmp"; then
        ABLELAB_REEXEC=1; export ABLELAB_REEXEC
        # The time limit (timeout 180) stops the whole group: wait for the copy,
        # it goes back to the old version first (on_time_limit), then AP starts
        trap : TERM
        sh "$tmp" "$@"; rc=$?
        rm -f "$tmp"
        exit $rc
    fi
    rm -f "$tmp" 2>/dev/null
    exit 0
fi

# --- konfiguracja (domyslne wartosci, nadpisywane przez plik konf.) ---
CONF="${ABLELAB_CONF:-/etc/ablelab/aktualizacja.conf}"
[ -f "$CONF" ] && . "$CONF"

: "${BRANCH:=main}"
: "${AP_DIR:=$HOME/Assistive-Prototypes}"
: "${APGRA_DIR:=$HOME/ap-gra}"
: "${DANE_DIR:=$HOME/ap-gra/dane-kompan}"
: "${KOPIE_DIR:=$HOME/kopie-kompan}"
: "${LOG:=$HOME/.ablelab/aktualizacja.log}"
: "${NET_TIMEOUT:=30}"
: "${KOMPAN_HEALTH:=http://127.0.0.1:8768/v1/kompan/health}"
: "${KREATOR_HEALTH:=http://127.0.0.1:8767/v1/kreator/health}"
: "${TOKEN_FILE:=/etc/ablelab/token}"
: "${ISSUE_REPO:=jgrynczewski/ablelab-plany}"
# Network up for NetworkManager is not always enough for GitHub (DNS, the
# first connection): a failed fetch is retried FETCH_TRIES times, FETCH_WAIT s apart
: "${FETCH_TRIES:=6}"
: "${FETCH_WAIT:=10}"
# The result for AP (co_nowego.py says it once at the start); after
# NET_REPORT failed checks in a row - an issue
: "${RESULT_FILE:=$HOME/.ablelab/update_result.json}"
: "${NET_REPORT:=3}"
# Output of docker compose build/up, one file per build (build.log is the newest)
: "${BUILD_LOG:=$HOME/.ablelab/build.log}"
: "${BUILD_KEEP:=5}"
: "${TAIL_LINES:=20}"
# The log rotates at LOG_MAX_KB, LOG_KEEP old files
: "${LOG_MAX_KB:=2048}"
: "${LOG_KEEP:=5}"

DRYRUN=0
[ "${1:-}" = "--dry-run" ] && DRYRUN=1

mkdir -p "$(dirname "$LOG")" "$(dirname "$BUILD_LOG")" 2>/dev/null

# rotate FILE MAX_KB KEEP: FILE -> FILE.1 -> ... -> FILE.KEEP when it has
# MAX_KB or more (0: always, e.g. before every build)
rotate() {
    [ -f "$1" ] || return 0
    if [ "$2" -gt 0 ]; then
        size=$(wc -c <"$1" 2>/dev/null) || return 0
        [ "$((size / 1024))" -ge "$2" ] || return 0
    fi
    i=$3
    while [ "$i" -gt 1 ]; do
        [ -f "$1.$((i-1))" ] && mv -f "$1.$((i-1))" "$1.$i" 2>/dev/null
        i=$((i-1))
    done
    mv -f "$1" "$1.1" 2>/dev/null
}
rotate "$LOG" "$LOG_MAX_KB" "$LOG_KEEP"

line() { echo "$(date '+%Y-%m-%d %H:%M:%S') $1 aktualizacja: $2" >>"$LOG" 2>/dev/null; echo "$2"; }
log()   { line INFO "$*"; }
warn()  { line WARNING "$*"; }
error() { line ERROR "$*"; }
say() { command -v milena_say >/dev/null 2>&1 && milena_say "$1" >/dev/null 2>&1 & }

# stan do raportu i cofania
AP_OLD=""; APGRA_OLD=""; APGRA_UPDATED=0; BACKUP=""
STARTED=$(date +%s)
STEP="czekanie na siec"; STEP_STARTED=$STARTED; STEPS=""

# A new step: the time of the one before goes to STEPS
begin_step() {
    STEPS="${STEPS:+$STEPS, }$STEP $(( $(date +%s) - STEP_STARTED ))s"
    STEP="$1"; STEP_STARTED=$(date +%s)
    log "Krok: $STEP"
}
# The times of the steps so far, the current one too (for the log and the issue)
step_times() {
    now=$(date +%s)
    echo "${STEPS:+$STEPS, }$STEP $((now - STEP_STARTED))s; razem $((now - STARTED))s"
}

# --- pomocnicze -------------------------------------------------------------

# Czy repo ma nowa wersje na origin/BRANCH, ktora da sie zaciagnac ff-only?
# Echuje: "none" | "update" | "dirty" | "diverged" | "error"
stan_repo() {
    dir="$1"
    [ -d "$dir/.git" ] || { echo error; return; }
    ( cd "$dir" || exit 1
      [ -n "$(git status --porcelain)" ] && { echo dirty; exit 0; }
      git fetch --quiet origin "$BRANCH" 2>/dev/null || { echo error; exit 0; }
      local_sha=$(git rev-parse HEAD 2>/dev/null)
      remote_sha=$(git rev-parse "origin/$BRANCH" 2>/dev/null)
      [ -z "$remote_sha" ] && { echo error; exit 0; }
      [ "$local_sha" = "$remote_sha" ] && { echo none; exit 0; }
      if git merge-base --is-ancestor HEAD "origin/$BRANCH" 2>/dev/null; then
          echo update
      else
          echo diverged
      fi )
}

# stan_repo for both repos; a failed check ("error") is retried
# (FETCH_TRIES, FETCH_WAIT). Sets ap_stan and apgra_stan.
check_repos() {
    ap_stan=$(stan_repo "$AP_DIR")
    apgra_stan=$(stan_repo "$APGRA_DIR")
    attempt=1
    while [ "$attempt" -lt "$FETCH_TRIES" ] && { [ "$ap_stan" = error ] || [ "$apgra_stan" = error ]; }; do
        warn "Blad sprawdzania (AP=$ap_stan ap-gra=$apgra_stan), proba $attempt z $FETCH_TRIES - ponawiam za ${FETCH_WAIT}s."
        sleep "$FETCH_WAIT"
        attempt=$((attempt+1))
        [ "$ap_stan" = error ]    && ap_stan=$(stan_repo "$AP_DIR")
        [ "$apgra_stan" = error ] && apgra_stan=$(stan_repo "$APGRA_DIR")
    done
}

# The result for AP: ok | rolled_back | no_network | no_change (one JSON line,
# written whole). "no_change" keeps a result AP may not have said yet (ok /
# rolled_back). Failed checks in a row are counted; at NET_REPORT - an issue.
save_result() {
    result="$1"
    [ "$DRYRUN" = 1 ] && return 0
    previous=""; net_failures=0
    if [ -f "$RESULT_FILE" ]; then
        previous=$(sed -n 's/.*"result": *"\([a-z_]*\)".*/\1/p' "$RESULT_FILE" 2>/dev/null)
        net_failures=$(sed -n 's/.*"net_failures_in_row": *\([0-9][0-9]*\).*/\1/p' "$RESULT_FILE" 2>/dev/null)
        [ -n "$net_failures" ] || net_failures=0
    fi
    if [ "$result" = no_change ] && { [ "$previous" = ok ] || [ "$previous" = rolled_back ]; }; then
        return 0
    fi
    if [ "$result" = no_network ]; then
        net_failures=$((net_failures+1))
    else
        net_failures=0
    fi
    mkdir -p "$(dirname "$RESULT_FILE")" 2>/dev/null
    printf '{"time": "%s", "result": "%s", "net_failures_in_row": %s}\n' \
        "$(date '+%Y-%m-%dT%H:%M:%S')" "$result" "$net_failures" >"$RESULT_FILE.tmp" 2>/dev/null \
        && mv -f "$RESULT_FILE.tmp" "$RESULT_FILE" 2>/dev/null
    if [ "$result" = no_network ] && [ "$net_failures" -eq "$NET_REPORT" ]; then
        raport "Aktualizacja: brak polaczenia $net_failures starty z rzedu" "Przy $net_failures kolejnych startach nie udalo sie sprawdzic nowosci (brak sieci albo polaczenia z GitHubem). Stara wersja dziala." "z:radek"
    fi
}

krotki_sha() { ( cd "$1" && git rev-parse --short HEAD 2>/dev/null ); }

# Free space in MB where the data is (HOME)
free_mb() { df -Pk "$HOME" 2>/dev/null | awk 'NR==2 {print int($4/1024)}'; }

# What an update brings: the number of commits and their titles (at most 10)
log_changes() {
    count=$( cd "$2" && git rev-list --count "$3..HEAD" 2>/dev/null )
    log "Zmiany $1: ${count:-?} commitow."
    ( cd "$2" && git log --format='%h %s' -n 10 "$3..HEAD" 2>/dev/null ) | while IFS= read -r change; do
        log "  $1: $change"
    done
}

# docker compose build ap-gra + up -d in APGRA_DIR; the output to BUILD_LOG
# (the build before goes to BUILD_LOG.1)
build_up() {
    rotate "$BUILD_LOG" 0 "$BUILD_KEEP"
    { echo "=== $(date '+%Y-%m-%d %H:%M:%S') $1, ap-gra $(krotki_sha "$APGRA_DIR")"
      ( cd "$APGRA_DIR" && docker compose build ap-gra && docker compose up -d ); } >"$BUILD_LOG" 2>&1
}

# The last lines of the build output to the log (after a failure)
log_build_tail() {
    [ -f "$BUILD_LOG" ] || return 0
    error "Ostatnie linie $BUILD_LOG:"
    tail -n "$TAIL_LINES" "$BUILD_LOG" 2>/dev/null | while IFS= read -r out; do
        line INFO "  | $out" >/dev/null
    done
}

# Cofniecie do stanu sprzed aktualizacji i odtworzenie starego kontenera.
cofnij() {
    warn "COFAM do poprzedniej wersji."
    [ -n "$AP_OLD" ]    && ( cd "$AP_DIR"    && git reset --hard "$AP_OLD"    >/dev/null 2>&1 )
    [ -n "$APGRA_OLD" ] && ( cd "$APGRA_DIR" && git reset --hard "$APGRA_OLD" >/dev/null 2>&1 )
    if [ "$APGRA_UPDATED" = 1 ]; then
        build_up "cofniecie" || error "Odbudowa poprzedniej wersji ap-gra nie przeszla ($BUILD_LOG)."
    fi
}

# Zgloszenie o wyniku: zawsze do logu, a gdy jest token - do ablelab-plany.
raport() {
    tytul="$1"; tresc="$2"
    warn "WYNIK: $tytul"
    [ -f "$TOKEN_FILE" ] || return 0
    token=$(cat "$TOKEN_FILE" 2>/dev/null)
    [ -n "$token" ] || return 0
    # Posted from the owner's account, so the body starts with who wrote it.
    body=$(printf '**[Aktualizacja]** %s\n\n<!-- petla: {"rodzaj": "wydanie"} -->' "$tresc")
    # REST (bez gh): utworz zgloszenie z etykietami z:radek i (gdy blad) czeka-na-ciebie.
    # Token idzie przez srodowisko, nie przez argumenty (nie widac go w ps).
    GH_BOT_TOKEN="$token" python3 - "$ISSUE_REPO" "$tytul" "$body" "$3" <<'PY' 2>/dev/null || true
import json,os,sys,urllib.request
token=os.environ["GH_BOT_TOKEN"]
repo,title,body,labels=sys.argv[1:5]
data=json.dumps({"title":title,"body":body,"labels":labels.split(",")}).encode()
req=urllib.request.Request("https://api.github.com/repos/%s/issues"%repo,data=data,
    headers={"Authorization":"token %s"%token,"Accept":"application/vnd.github+json",
             "User-Agent":"ablelab-aktualizacja"})
urllib.request.urlopen(req,timeout=20).read()
PY
}

# timeout (start_pisak.sh) ran out: never silent and never half updated
on_time_limit() {
    trap '' TERM
    error "PRZERWANE przez limit czasu, krok: $STEP. Czasy krokow: $(step_times)."
    [ "$STEP" = "przebudowa ap-gra" ] && log_build_tail
    [ -n "$BACKUP" ] && rm -f "$BACKUP.part"
    [ -n "$AP_OLD$APGRA_OLD" ] && cofnij
    raport "Aktualizacja nieudana: limit czasu" "Aktualizacja nie zmiescila sie w limicie czasu (krok: $STEP). Dziala poprzednia wersja. Czasy krokow: $(step_times)." "z:radek,czeka-na-ciebie"
    save_result rolled_back
    exit 0
}
trap on_time_limit TERM

# The copy of Kompan's data to $BACKUP. Without nagrania/ (the narrator's
# recordings, over 90% of the data): they are made from the texts again.
# Kompan works meanwhile, so "file changed as we read it" (tar exit code 1) is
# normal - only a real error (2 and more) stops the update.
backup_data() {
    name=$(basename "$DANE_DIR")
    errors=$(tar czf "$BACKUP.part" --anchored --exclude="$name/nagrania" \
        -C "$(dirname "$DANE_DIR")" "$name" 2>&1); rc=$?
    [ -n "$errors" ] && warn "Kopia danych, tar ($rc): $(echo "$errors" | head -n 3 | tr '\n' ' ')"
    if [ "$rc" -le 1 ] && mv -f "$BACKUP.part" "$BACKUP"; then
        return 0
    fi
    rm -f "$BACKUP.part"
    return 1
}

# --- start ------------------------------------------------------------------

log "Start: AP=$(krotki_sha "$AP_DIR") ap-gra=$(krotki_sha "$APGRA_DIR") wolne_MB=$(free_mb)"

# 1. siec
if ! nm-online -q -t "$NET_TIMEOUT" >/dev/null 2>&1; then
    warn "Brak sieci po ${NET_TIMEOUT}s - start bez aktualizacji."
    save_result no_network
    exit 0
fi

begin_step "sprawdzanie nowosci"
check_repos
log "Stan: AP=$ap_stan ap-gra=$apgra_stan"

# ostrzezenia o lokalnych zmianach / rozjezdzie (nie przerywamy, pomijamy repo)
for pair in "AP:$ap_stan" "ap-gra:$apgra_stan"; do
    name=${pair%%:*}; st=${pair#*:}
    case "$st" in
        dirty)    warn "UWAGA: $name ma lokalne zmiany - pomijam (zostaje stara wersja)." ;;
        diverged) warn "UWAGA: $name rozjechane z origin/$BRANCH - pomijam." ;;
        error)    warn "UWAGA: $name - blad sprawdzania (np. brak sieci) - pomijam." ;;
    esac
done

# czy jest cokolwiek do zrobienia?
if [ "$ap_stan" != update ] && [ "$apgra_stan" != update ]; then
    log "Nic do aktualizacji."
    if [ "$ap_stan" = error ] || [ "$apgra_stan" = error ]; then
        save_result no_network
    else
        save_result no_change
    fi
    exit 0
fi

if [ "$DRYRUN" = 1 ]; then
    [ "$ap_stan" = update ]    && log "DRY-RUN: AP     $(krotki_sha "$AP_DIR") -> $(cd "$AP_DIR" && git rev-parse --short origin/$BRANCH)"
    [ "$apgra_stan" = update ] && log "DRY-RUN: ap-gra $(krotki_sha "$APGRA_DIR") -> $(cd "$APGRA_DIR" && git rev-parse --short origin/$BRANCH)"
    log "DRY-RUN: koniec, nic nie zmieniono."
    exit 0
fi

say "Instaluje nowosci. Chwileczke."

# 2. kopia danych Kompana
if [ -d "$DANE_DIR" ]; then
    begin_step "kopia danych"
    mkdir -p "$KOPIE_DIR" 2>/dev/null
    BACKUP="$KOPIE_DIR/dane-kompan-$(date '+%Y-%m-%d-%H%M').tgz"
    if backup_data; then
        log "Kopia danych: $BACKUP"
    else
        error "BLAD kopii danych - przerywam, nie aktualizuje."
        raport "Aktualizacja nieudana: kopia danych" "Nie udalo sie zrobic kopii dane-kompan, aktualizacja wstrzymana. Zostala stara wersja. Czasy krokow: $(step_times)." "z:radek,czeka-na-ciebie"
        save_result rolled_back
        exit 0
    fi
fi

# 3. zapamietaj stare wersje i zrob ff-merge
begin_step "pobranie nowej wersji"
[ "$ap_stan" = update ]    && AP_OLD=$(cd "$AP_DIR" && git rev-parse HEAD)
[ "$apgra_stan" = update ] && APGRA_OLD=$(cd "$APGRA_DIR" && git rev-parse HEAD)

if [ "$ap_stan" = update ]; then
    if ! ( cd "$AP_DIR" && git merge --ff-only "origin/$BRANCH" >/dev/null 2>&1 ); then
        error "BLAD: AP merge --ff-only"; cofnij
        raport "Aktualizacja nieudana: AP merge" "git merge --ff-only AP nie przeszedl. Cofnieto do poprzedniej wersji. Czasy krokow: $(step_times)." "z:radek,czeka-na-ciebie"
        save_result rolled_back
        exit 0
    fi
fi
if [ "$apgra_stan" = update ]; then
    if ! ( cd "$APGRA_DIR" && git merge --ff-only "origin/$BRANCH" >/dev/null 2>&1 ); then
        error "BLAD: ap-gra merge --ff-only"; cofnij
        raport "Aktualizacja nieudana: ap-gra merge" "git merge --ff-only ap-gra nie przeszedl. Cofnieto. Czasy krokow: $(step_times)." "z:radek,czeka-na-ciebie"
        save_result rolled_back
        exit 0
    fi
    APGRA_UPDATED=1
fi
[ -n "$AP_OLD" ]    && log_changes AP "$AP_DIR" "$AP_OLD"
[ -n "$APGRA_OLD" ] && log_changes ap-gra "$APGRA_DIR" "$APGRA_OLD"

# 4. przebudowa obrazu ap-gra i restart kontenerow (gdy ap-gra sie zmienil)
if [ "$APGRA_UPDATED" = 1 ]; then
    begin_step "przebudowa ap-gra"
    if ! build_up "aktualizacja"; then
        error "BLAD: ap-gra build/up"; log_build_tail; cofnij
        raport "Aktualizacja nieudana: ap-gra build" "Przebudowa obrazu ap-gra albo restart kontenerow nie przeszly. Cofnieto. Czasy krokow: $(step_times)." "z:radek,czeka-na-ciebie"
        save_result rolled_back
        exit 0
    fi
fi

# 5. testy dymne
begin_step "testy dymne"
bledy=""
# AP: kompilujemy tylko pliki, ktore ta aktualizacja zmienila (plus ap.py i
# reader.py dla pewnosci). NIE cale repo - sa w nim pliki py3 / w budowie
# (np. controllers/tv/base.py, modules/unipress_client.py), ktore pod
# python2 sie nie kompiluja, a AP ich nie uzywa.
if [ "$ap_stan" = update ] && [ -n "$AP_OLD" ]; then
    zmienione=$( cd "$AP_DIR" && git diff --name-only "$AP_OLD" HEAD -- '*.py' 2>/dev/null )
    for f in ap.py reader.py $zmienione; do
        [ -f "$AP_DIR/$f" ] || continue
        if ! ( cd "$AP_DIR" && python -m py_compile "$f" >/dev/null 2>&1 ); then
            bledy="AP: plik $f nie kompiluje sie"; break
        fi
    done
fi
if [ -z "$bledy" ] && [ "$APGRA_UPDATED" = 1 ]; then
    i=0; ok=0
    while [ "$i" -lt 15 ]; do
        if curl -fsS --max-time 5 "$KOMPAN_HEALTH" >/dev/null 2>&1; then ok=1; break; fi
        i=$((i+1)); sleep 2
    done
    [ "$ok" = 1 ] || bledy="Kompan nie odpowiada na $KOMPAN_HEALTH"
fi

if [ -n "$bledy" ]; then
    error "BLAD testu dymnego: $bledy"; cofnij
    raport "Aktualizacja nieudana: test dymny" "Po aktualizacji test dymny nie przeszedl ($bledy). Cofnieto do poprzedniej, sprawdzonej wersji. Czasy krokow: $(step_times)." "z:radek,czeka-na-ciebie"
    save_result rolled_back
    exit 0
fi

# 6. sukces (from here the limit changes nothing)
trap '' TERM
opis="Zainstalowano nowa wersje przy starcie."
[ -n "$AP_OLD" ]    && opis="$opis AP: $(echo "$AP_OLD" | cut -c1-7) -> $(krotki_sha "$AP_DIR")."
[ -n "$APGRA_OLD" ] && opis="$opis ap-gra: $(echo "$APGRA_OLD" | cut -c1-7) -> $(krotki_sha "$APGRA_DIR")."
log "OK: $opis"
log "Czasy krokow: $(step_times). Wolne_MB=$(free_mb)"
# Success stays in the local log only: every issue becomes a proposal in the work
# loop, so only failures (raport above) are filed.
log "WYNIK: Aktualizacja OK"
save_result ok
exit 0
