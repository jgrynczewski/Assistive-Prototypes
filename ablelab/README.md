# ablelab — narzędzia pętli pracy na komputerze użytkownika

Narzędzia „ostatniej mili" pętli (etap 3): `aktualizuj.sh` (auto-aktualizacja na starcie, P3.1), `analityk.py` (lokalny analityk logów, P3.3) i `send_counters.py` (wysyłka liczników agentów AI, ablelab-plany #87).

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

## analityk.py — lokalny analityk logów (P3.3)

`analityk.py` (python3, składnia zgodna z python2) czyta logi z ostatniego okna czasowego, wyciąga **tylko sygnały techniczne** (błędy, ostrzeżenia, koszty), **anonimizuje** je i składa jeden wniosek, który trafia jako zgłoszenie `z:radek` do `ablelab-plany`. Nocny analityk pętli czyta je jak każde inne zgłoszenie.

**Prywatność:** nic z treści rozmów ani maili nie opuszcza komputera. Zbierane są wyłącznie linie poziomu WARNING/ERROR/CRITICAL i podsumowanie kosztów; e-maile, adresy URL z parametrami, identyfikatory rozmów oraz imiona i adresy z `osoby.json` (pola `imie`/`email`) są wymazywane. Pola opisowe (`opis`, `kto`) nie są używane do słownika, żeby nie ciąć pospolitych słów.

### Co robi
1. Okno czasowe z `~/.ablelab/analityk_stan.json` (od ostatniego uruchomienia; pierwszy raz ~18 h, z ograniczeniem do 48 h).
2. Zbiera: błędy/ostrzeżenia z logów AP (`wicero.log`, `gra.log`, `iot.log`, `ap.log`), błędy z `docker logs --since` (Kompan, kreator, rysownik, serwer gier), sumę kosztów z `koszty.jsonl`.
3. Anonimizuje i grupuje w „podpisy" (bez czasów/liczb/id), licząc wystąpienia i „powtarza się od N dni".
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
