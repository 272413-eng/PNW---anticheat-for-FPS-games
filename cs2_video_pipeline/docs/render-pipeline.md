# Pipeline DEM → 10 perspektyw MP4

> Zapis pilotażu laboratoryjnego. Ścieżki i stany z datowanych pomiarów odnoszą się do ówczesnego stanowiska. Instalację po sklonowaniu, publiczny eksport CS:DM i wymagania historycznego adaptera opisuje [instrukcja modułu](../README.md).

Aktualizacja sprzątania: [render-cleanup.md](render-cleanup.md). Dodano plan i jawne usuwanie natywnych plików pośrednich przez `Clean-RenderCache.ps1` / `Render-Demos.ps1 -Action Cleanup` oraz sprzątanie własnych niedokończonych przechwyceń po awarii. Nie usuwa to oryginalnych DEM ani zapisanych MP4.

Punkt wejścia: `scripts/Render-Demos.ps1` lub `python -m pnw.render_pipeline`.
Domyślny wynik: `C:/PNW/data/rendered/<nazwa_dema>__<12_znaków_SHA256>/`,
10 osobnych filmów 1280×720, H.264/AAC, 30 FPS. Każdy film zawiera żywe
fragmenty jednego gracza, także rozgrzewkę. Śmierć i rozłączenie są pomijane.
Render odbywa się przez natywny `startmovie` CS2, bez przechwytywania pulpitu.

## Uruchomienie

Z katalogu `C:/PNW`, najpierw plan bez pobierania i uruchamiania gry:

```powershell
.\scripts\Render-Demos.ps1 -Action Plan -InputPath C:\PNW\data\full_demo_pilot\demos
```

Cały katalog, po kolei, ze wznawianiem i pracą niezależną od rozmowy:

```powershell
.\scripts\Render-Demos.ps1 -Action Run -InputPath C:\PNW\data\full_demo_pilot\demos -Background
```

Można podać pojedynczy DEM zamiast katalogu. Kolejka nie uruchamia równolegle
dwóch klientów na tej samej kopii gry. Powtórzenie polecenia wznawia zapisane
fragmenty; gotowe zadania sprawdza po hashach bez ponownego renderowania.
Nowa treść pod taką samą nazwą dostaje osobny katalog dzięki SHA-256.

Krótkie sprawdzenie wszystkich 10 kamer (osobny katalog `__probe10s`):

```powershell
.\scripts\Render-Demos.ps1 -Action Run -InputPath C:\dema\mecz.dem -ProbeSeconds 10 -Background
```

To test fragmentów, nie eksport całego meczu. Wstępna analiza całego DEM
i mapowania graczy jest taka sama jak przy pełnym renderze.

Sam plan z rozpisaniem żywych fragmentów, bez uruchamiania gry:

```powershell
.\scripts\Render-Demos.ps1 -Action Run -InputPath C:\dema\mecz.dem -PrepareOnly
```

Stan kolejki i kontrola gotowego katalogu:

```powershell
.\scripts\Render-Demos.ps1 -Action Status
.\scripts\Render-Demos.ps1 -Action Verify -InputPath C:\PNW\data\rendered\KATALOG_WYNIKOWY
# Opcjonalne powtórzenie pełnego dekodowania wszystkich plików:
.\scripts\Render-Demos.ps1 -Action Verify -InputPath C:\PNW\data\rendered\KATALOG_WYNIKOWY -Deep
```

Komputer musi pozostać włączony i nieuśpiony, Steam zalogowany. Nie zamykaj
archiwalnego CS2 w trakcie zbierania. Inne aplikacje nie trafiają do filmu,
ale obciążenie GPU może spowolnić pracę. Każdy kolejny POV uruchamia nowe okno
gry. Pipeline nie zmienia ustawień zasilania.

## Dobór i pobieranie wersji

`pnw/render_jobs.py` odczytuje oryginalny FileHeader DEM, sprawdza kompletność
komend do Stop/FileInfo i SHA-256. Wersja jest wybierana po `patch_version`,
nie po nazwie pliku, dacie meczu ani przypuszczalnym Build ID.

`configs/cs2-historical-versions.json` zawiera przypiętą parę manifestów:
depot 2347770 (dane wspólne) i 2347771 (Windows), App 730. Jedna kopia buildu
jest używana przez wszystkie pasujące dema. Zapis gry musi znajdować się
w skonfigurowanym `archive_root`, obok zwykłej instalacji Steam.

Brakujący build można pobrać poleceniem pierwszego planu, z opcją `-Download`
w zwykłym terminalu, bez `-Background`:

```powershell
.\scripts\Render-Demos.ps1 -Action Run -InputPath C:\dema\mecz.dem -Download -SteamUser TWOJ_LOGIN
```

Pipeline wywołuje zainstalowany DepotDownloader dla obu dokładnych manifestów,
ze sprawdzaniem plików `-validate`. Hasło i Steam Guard wpisuje użytkownik
bezpośrednio w terminalu narzędzia; nie trafiają do konfiguracji pipeline'u.
Sesja klienta Steam nie jest automatycznie sesją DepotDownloader.
Jeśli Steam nie wyda manifestu, zadanie zapisuje błąd i zachowuje częściowe pliki.
Obsługę manifestów i uwierzytelniania opisuje
[dokumentacja DepotDownloader](https://github.com/SteamRE/DepotDownloader#usage).

**Nie wdrożono automatycznego odgadywania ani scrapowania historycznych manifestów
SteamDB.** Nieznana wersja wymaga jednorazowego dodania wpisu do katalogu.
Nie wystarcza sam Steam Build ID. Obecnie 13983 ma komplet manifestów;
13976 i 13978 są rozpoznawane, ale nadal brakuje ich par manifestów.

Każdy build potrzebuje też wpisu `configs/render-profiles.json`:

- dokładny SHA-256 `game/csgo/bin/win64/client.dll`;
- sprawdzony adapter kamery, 64 tick/s i wzorce wczytywania dla map
  w słowniku `loading_references` (wzorzec to szary crop 140×115 px,
  x=1105..1244, y=40..154 z czystego ekranu wczytywania przy 1280×720);
- potwierdzenie `verified` i opis próby.

Sprawdzony adapter `dec2023_spectator_bridge` działa tylko dla jednej sygnatury
DLL. W pamięci izolowanego procesu `-insecure` kieruje polecenie do istniejącego
dispatchera kamery. **Nie wolno przenosić jego adresów do innego buildu.**
Adapter `native_spec_player` jest dostępny dla buildów z działającą komendą,
lecz nowy hash/profil trzeba najpierw sprawdzić na krótkiej próbie i kamerach.
Samo zgodne `steam.inf` nie dowodzi poprawnego POV.

Aktualnie sprawdzony jest build 1.39.8.3 / patch 13983. Inne patche są zatrzymywane
jako `needs_version`, `needs_manifests` lub `needs_adapter`. Wzorzec emblematu
jest obecnie sprawdzony dla Dust2; inne mapy otrzymują `needs_loading_reference`.
Wzorców nie wolno zamieniać między mapami. Pozostałe gotowe
zadania w kolejce są przetwarzane. To jawna granica obecnej automatyzacji.

## Kolejne etapy i wznowienie

1. Kontrola nagłówka, kompletności i hasha wejścia; wybór manifestów i profilu.
2. Ponowne użycie lokalnego buildu albo pobranie obu depotów; kontrola
   `steam.inf`, obecności mapy i hasha DLL.
3. Izolowana kopia DEM w `_input/demo.dem`. Oryginał i jego sidecar nie są
   zmieniane. `job.json` przypina ścieżki, źródło, wersję i parametry.
4. demoparser2 tworzy Parquet z życiem, teamem i uchwytem kontrolera.
   Gracz jest identyfikowany przez Steam ID; zmiana `user_id` lub kontrolera
   po reconnect nie tworzy nowego gracza. Steam ID zachowuje precyzję uint64.
   Jeśli znaleziono inną liczbę niż 10 ludzkich graczy, pipeline zgłasza
   `needs_players`; nie wybiera sam zastępców ani botów.
5. Plan żywych fragmentów do 45 sekund, z 4 tickami na ustawienie kamery
   i 2 tickami ochrony przed śmiercią. Fragmenty krótsze niż 16 ticków są pomijane;
   granice wyrównane do 2 ticków z co najmniej 2 tickami między klipami.
6. HLAE `mirv_cmd` wykonuje harmonogram na wątku renderowania z obsługą
   przekroczonych ticków. Gra eksportuje TGA/WAV przy 32 FPS; w tle FFmpeg
   NVENC tworzy klipy 30 FPS, a PyAV dekoduje każdą ich klatkę.
   Surowe klatki danego klipu są usuwane dopiero po tym sprawdzeniu.
7. Po awarii gry kolejne podejście zbiera wyłącznie niegotowe fragmenty.
   Domyślnie maksymalnie 30 prób, w tym 3 porażki bez postępu. Blokady plikowe
   chronią kolejkę, wynik i wspólny klient. Nie zamykamy innych instalacji CS2.
8. Po zebraniu wszystkich kamer detektor logo usuwa wczytywanie z początku
   każdej sesji. Oryginalne klipy są zachowane. Zbyt długie/niejasne wczytywanie
   zatrzymuje czyszczenie do przeglądu.
9. Składanie dziesięciu MP4, pełne dekodowanie NVDEC, liczenie klatek,
   hash każdego pliku, mapowanie ticków na klatki wyjściowe i próbkowanie HUD.

HUD jest testem spójności obrazu nazwy, nie OCR i nie niezależnym dowodem
tożsamości. Flagi (np. zmiana koloru połówki) dają `complete_with_review`:
filmy są gotowe i zdekodowane, lecz próbki wymagają obejrzenia. `complete`
oznacza brak takich flag. Żadne etykiety cheating nie są tworzone.

## Pliki i metryki

- `01_nazwa.mp4` … `10_nazwa.mp4` — po jednej perspektywie.
- `GOTOWE.txt`, `pipeline-result.json` — wynik, hashe i ewentualne flagi HUD.
- `pipeline-state.json` — etap, próby i czytelny powód zatrzymania.
- `manifest.json` — gracz, Steam ID, kontroler w przedziale ticków, ścieżki,
  liczba klatek, usunięte wczytywanie, offsety w filmie i walidacja.
- `collection-times.md`, `collection-metrics.json` — czas filmu / czas zebrania.
- `pov-audit.json`, `_work/*review*.png` — próbki do przeglądu.
- `_work/` — fragmenty MP4, harmonogramy, logi; umożliwiają wznowienie.

Metryka zebrania liczy czas od pierwszego uruchomienia gry dla gracza do
zaobserwowania zapisu jego ostatniego fragmentu (polling około 0,5 s).
Obejmuje ładowanie, skoki, przerwy i ponowienia. Nie obejmuje późniejszego
składania/czyszczenia i kontroli końcowego MP4. Dane są zapisywane w manifeście,
bez odtwarzania dat z samych godzin. W krótkiej próbie rozruch klienta dominuje
nad zbieraniem; jej tempa nie wolno przeliczać wprost na cały mecz.

## Środowisko i testy

Windows x64, Python 3.11 i pakiety z `requirements.lock.txt`, zalogowany Steam,
archiwalny CS2, HLAE 2.153.1, NVIDIA z NVENC/NVDEC. Domyślnie co najmniej
50 GiB wolnego na dysku gry i wyniku; przed nowym pobieraniem 90 GiB.
Progi są w `configs/render-pipeline.json`. Nie jest to ścisły limit zajętości:
TGA/WAV mogą być duże; przy przekroczeniu progu job zatrzymuje się z postępem.
Klatki z nieudanych podejść są zachowywane do diagnostyki.

```powershell
.venv\Scripts\python -m unittest discover -s tests -v
```

Testy obejmują dobór dokładnego patcha, brak manifestów/adaptera, odrzucenie złego
DLL, obcięte DEM, izolację wejścia, reconnect, cache analiz, integralność
wyników i kompletność audytu. Próba natywna musi dodatkowo przejść na realnej grze.

3 listopada 2026 wykonano rzeczywisty test nowego punktu wejścia na Dust2:
10 perspektyw po 10 s planowanego obrazu (około 7–9 s po usunięciu
wczytywania). Wszystkie 10 MP4 mają 30 FPS, przeszły pełne dekodowanie
i próbkowanie HUD bez flag. Wynik:
`data/rendered/g161-n-20240103233204733122351_de_dust2__13d185da420a__probe10s/`.
Wcześniejszy pełny komplet 10 POV jest w `data/full-demo-10pov/`.
Nowa orkiestracja została sprawdzona na krótkich fragmentach; nie uruchamiano
ponownie całego meczu ani pobierania innego buildu w ramach tego testu.
