# ablelab — auto-aktualizacja na starcie (pętla pracy, P3.1)

Wątek: [`ablelab-plany/watki/petla-pracy.md`](https://github.com/jgrynczewski/ablelab-plany/blob/main/watki/petla-pracy.md), etap 3.

`aktualizuj.sh` instaluje na komputerze Radka wersję, którą właściciel scalił do `main`, **przy najbliższym starcie** — bez połączeń przychodzących. Komputer sam pobiera wersję i sam może zgłosić wynik.

## Co robi

1. Czeka na sieć (`nm-online`, domyślnie 30 s); bez sieci — start bez aktualizacji.
2. Sprawdza AP i ap-gra: czy na `origin/main` jest nowsza wersja, którą da się zaciągnąć `--ff-only`. Lokalne zmiany albo rozjazd → pomija repo (zostaje stara wersja), zapisuje ostrzeżenie.
3. Jeśli jest aktualizacja: mówi „Instaluję nowości", robi **kopię `dane-kompan`** (`~/kopie-kompan/`), `git merge --ff-only`.
4. Gdy zmienił się ap-gra: przebudowa obrazu (`docker compose build ap-gra`) i restart kontenerów (`docker compose up -d`).
5. **Testy dymne:** pliki AP zmienione przez tę aktualizację się kompilują (`python -m py_compile`, nie całe repo — są w nim pliki py3/w budowie, których AP nie używa), Kompan odpowiada na `/v1/kompan/health`.
6. **Przy każdym błędzie: cofnięcie** do poprzedniej wersji (`git reset --hard` + odbudowa starego obrazu) i zgłoszenie.

Zawsze kończy się `exit 0` — nic nie blokuje startu. Zmiany ustawień użytkownika są poza gitem (`parameters.local`, P3.0), więc `--ff-only` się nie wywraca.

## Wdrożenie (P3.2, właściciel)

Na początku `~/start_pisak.sh`, zaraz po `export`, przed startem gier i AP:

```sh
timeout 180 sh "$HOME/Assistive-Prototypes/ablelab/aktualizuj.sh" || true
```

Skrypt sam się „re-execuje" z kopii w `/tmp`, więc aktualizacja AP nie zmienia go w trakcie.

Opcjonalnie: konfiguracja w `/etc/ablelab/aktualizacja.conf` (patrz `aktualizacja.conf.example`) i token bota w `/etc/ablelab/token` (wąski, tylko Issues) — wtedy wynik trafia też jako zgłoszenie `z:radek` w `ablelab-plany` (błąd dostaje `czeka-na-ciebie`). Bez tokenu działa, tylko loguje lokalnie do `~/.ablelab/aktualizacja.log`.

## Testy

- **Na sucho (bezpieczne, nic nie zmienia):**
  ```sh
  sh ablelab/aktualizuj.sh --dry-run
  ```
  Robi `git fetch` i wypisuje, co *zostałoby* zaktualizowane.
- **Cofnięcie (P3.2):** na gałęzi próbnej celowo zepsuta wersja (np. błąd składni w AP albo padający Kompan) — sprawdzić, że skrypt wykrywa i wraca do starej wersji, a Radek dostaje zgłoszenie.
