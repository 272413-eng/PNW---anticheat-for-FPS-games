# Materiały porównawcze i praca nocna — 22.11.2026

> Zapis pilotażu laboratoryjnego. Ścieżki i stany z datowanych pomiarów odnoszą się do ówczesnego stanowiska. Instalację po sklonowaniu, publiczny eksport CS:DM i wymagania historycznego adaptera opisuje [instrukcja modułu](../README.md).

## Szybki start na obecnym komputerze

Stan po ostatnim przebiegu: 80 MP4 w raporcie (40 próbek i 40 długich POV), kolejka przerwana podczas 1080p60. Pierwszy mecz ma komplet 10 POV w 720p30, 720p60 i 1080p30; drugi komplet 10 POV w 720p30. Długie wyjścia zawierają żywe fragmenty po rozpoczęciu meczu, z pominięciem śmierci/rozłączeń. `complete_with_review` wymaga obejrzenia flag HUD. Dokładny cheater POV pozostaje niezweryfikowany.

Działa renderer Windows. Docker/WSLg uruchamia Steam i testy GPU, ale **nie wygenerował poprawnego MP4 z CS2**: [rzeczywisty wynik](../docker/headless/WSLG.md). Nie uruchamiać go jako zamiennika kolejki Windows.

1. Pozostaw komputer włączony, Steam zalogowany; nie uruchamiaj drugiego renderera na tej samej kopii gry. Gra otwiera własne okna, podgląd/przechwytywanie pulpitu nie jest potrzebne.
2. Odczytaj status i wznowienie z tego katalogu:

```powershell
Set-Location C:\PNW
.\scripts\Render-Demos.ps1 -Action GrantStatus
# Dopiero gdy worker_alive=false; to polecenie uruchamia grę:
.\scripts\Render-Grant.ps1 -Action Run -Games 5 -Hours 6 -Background
```

Gotowe zadania są sprawdzane i pomijane, niedokończone wznawiane z checkpointów. Nie trzeba pobierać źródeł ani archiwalnego klienta ponownie. Jeśli istnieje `data/grant-comparison/STOP.request`, kolejka odmówi startu; usuń wyłącznie ten znacznik dopiero po świadomej decyzji o wznowieniu i sprawdzeniu, że nie działa worker. Sześć godzin jest limitem pracy, nie gwarancją ukończenia.

```powershell
.\scripts\Render-Demos.ps1 -Action GrantStatus
.\scripts\Render-Demos.ps1 -Action GrantReport
.\scripts\Render-Demos.ps1 -Action GrantStop
```

Wyniki: `C:/PNW/data/grant-comparison/full/match-live`, krótkie próbki: `sample`, raport: `REPORT.md`, manifest: `manifest.jsonl`. Nowe uruchomienie w tle zapisuje logi `worker.stdout.log` i `worker.stderr.log`. Nie pomyl ich z zachowanymi wcześniejszymi `worker-v4.*`.

Ostatnia awaria: Windows chwilowo odmówił atomowej podmiany `live-metrics.json`. Poprawiono wspólny zapis JSON: osobny plik tymczasowy dla każdego zapisu i do sześciu prób podmiany z łącznym oczekiwaniem 1,55 s. Trwałe błędy nadal są zgłaszane; nie zignorowano kontroli miejsca ani błędów dysku. Dodano testy przejściowej/trwałej blokady, równoległych zapisów i innych błędów I/O. Po tej poprawce nie uruchomiono ponownie renderowania podczas udzielania instrukcji.

Sprawdzenie poprawki: 64 testy przeszły (`data/reports/tests-atomic-retry.log`); rzeczywisty `Render-Demos.ps1 -Action Plan` dla dodatniego DEM zwrócił `ready`. To potwierdza testy kodu i gotowość wejścia, nie nowy ukończony przebieg renderowania.

Użytkownik ponownie i jawnie zlecił uruchomienie renderowania: najpierw Docker, przy blokadzie cztery warianty na własnym komputerze. To nowsza decyzja od wcześniejszego zatrzymania testów. Uruchomiono rzeczywisty fallback Windows po nieudanym teście Vulkan/Xorg w lokalnym Docker Desktop. [Dokładny wynik Dockera i instrukcja na Linux](../docker/headless/README.md).

## Dane i kolejność

Katalog: **`C:/PNW/data/grant-comparison`**. `sample/` zawiera krótkie testy, `full/match-live/` wyniki przetwarzania całego źródłowego meczu do żywych fragmentów dziesięciu graczy po rozpoczęciu meczu. Nie utożsamiać 20-sekundowych próbek z pełnym eksportem meczu.

Najpierw jeden mecz źródłowo dodatni, 10 POV × 20 sekund × cztery warianty. Potem pięć kompletnych DEM × te same cztery warianty, z dodatnim meczem na początku. Każdy wariant jest renderowany natywnie w docelowej rozdzielczości; nie powstaje przez przeskalowanie wcześniejszego MP4.

| Wariant | Rozdzielczość | Natywne FPS | Wyjściowe FPS | H.264 CBR |
|---|---:|---:|---:|---:|
| 720p30 | 1280×720 | 32 | 30 | 3 Mb/s |
| 720p60 | 1280×720 | 64 | 60 | 4,5 Mb/s |
| 1080p30 | 1920×1080 | 32 | 30 | 6 Mb/s |
| 1080p60 | 1920×1080 | 64 | 60 | 9 Mb/s |

Dźwięk AAC 128 kb/s, bez interpolacji obrazu. 32→30 i 64→60 usuwa nadmiarowe klatki. Zmiana bitrate wraz z rozdzielczością/FPS jest częścią tego porównania, więc różnic nie można przypisywać wyłącznie rozdzielczości albo FPS. Próbki wybierają te same identyfikatory i zaplanowane zakresy ticków; po ewentualnych cięciach ładowania rzeczywiste granice mogą się różnić. Mapa segmentów jest w manifeście, a dokładne wyrównanie obrazu do eventów nie jest niezależnie potwierdzone.

Aktualne pełne eksporty zaczynają się od zdarzenia `round_announce_match_start` plus 64 ticki, nie od inicjalizacji/rozgrzewki DEM. Zdarzenie sprawdzono w każdym z pięciu wybranych źródeł. Dla dodatniego meczu: event 5090, minimalny tick 5154. Pierwsze podejście od ticka 128 wykryło nadmiar około 256 klatek na początku dema i zostało odrzucone przez kontrolę liczby klatek. Zachowano jego logi; nie dodano błędnych filmów do datasetu. Po zmianie rzeczywiście zakodowano poprawne fragmenty pełnego zadania. Polityka początku jest zapisana w `job.json` i manifeście; oryginalne pełne DEM pozostają bez zmian. Krótkie wcześniejsze porównania mogą zawierać fazę zakupów/rozgrzewkę i nie są dowodem widocznego oszustwa.

Mecz dodatni: `g151-n-20231226230442743902713`, Dust2, patch **13983 / CS2 1.39.8.3**, pełny DEM **73 096 808 B**, czas **1107,515625 s**. SHA-256: `beeacc50b744b38dedd60bd8ed97e8d014f41e239a1e9ca391f3cc699c3e8ace`. Źródłowe `val.csv`, wiersz 1250, `isCheater=1`, SHA `80af989fe3af54c9879008946100e045b987375fecab439e247d3093a8dc9984`. Pełny dowód i pozostałe wybrane DEM: `source-selection.json`.

To potwierdza **źródłową adnotację gracza w dokładnie tym meczu**. Zapis SteamID w CSV utracił precyzję, więc nie ma potwierdzonego przypisania etykiety do konkretnej kamery. Wszystkie MP4 mają `label=unlabeled`; dowód obecności oznaczonego cheatera w meczu jest zachowany osobno. Krótkie klipy mogą nie pokazywać oszustwa. Nie używać tego pilota jako gotowego nadzorowanego zbioru cheating/legit.

## Obsługa

Ze wspólnego punktu wejścia:

```powershell
cd C:\PNW
.\scripts\Render-Demos.ps1 -Action GrantStatus
.\scripts\Render-Demos.ps1 -Action GrantReport
.\scripts\Render-Demos.ps1 -Action GrantPackage
.\scripts\Render-Demos.ps1 -Action GrantStop
```

Status i Report nie uruchamiają gry. Package tworzy `comparison-pilot.zip` ze zwalidowanymi dotąd **krótkimi porównaniami**, oryginalnymi pełnymi DEM, dowodami CSV i przenośnym manifestem ze ścieżkami względnymi. Liczebność faktycznej zawartości to `package-summary.json`; raport zbiorczy może obejmować także później ukończone pełne eksporty poza paczką. Pełnych wyjść domyślnie nie duplikujemy w ZIP, aby nie podwajać setek GB. Jawna opcja Python `pnw.grant_report package --include-full` nadal sprawdza budżet kolekcji i wolny zapas dysku. Archiwum zawiera tylko ukończone i sprawdzone zadania. Gotowe pliki można wykorzystać na innych komputerach po rozpakowaniu, zgodnie z ograniczeniami etykiet i warunkami źródeł.

Uruchomienie lub wznowienie kolejki z kontrolą czasu:

```powershell
.\scripts\Render-Grant.ps1 -Action Run -Games 5 -Hours 6 -Background
```

Uruchomiona już kolejka blokuje drugą kopię. `Stop` zapisuje `STOP.request`; do świadomego wznowienia usuń tylko ten plik sygnałowy, gdy proces już nie pracuje. Wznowienie sprawdza ukończone pliki i ich hashe, zachowuje zmierzone czasy, pomija gotowe zadania i korzysta z checkpointów niedokończonych. Limit sześciu godzin to czas pracy kolejki, **nie obietnica ukończenia pięciu meczów we wszystkich wariantach**. Każde zadanie ma limit czterech godzin, dodatkowo obowiązuje pozostały czas całej kolejki. Przy limicie zachowywane są gotowe klipy.

## Wyniki i pomiary

- `REPORT.md` — czytelne, aktualizowane zestawienie faktycznie ukończonych wariantów.
- `report.json` — liczebność, długość, czas zadania i koszty do grantu.
- `manifest.jsonl` — kontrakt 0.2.0, SHA, profile, pseudonimy, grupy, zakresy segmentów i ograniczenia etykiet.
- `comparison-matrix.json` — kompletność czterech profili per gracz, zgodność zaplanowanych ticków i długości wyjść.
- `comparison-clean-manifest.jsonl` — podzbiór kompletnych czwórek profili bez flag małego ruchu z niezależnej kontroli CPU. Nadal wymaga przeglądu etykiet i synchronizacji.
- `state.json`, `live-metrics.json`, `results.json` — postęp i pomiary trwającego zadania.
- `machine.json` — sprzęt/system: RTX 5070 Ti 16 GB, około 34,18 GB RAM, 20 rdzeni fizycznych / 28 logicznych, sterownik 610.88.
- `sample/<zadanie>/collection-times.md` lub `full/<zadanie>/collection-times.md` — czas zbierania klatek per POV, osobno od czasu całego zadania.

Czas całego zadania obejmuje uruchomienie, ładowanie, seek, zbieranie, kodowanie, składanie i QC. Pomiar RAM jest próbkowaną co 5 sekund sumą RSS własnych procesów, może podwójnie uwzględniać współdzielone strony. GPU MiB dotyczy całego urządzenia. Dysk roboczy obejmuje kolekcję i movie klienta, także wcześniejsze wyniki tej kolekcji; nie obejmuje gry, źródłowego repozytorium i Dockera. Nie są to pomiary energii, private/commit RAM ani gwarantowane maksima. Czasy małych prób zawierają duże koszty stałe; do kosztorysu skali docelowej potrzebne są wyniki pełnych meczów i powtórzenia pomiarów.

## Przestrzeń i sprzątanie

Klient: `C:/PNW/data/cs2-workers/team-proof`, odizolowany od zwykłej instalacji Steam. Wspólne niezmienne pliki gry są hardlinkowane; ustawienia i movie są oddzielne. Renderer używa `-insecure`, zapisuje klatki gry przez `startmovie`, nie przechwytuje ekranu pulpitu.

Surowe przechwycenia są dzielone na fragmenty do 30 sekund i partie szacowane konserwatywnie na maksymalnie 24 GB. Gdy część zostanie zakodowana i w pełni zdekodowana, jej TGA/WAV są usuwane. Nieudane własne przechwycenia są odtwarzalne z zachowanego i sprawdzonego SHA oryginalnego DEM. Finalne MP4 i oryginały pozostają. Po ukończeniu pełnego zadania nadmiarowe MP4 pośrednie są usuwane dopiero po kontroli finalnych plików. [Zasady sprzątania](render-cleanup.md).

Osłona tej kolekcji: 350 GB z 30 GB zapasu, czyli zatrzymanie przy około 320 GB wyników + jej natywnych klatek. Poza nią trzeba uwzględnić około 35 GB gry, źródła i obrazy/cache Dockera. To osobna kolejka porównawcza, nie wznowienie pełnego pobierania XGuardian ani starszego zadania 300 GB.

Weryfikacja obejmuje rzeczywisty rozmiar i FPS, pełne dekodowanie MP4, ruch obrazu w klipach, SHA źródeł i wyników oraz próbki spójności HUD. Kontrola HUD jest heurystyką, nie niezależnym rozpoznawaniem tożsamości gracza. Wszystkie warianty, perspektywy i klipy danego meczu mają tę samą grupę; nie rozdzielać ich między train/test. Pominięcie rozgrzewki i odcinków dead/disconnected ogranicza interpretację czasu filmu jako czasu źródłowego DEM.

**Rzeczywisty wynik pierwszego porównania:** 40 MP4 × 20 s, 800 s obrazu w czterech profilach; pełny hash/decode/format i brak czarnych klatek. Niezależne pełne dekodowanie CPU w Dockerze (2 CPU / 4 GB limitu) trwało około 180,64 s dla wszystkich 40 plików. 26 przeszło wszystkie heurystyki, 14 otrzymało wyłącznie flagę sekwencji małego ruchu ≥2 s. Może to wynikać ze stania/fazy zakupów; flagi zachowano do oceny, nie uznano ich za zweryfikowane uszkodzenie ani automatycznie nie usunięto. Podzbiór pełnych czwórek bez tych flag zawiera **20 MP4 / 5 graczy**. Sama ta selekcja nie potwierdza obecności POV cheatera — dokładna tożsamość źródłowa nadal wymaga weryfikacji. W pełnej paczce zachowano wszystkie 40 POV oraz oryginalny DEM i adnotację meczu.

Paczka `comparison-pilot.zip` ma około 660 MB i zawiera też trzy źródłowe Parquet eventów odczytane przez kontener, bez deklarowania ich dokładnego wyrównania do klatek, oraz raport kontroli CPU. `grant-code.zip` to mała paczka kodu/instrukcji do przeniesienia na serwer; nie zawiera danych, plików gry, sekretów ani środowiska `.venv`. Faktyczne sumy SHA i walidacja paczki są w `package-receipt.json`, `package-validation.json` i `code-package-receipt.json`. Licznik pełnych eksportów sprawdzaj w bieżącym statusie; pierwszy długi MP4 gracza 1 (560,73 s) powstał już podczas pisania tej instrukcji, pozostałe POV były w trakcie renderowania. Nie jest to jeszcze komplet pełnego meczu w czterech profilach.

Grupa pilota jest wspólna dla meczu. Przed podziałem wielu meczów na train/test trzeba dodatkowo połączyć grupy wspólnych pseudonimów graczy, np. `pnw.core.assign_groups`; sam hash meczu nie gwarantuje rozdzielenia graczy pomiędzy zbiorami. Aktualny split to wyłącznie `pilot`.
