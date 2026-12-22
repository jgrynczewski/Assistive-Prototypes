# ablelab — narzędzia pętli pracy na komputerze użytkownika

Narzędzia „ostatniej mili" pętli (etap 3): `aktualizuj.sh` (auto-aktualizacja na starcie, P3.1), `analityk.py` (lokalny analityk logów, P3.3), `send_counters.py` (wysyłka liczników agentów AI, ablelab-plany #87), `aktualizuj_pisak2.sh` (PISAK2 w wersji do sprawdzenia), `uruchom_ap.sh` (start AP z zapisem w logu) i `zbierz_logi.py` (jedna oś czasu logów komputera, ablelab-plany #139).

## Co się stało → gdzie patrzeć

Najpierw: `python3 ablelab/zbierz_logi.py --od "2026-12-17 10:00" --do "10:30"` — wszystko z tego czasu w jednej osi (tylko odczyt).

| Co się stało | Gdzie patrzeć |
|---|---|
| AP zamarzło albo się zamknęło | `ap.log` (wyjątek, „pętla okien nie odpowiada”), `~/.ablelab/start.log` (kod zakończenia AP), `~/.ablelab/ap_wyjscie.log` (co AP wypisało) |
| AP uruchomione kilka razy | `~/.ablelab/start.log`: `start AP nr=2` i dalej to kolejne starty od włączenia komputera |
| Aktualizacja się nie udała albo trwała długo | `~/.ablelab/aktualizacja.log` (krok, czasy kroków, wolne miejsce), `~/.ablelab/build.log` (wyjście `docker compose`, starsze budowy w `build.log.1`…) |
| Kompan, gry, kreator nie odpowiadają | `docker logs ap-gra-kompan` (i inne kontenery); jedno kliknięcie po obu stronach: `zbierz_logi.py --od … --req <id>` (id z `req=` w `ap.log`) |
| Wiadomości, filmy (Wicero), IoT | `wicero.log`, `iot.log` w katalogu AP; hub IoT i serwer gier Unipress — ich kontenery w `zbierz_logi.py` |
| Komputer się wyłączył, uśpił, zabrakło pamięci, dysku, sieci | `journalctl` (w `zbierz_logi.py` same ważne wpisy) |

## Jednorazowo na komputerze (właściciel z Claude w rozmowie)

Tych kroków nie robi żaden program.

1. **Trwały `journald` z limitem:** w `/etc/systemd/journald.conf` ustawić `Storage=persistent` i `SystemMaxUse=200M`, potem `sudo systemctl restart systemd-journald`. Bez tego wpisy systemu znikają po wyłączeniu komputera.
2. **Dostęp do dziennika:** użytkownik w grupie `systemd-journal` (`sudo usermod -aG systemd-journal <użytkownik>`, działa po ponownym zalogowaniu), żeby `zbierz_logi.py` widział wpisy systemu.
3. **Skrypt startowy:** w `~/start_pisak.sh` zamiast `python ap.py` (razem z `cd` do katalogu AP):
   ```sh
   sh "$HOME/Assistive-Prototypes/ablelab/uruchom_ap.sh"
   ```
   Inny Python niż `python`: `PYTHON=python2 sh …/uruchom_ap.sh`.

## aktualizuj.sh — auto-aktualizacja na starcie (P3.1)

Wątek: [`ablelab-plany/watki/petla-pracy.md`](https://github.com/jgrynczewski/ablelab-plany/blob/main/watki/petla-pracy.md), etap 3.

`aktualizuj.sh` instaluje na komputerze użytkownika wersję, którą właściciel scalił do `main`, **przy najbliższym starcie** — bez połączeń przychodzących. Komputer sam pobiera wersję i sam może zgłosić wynik.

## Co robi

1. Czeka na sieć (`nm-online`, domyślnie 30 s); bez sieci — start bez aktualizacji.
2. Sprawdza AP i ap-gra: czy na `origin/main` jest nowsza wersja, którą da się zaciągnąć `--ff-only`. Lokalne zmiany albo rozjazd → pomija repo (zostaje stara wersja), zapisuje ostrzeżenie. Nieudany `git fetch` (sieć według NetworkManagera już jest, a GitHub jeszcze nie odpowiada) ponawia do 6 razy co 10 s (`FETCH_TRIES`, `FETCH_WAIT`).
3. Jeśli jest aktualizacja: mówi „Instaluję nowości", robi **kopię `dane-kompan`** (`~/kopie-kompan/`), `git merge --ff-only`. Kopia jest bez `nagrania/` (nagrania narratora, ponad 90% danych; robią się od nowa z tekstów). Plik zmieniony w trakcie kopiowania to wpis w logu, a nie błąd: Kompan wtedy działa.
4. Gdy zmienił się ap-gra: przebudowa obrazu (`docker compose build ap-gra`) i restart kontenerów (`docker compose up -d`).
5. **Testy dymne:** pliki AP zmienione przez tę aktualizację się kompilują (`python -m py_compile`, nie całe repo — są w nim pliki py3/w budowie, których AP nie używa), Kompan odpowiada na `/v1/kompan/health`.
6. **Przy każdym błędzie: cofnięcie** do poprzedniej wersji (`git reset --hard` + odbudowa starego obrazu) i zgłoszenie. Tak samo, gdy skończy się limit czasu (`timeout 180`): AP startuje dopiero po cofnięciu, więc start może wtedy potrwać dłużej.

**Wynik dla AP:** `~/.ablelab/update_result.json` (`ok`, `rolled_back`, `no_network`, `no_change` i licznik kolejnych startów bez połączenia). AP przy starcie mówi raz jedno zdanie przed „Co nowego” (`co_nowego.py` → `update_notice`): zainstalowano / nie udało się, działa poprzednia wersja / nie udało się sprawdzić nowości (to ostatnie najwyżej raz dziennie). Przy `no_change` cisza. Po 3 startach z rzędu bez połączenia (`NET_REPORT`) zgłoszenie do pętli (jak przy błędzie aktualizacji).

Zawsze kończy się `exit 0` — nic nie blokuje startu. Zmiany ustawień użytkownika są poza gitem (`parameters.local`, P3.0), więc `--ff-only` się nie wywraca.

## Wdrożenie (P3.2, właściciel)

Na początku `~/start_pisak.sh`, zaraz po `export`, przed startem gier i AP:

```sh
timeout 180 sh "$HOME/Assistive-Prototypes/ablelab/aktualizuj.sh" || true
```

Skrypt sam się „re-execuje" z kopii w `/tmp`, więc aktualizacja AP nie zmienia go w trakcie.

Opcjonalnie: konfiguracja w `/etc/ablelab/aktualizacja.conf` (patrz `aktualizacja.conf.example`) i token w `/etc/ablelab/token` (wąski, tylko Issues w `ablelab-plany`) — wtedy **nieudana** aktualizacja trafia też jako zgłoszenie `z:radek` z `czeka-na-ciebie`. Udana zostaje tylko w logu `~/.ablelab/aktualizacja.log`, bo każde zgłoszenie staje się w pętli propozycją do analizy. Bez tokenu wszystko zostaje w logu.

## Testy

- **Na sucho (bezpieczne, nic nie zmienia):**
  ```sh
  sh ablelab/aktualizuj.sh --dry-run
  ```
  Robi `git fetch` i wypisuje, co *zostałoby* zaktualizowane.
- **Cofnięcie (P3.2):** na gałęzi próbnej celowo zepsuta wersja (np. błąd składni w AP albo padający Kompan) — sprawdzić, że skrypt wykrywa i wraca do starej wersji, a właściciel dostaje zgłoszenie.

**Log:** `~/.ablelab/aktualizacja.log`, linie `data POZIOM aktualizacja: …` (jak reszta logów). Na starcie wersje i wolne miejsce, potem każdy krok, co przyszło w aktualizacji (liczba commitów i ich tytuły), na końcu czasy kroków. Wyjście `docker compose build`/`up` idzie do `~/.ablelab/build.log` (5 ostatnich budów); po błędzie i po limicie czasu jego ostatnie linie trafiają do logu. Zgłoszenie o błędzie podaje czasy kroków. Log obraca się przy 2 MB (5 plików).

## uruchom_ap.sh — start AP z zapisem w logu

Uruchamia AP (`python ap.py` w katalogu AP) i zapisuje w `~/.ablelab/start.log` start (numer startu od włączenia komputera, wersja, wolne miejsce) i koniec (kod zakończenia, sygnał, ile AP działało). To, co AP wypisze, idzie do `~/.ablelab/ap_wyjscie.log`. Oba pliki się obracają. Wdrożenie: wyżej, „Jednorazowo na komputerze”.

## zbierz_logi.py — jedna oś czasu (tylko odczyt)

```sh
python3 ablelab/zbierz_logi.py --od "2026-12-17 10:00" --do "10:30"
python3 ablelab/zbierz_logi.py --od "10:00" --req a1b2c3d4
```

Skleja po czasie: `ap.log`, `gra.log`, `wicero.log`, `iot.log` (także obrócone), `aktualizacja.log`, `start.log`, `docker logs` wszystkich kontenerów i ważne wpisy `journalctl` (start, wyłączenie, uśpienie, sieć, brak pamięci, dysk, błędy). Czas z dockera (UTC) przelicza na lokalny; ślad wyjątku zostaje pod swoją linią. `--req` pokazuje jedno zapytanie po stronie AP i usługi. Bez `--od` ostatnia godzina; `--bez-dockera`, `--bez-journala`. Niczego nie zmienia ani nie wysyła.

**Testy:** `python3 ablelab/test_zbierz_logi.py`.

## analityk.py — lokalny analityk logów (P3.3)

`analityk.py` (python3, składnia zgodna z python2) czyta logi z ostatniego okna czasowego, wyciąga **tylko sygnały techniczne** (błędy, ostrzeżenia, koszty), **anonimizuje** je i składa jeden wniosek, który trafia jako zgłoszenie `z:radek` do `ablelab-plany`. Nocny analityk pętli czyta je jak każde inne zgłoszenie.

**Prywatność:** nic z treści rozmów ani maili nie opuszcza komputera. Zbierane są wyłącznie linie poziomu WARNING/ERROR/CRITICAL i podsumowanie kosztów; e-maile, adresy URL z parametrami, identyfikatory rozmów oraz imiona i adresy z `osoby.json` (pola `imie`/`email`) są wymazywane. Pola opisowe (`opis`, `kto`) nie są używane do słownika, żeby nie ciąć pospolitych słów.

### Co robi
1. Okno czasowe z `~/.ablelab/analityk_stan.json` (od ostatniego uruchomienia; pierwszy raz ~18 h, z ograniczeniem do 48 h).
2. Zbiera: błędy/ostrzeżenia z logów AP (`wicero.log`, `gra.log`, `iot.log`, `ap.log`), z `docker logs --since` (Kompan, kreator, rysownik, serwer gier: linie usług `data POZIOM …` z ostrzeżeniami i błędami, inne linie wyglądające na błąd), sumę kosztów z `koszty.jsonl`.
3. Anonimizuje i grupuje w „podpisy" (bez czasów/liczb/id i `req=`), licząc wystąpienia, „powtarza się od N dni" i godzinę pierwszego i ostatniego wystąpienia w oknie.
4. **Brak błędów w oknie = cisza:** bez zapytania do AI i bez zgłoszenia (okno się przesuwa, kolejka i tak jest wysyłana).
5. Wniosek (tylko gdy są błędy): z osobnym kluczem API doprecyzowuje go AI (tani model, limit po stronie właściciela); bez klucza/offline — wniosek heurystyczny.
6. Wysyłka `z:radek` przez REST (bez `gh`, token `/etc/ablelab/token`). Bez sieci/tokenu payload ląduje w `~/.ablelab/kolejka/` i idzie przy następnym uruchomieniu.

7. **Licznik AI** (ablelab-plany #75): każda odpowiedź AI dopisuje swoje tokeny i koszt do sum dnia (`~/.ablelab/liczniki_dzien.json`); zakończone dni trafiają przy następnym uruchomieniu do `~/.ablelab/liczniki.jsonl`, jedna linia na dzień, w formacie liczników pętli (agent `user.log_analyst`, jak Kompan i kreator w ap-gra `tools/liczniki.py`). Same liczby; na serwer wysyła je `send_counters.py` (niżej).

Konfiguracja: `/etc/ablelab/analityk.conf` (patrz `analityk.conf.example`).

### Wdrożenie (właściciel)
- Osobny **klucz API z własnym limitem** w `/etc/ablelab/klucz-api` (żeby lokalny analityk nie zużywał limitu pętli).
- Wywołanie **w tle** na początku `start_pisak.sh` (żeby nie opóźniać startu AP), np.:
  ```sh
  ( python3 "$HOME/Assistive-Prototypes/ablelab/analityk.py" >/dev/null 2>&1 & )
  ```
- **Wyłączenie tematu (P3.4):** `sudo touch /etc/ablelab/analityk.off` — analityk cicho kończy, nic nie czyta ani nie wysyła. Usunięcie pliku włącza z powrotem.

### Testy
- **Na sucho (bezpieczne, nic nie zmienia, nie wysyła):**
  ```sh
  python3 ablelab/analityk.py --dry-run --no-ai
  ```
  Wypisuje skrót i treść zgłoszenia, które *zostałoby* wysłane.
- **Jednostkowe (offline, bez dockera i sieci):**
  ```sh
  python3 ablelab/test_analityk.py
  ```
  Działają też pod `python2.7` (zgodność składni z testem dymnym updatera).

## send_counters.py — wysyłka liczników agentów AI (ablelab-plany #87)

Raz na start komputera wysyła zakończone dni z plików `liczniki.jsonl` trzech agentów: Kompan (`~/ap-gra/dane-kompan/`), kreator (`~/ap-gra/dane/`), analityk logów (`~/.ablelab/`) na serwer (`POST <URL>/v1/counters`, nagłówek `X-Klucz`; serwer: repo `wicero`, `functions/liczniki_api.py`). Strona z wykresami czyta je z serwera.

- **Same liczby:** każda linijka składana ze znanych pól (`agent`, `day`, `model`, `tokens`, `usd`, `runs`, `done`, `time`, `quality`), nic z rozmów.
- **Adres i klucz** w `/etc/ablelab/counters.conf` (patrz `counters.conf.example`). Bez pliku nic nie jest wysyłane.
- **Stan:** ostatni wysłany dzień na agenta w `~/.ablelab/counters_sent.json`. Brak sieci albo błąd serwera: dni czekają do następnego startu (serwer nie dubluje dnia). Dzień odrzucony przez serwer jako błędny jest pomijany, żeby nie blokował następnych.
- Python 2.7 i 3, sama biblioteka standardowa; zawsze `exit 0`, nic nie blokuje AP.

**Wdrożenie (właściciel):** plik `/etc/ablelab/counters.conf` z `URL` i `KEY` oraz w `start_pisak.sh`, obok analityka:
```sh
( python3 "$HOME/Assistive-Prototypes/ablelab/send_counters.py" >/dev/null 2>&1 & )
```

**Testy:** `python3 ablelab/send_counters.py --dry-run` (wypisuje, co zostałoby wysłane, nic nie zmienia); jednostkowe offline: `python3 ablelab/test_send_counters.py`.

## aktualizuj_pisak2.sh — PISAK2 w wersji do sprawdzenia

PISAK2 (`gitlab.com/fuw_software/pisak2`, `main`) zmienia się u użytkownika **tylko wtedy, gdy ktoś poprosi o test**: znakiem jest nowy wpis w `DO_SPRAWDZENIA.md` na `main` (wpis znaczy „sprawdźcie `main` w tej chwili”, można go dopisać w dowolnym momencie). Bez nowego wpisu nic się nie zmienia, nawet gdy `main` poszedł dalej: między testami użytkownik pisze na wersji, która mu się nie zmienia pod ręką, a każda nowa przychodzi z opisem (decyzja właściciela 2026-12-22).

1. `git fetch` w `~/pisak2-main` (`PISAK2_DIR`); bez sieci — bez zmian.
2. Wersja do sprawdzenia: ostatni commit na `origin/main`, który zmienił `DO_SPRAWDZENIA.md` (wpisy tylko dochodzą na górze, więc to commit najnowszego wpisu). Ta sama co teraz — nic nie robi. Lokalne zmiany w repo — pomija.
3. `git checkout` tego commita; `pip install -e .` tylko, gdy zmienił się `pyproject.toml`.
4. Test dymny: `import pisak.apps.launcher.app`.
5. Błąd albo limit czasu: powrót do poprzedniej wersji i zgłoszenie (jak `aktualizuj.sh`, z tokenem).
6. Udało się: najnowszy wpis trafia do nowości tego komputera (`~/.ap/co_nowego_lokalne.json`, id `pisak2-SHA`) i AP mówi go raz przy starcie: „Nowa wersja PISAKa do sprawdzenia. Co nowego: … Do sprawdzenia: 1. … 2. …”. „Przygotowanie” jest dla osoby pomagającej i nie jest czytane.

Wynik: `~/.ablelab/pisak2_result.json` (`ok`, `rolled_back`, `no_change`, `no_network`, `skipped`), log w `~/.ablelab/aktualizacja.log` z przedrostkiem `pisak2:`. Zawsze `exit 0`.

**Kafel PISAK2 w AP:** `uruchom_pisak2.sh` uruchamia PISAK2 z `~/pisak2-main`, a gdy go nie ma (brak `.venv`) — starą kopię `~/pisak2/run_pisak2.sh`. Start (z wersją) i koniec (kod, czas) idą do `~/.ablelab/start.log`.

**Wdrożenie:** PISAK2 w `~/pisak2-main` (klon `main`, `python3 -m venv .venv`, `.venv/bin/pip install -e .`), a w `~/start_pisak.sh` zaraz po `aktualizuj.sh`:

```sh
timeout 120 sh "$HOME/Assistive-Prototypes/ablelab/aktualizuj_pisak2.sh" || true
```

**Testy:** `python3 ablelab/test_aktualizuj_pisak2.py` (prawdziwy git z lokalnym „origin”, bez sieci).
