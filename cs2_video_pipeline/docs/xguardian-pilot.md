# Centrum XGuardian: do 10 GB DEM z dodatnią etykietą → MP4

> Zapis pilotażu laboratoryjnego. Ścieżki i stany z datowanych pomiarów odnoszą się do ówczesnego stanowiska. Instalację po sklonowaniu, publiczny eksport CS:DM i wymagania historycznego adaptera opisuje [instrukcja modułu](../README.md).

Punkt wejścia: **`C:/PNW/scripts/XGuardian-Pilot.ps1`**. Konfiguracja: `configs/xguardian-pilot.json`. Nowe pliki pozostają na C, w `C:/PNW/XGuardian-Pilot`. Starsze kolekcje i ich znaczniki Stop pozostają bez zmian.

```powershell
cd C:\PNW
.\scripts\XGuardian-Pilot.ps1 -Action Plan
.\scripts\XGuardian-Pilot.ps1 -Action Run -Background
.\scripts\XGuardian-Pilot.ps1 -Action Status
.\scripts\XGuardian-Pilot.ps1 -Action Stop
.\scripts\XGuardian-Pilot.ps1 -Action Resume -Background
```

`Run` pobiera i wybiera próbkę, sprawdza warunki, następnie uruchamia istniejący `Render-Demos.ps1` na katalogu wybranych dem. Proces centrum pracuje w tle, a renderer jest jego nadzorowanym procesem potomnym, więc nie potrzebuje drugiego `-Background`. Nie należy równocześnie uruchamiać osobnej kolejki renderera na tych samych wejściach/kliencie. Ponowne `Run -Background` wykrywa działający proces centrum. Po restarcie komputera potrzebne jest ręczne `Run` lub `Resume`; brak autostartu.

## Co oznacza 10 GB i warunek cheatera

- Limit wybranych, unikalnych DEM: **10 000 000 000 B**. Liczymy całe oryginalne pliki po rozpakowaniu, nie transfer sieciowy ani rozmiary ZIP. Nie docinamy meczów i nie dopisujemy wypełniaczy dla uzyskania równej liczby bajtów.
- Próbka jest gotowa przy **9,8–10 GB** kompletnych dem i przynajmniej jednym dokładnie dopasowanym meczu ze źródłowym `isCheater=1`. Dolny próg daje miejsce na granice całych plików. Nie ma gwarancji, że suma dowolnych pełnych DEM wyniesie dokładnie 10 GB.
- Przed znalezieniem dodatniego meczu pozostałe pliki mogą zająć najwyżej 9 GB: **1 GB rezerwy** służy do dobrania meczu z dodatnią etykietą. Plik niemieszczący się w limicie jest pomijany.
- Etykiety pochodzą z trzech małych tabel wynikowych XGuardian. Weryfikowane są ich SHA-256 i receipts zakresowej ekstrakcji ZIP. Używa się wyłącznie kolumny `isCheater`, nigdy predykcji modelu ani nazw katalogów typu `Wallhack_and_Aimbot`.
- Dopasowanie odbywa się po **pełnym identyfikatorze meczu** w oryginalnej nazwie DEM; nie po samym dniu czy mapie. Dodatni DEM musi być Source2, przejść kontrolę struktury i pełny odczyt członka źródłowego.
- Źródłowe SteamID w tabelach zapisano jako liczby zmiennoprzecinkowe z utratą cyfr. Potwierdzamy zatem obecność źródłowo oznaczonego gracza **w konkretnym meczu**, zachowując jego oryginalną referencję, plik CSV, hash i numer wiersza. **Nie przypisujemy zaokrąglonego ID konkretnemu graczowi ani nie oznaczamy wszystkich POV jako cheating.** Do wiarygodnej etykiety konkretnego filmu potrzeba dokładnych ID/listy źródłowej lub dodatkowej weryfikacji. Etykiety źródła są `imported_unverified`, a typ oszustwa pozostaje nieokreślony.
- Jeśli limit przeszukiwania zostanie osiągnięty bez dodatniego meczu, wynik to `sample_incomplete`; render nie ruszy. Samo 10 GB danych nie spełnia warunku.

## Limity miejsca i transferu

Raw to jeden strumień TAR/Zstandard, dlatego wybór 10 GB DEM może wymagać dodatkowego transferu na dane poprzedzające wybrane mecze. Nowa konfiguracja ma ograniczenie **20 GB zachowanego prefiksu skompresowanego źródła**, łącznie między wznowieniami, oraz **40 GB na cały katalog acquisition** (archiwa + DEM + tymczasowe pliki + raporty). Nie uruchamia pełnego pobierania 585 GB i nie pobiera paczki 22 GB z kodem/eksperymentami. Fragmenty z istniejącego cache na C są ponownie używane po kontroli hasha.

Dotychczasowy budżet **300 GB** pozostaje osłoną całego centrum podczas renderu. Monitor liczy katalog pilota i katalog natywnych klatek aktualnego archiwalnego klienta CS2, który znajduje się poza katalogiem pilota. Przy osiągnięciu progu z **10 GB zapasu** zatrzymuje własny proces renderujący i jego potomków oraz osierocony CS2 należący do tego zadania. Nie zamyka zwykłej instalacji Steam/CS2. Sprawdzenie odbywa się około raz na sekundę, więc jest to osłona z zapasem, a nie systemowa quota filesystemu. Zachowywane są zweryfikowane MP4 i checkpointy; wznowienie nie omija budżetu. Wciąż obowiązują także progi wolnego miejsca istniejącego renderera.

Render tworzy domyślnie **10 POV na mecz**, 1280×720, 30 FPS. Jego klatki TGA/WAV, klipy MP4 i finalne MP4 mogą zajmować wielokrotnie więcej niż wejściowe DEM. 10 GB wejść nie gwarantuje ukończenia wszystkich filmów w 300 GB. Limit może zakończyć pracę wcześniej, z częściowym wynikiem. Zainstalowany wcześniej klient gry, narzędzia i wcześniejsze kolekcje nie są ponownie wliczane jako nowe pliki tego pilota.

## Oddzielne etapy i sprawdzenie renderera

```powershell
# Tylko wybranie/pobranie DEM:
.\scripts\XGuardian-Pilot.ps1 -Action Fetch -Background

# Render gotowej próbki po przejściu kontroli rozmiaru i etykiet:
.\scripts\XGuardian-Pilot.ps1 -Action Render -Background

# Krótki test 10 perspektyw, dopiero gdy próbka jest gotowa:
.\scripts\XGuardian-Pilot.ps1 -Action Render -ProbeSeconds 10 -Background

# Przygotowanie harmonogramów bez uruchamiania gry:
.\scripts\XGuardian-Pilot.ps1 -Action Render -PrepareOnly

# Sprawdzenie zapisanych wyników:
.\scripts\XGuardian-Pilot.ps1 -Action Verify
```

Centrum wywołuje rzeczywisty plik `scripts/Render-Demos.ps1`, przekazując `InputPath` z kolekcji i wygenerowany `render-config.json`. Pozostałe ustawienia pochodzą z istniejącego `configs/render-pipeline.json`. Dokładny wybór buildu, mapy, hasha DLL i adaptera kamery pozostaje w obecnym rendererze. Nie zakłada się, że wszystkie historyczne wersje działają na jednym kliencie.

Aktualnie sprawdzony jest patch **13983 + Dust2**. Dla innych kombinacji możliwe są `needs_manifests`, `needs_version`, `needs_loading_reference`, `needs_adapter`. Gotowe zadania są wykonywane, pozostałe raportowane; centrum pokazuje wtedy `render_needs_attention`. Automatyczne pobieranie historycznych klientów Steam i interaktywne logowanie nie są włączane przez centrum w tle. Szczegóły i ręczne przygotowanie: [render-pipeline.md](render-pipeline.md).

## Gdzie sprawdzać wynik

- `pilot-state.json`: etap centrum i ostatni wynik.
- `background-job.json`, `pilot-*.log`, `pilot.log`: proces w tle i logi.
- `acquisition/sample.json`: rozmiar DEM, liczba plików, liczba dodatnich meczów, dokładne referencje źródłowe i `sample_ready`.
- `acquisition/job.json`: postęp źródła, transfer i powód zatrzymania.
- `acquisition/demos/CS2/<wersja>/`: całe DEM posortowane po oryginalnym `patch_version`.
- `acquisition/manifest.jsonl`, `versions.csv`: pochodzenie, SHA-256, CRC i kontrola struktury; manifest jest odświeżany na końcu lub checkpointach.
- `videos/<demo + hash>/`: wyniki i checkpointy `Render-Demos.ps1`.
- `dataset-manifest.jsonl`: po zakończeniu pobierania powiązanie DEM, dowodów źródłowych i istniejących wyników renderowania według SHA-256. Etykieta całego dema pozostaje `unlabeled`; dodatnie adnotacje mają własny zakres gracz–mecz.

`sample_complete` oznacza gotową próbkę, **nie koniec całego archiwum raw**. `sample_incomplete` nie jest sukcesem warunku cheatera. `render_complete` dotyczy zakończonego uruchomienia rendererów; przy `ProbeSeconds` są to wyłącznie krótkie próby, jawnie oznaczone w stanie i manifeście.

## Sprawdzone lokalnie

- 37 testów projektu przeszło po integracji. Nowe testy obejmują limit pełnych DEM, rezerwę na dodatni mecz, blokadę przy braku cheatera, źródłowe pole zamiast predykcji, nienadawanie etykiety wszystkim graczom, ponowne uruchomienie bez transferu i przekazanie parametrów do istniejącego skryptu.
- Wykonano prawdziwy `Render-Demos.ps1 -Action Plan` przez nowe centrum na czterech rzeczywistych DEM z cache. Wynik: 13983/Dust2 gotowy, 13983/Inferno wymaga wzorca mapy, 13976 i 13978 wymagają manifestów. Raport: `data/reports/xguardian-pilot-render-integration.json`.
- Uruchomiono nowe `Run -Background`. Pobieranie docelowych 10 GB jest procesem trwającym; faktyczny bieżący rozmiar i warunek dodatniego meczu sprawdzać w `Status`. Nie deklarować ukończenia całej próbki, dopóki `sample_ready` nie jest prawdziwe.
- Znaleziono i zweryfikowano pełny dodatni DEM **`g151-n-20231226230442743902713_de_dust2.dem`**, patch 13983. Dowód: źródłowy `val.csv`, wiersz 1250, `isCheater=1`; hash CSV `80af989fe3af54c9879008946100e045b987375fecab439e247d3093a8dc9984`. Hash całego DEM: `beeacc50b744b38dedd60bd8ed97e8d014f41e239a1e9ca391f3cc699c3e8ace`. Kontrola SHA/struktury przeszła, a rzeczywisty plan renderera zwrócił `ready`. To potwierdza warunek dodatniego meczu według źródła; ukończenie całej próbki nadal zależy od uzyskania docelowego rozmiaru. Raport: `data/reports/xguardian-pilot-validation.json`.
- Dwa dodatkowe testy po pełnym przebiegu 37 testów sprawdziły blokadę wywołania renderera przy niegotowej próbce i zatrzymywanie wyłącznie własnego procesu renderującego po sygnale Stop. Łącznie 39 różnych testów przeszło, w tym 16 testów integracji centrum/renderera po ostatnich zmianach.
