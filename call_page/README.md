# Strona rozmowy wideo w AP

Strona, którą usługa `wicero_calls.py` podaje przeglądarce na `127.0.0.1` (ablelab-plany #80, etap 3): „Dzwoni X. Odebrać?” z NIE / TAK, a po odebraniu obraz rozmowy.

- `index.html`, `call.js`: strona (zwykły JavaScript, bez nowszej składni).
- `livekit-client.umd.js`: biblioteka LiveKit dla przeglądarki, wersja 2.26.3, licencja Apache-2.0, z https://cdn.jsdelivr.net/npm/livekit-client@2.26.3/dist/livekit-client.umd.js (bez zmian). W repo, żeby rozmowa nie zależała od zewnętrznej strony z plikami.

Podgląd bez API: `python3 wicero_calls.py --demo` (dzwoni raz jako „Test”).
