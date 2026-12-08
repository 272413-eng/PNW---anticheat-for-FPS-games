# Pipeline wideo CS2

Moduł służy do pozyskiwania dem, odtwarzania ich w zgodnej wersji gry, przygotowania MP4 i pomiaru ruchu kamery. Jeśli masz już film, możesz od razu przejść do [ekstrakcji cech](#cechy-ruchu-z-własnego-mp4). Wyniki pilota i zakres wkładu Szymona Woźniaka zebrano w [podsumowaniu](PODSUMOWANIE.md).

## Instalacja i pierwszy test

Polecenia poniżej wykonuj **z katalogu `cs2_video_pipeline`**. Na Windowsie używaliśmy 64-bitowego Pythona 3.11. Środowisko tej części ma własne zależności.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
.\.venv\Scripts\python.exe -m pnw plan
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

Plan małego pilota powinien pokazać 12 plików i 123 219 449 bajtów wejścia. Testy korzystają m.in. z lokalnego serwera HTTP i sztucznych dem. Do obu poleceń wystarczy CPU. Do odczytu plików Parquet służy PyArrow, wideo dekoduje PyAV, a binarny FFmpeg do normalizacji dostarcza `imageio-ffmpeg`.

| Co uruchamiasz | Dodatkowe wymagania |
|---|---|
| Odczyt DEM, planowanie, manifesty | Python z podstawowego pliku zależności, zgodny format DEM |
| Nagranie przez CS:DM | Windows, Steam, zgodna instalacja CS2, CS Demo Manager z CLI i skonfigurowanym eksportem FFmpeg |
| Odtwarzanie historyczne w laboratorium | Oddzielna kopia dokładnego buildu CS2, HLAE 2.153.1, NVIDIA z NVENC/NVDEC oraz lokalny adapter kamery dla patcha 13983 |
| Cechy z MP4 | OpenCV i SciPy dla Lucas–Kanade. RAFT wymaga dodatkowo PyTorch, torchvision, CUDA oraz wag |

## Nagranie fragmentu DEM do MP4

1. Zainstaluj CS Demo Manager, uruchom go raz i skonfiguruj CS2. Włącz jego CLI zgodnie z instrukcją producenta. W PowerShellu sprawdź `csdm video --help`. Twoja wersja musi udostępniać parametry rozdzielczości, FPS i eksportu FFmpeg. [Instalacja CLI](https://cs-demo-manager.com/docs/cli#installation) · [Ustawienia wideo](https://cs-demo-manager.com/docs/guides/video)
2. Sprawdź w grze, czy wybrana wersja CS2 odtwarza dany mecz i mapę. Przygotuj ścieżkę DEM i zakres ticków. Przy demie 64 tick/s fragment długości 640 ticków trwa 10 sekund.
3. Uruchom skrypt. Automatycznie zleci analizę DEM, następnie nagranie przez CS:DM z wyłączonym X-ray. Po zakończeniu wypisze ścieżkę do MP4.

```powershell
$demo = 'C:\dema\mecz.dem'
.\scripts\Render-Clip.ps1 -InputPath $demo -StartTick 1200 -EndTick 1840 -Width 1920 -Height 1080 -Fps 60 -Plan
.\scripts\Render-Clip.ps1 -InputPath $demo -StartTick 1200 -EndTick 1840 -Width 1920 -Height 1080 -Fps 60
```

| Parametr | Znaczenie |
|---|---|
| `-StartTick`, `-EndTick` | Początek domyślnie 0. Przy pominięciu końca skrypt odczytuje ostatni tick pełnego DEM przy użyciu środowiska Pythona modułu. |
| `-Width`, `-Height` | Wymiary nagrania. Domyślnie 1280×720. CS:DM wymaga minimum 800×600, a skrypt dla H.264 wymaga parzystych wymiarów. |
| `-Fps` | Liczba klatek na sekundę przekazana do nagrywania. Domyślnie 30. Faktycznie dostępne tryby zależą od klienta gry i konfiguracji. |
| `-PlayerSteamId` | Opcjonalny dokładny 17-cyfrowy SteamID64 z tego dema. Bez niego nagrywana jest kamera obserwatora. |
| `-OutputDirectory` | Domyślnie `data/clips`. Nazwa podkatalogu zawiera hash wejścia, zakres, kamerę, wymiary i FPS. |
| `-Plan` | Pokazuje argumenty analizy i nagrania, działa także bez instalacji CS:DM. |

Aby nagrać **całe demo** w domyślnym widoku obserwatora, uruchom skrypt z samymi parametrami wejścia i obrazu, np. `.\scripts\Render-Clip.ps1 -InputPath $demo -Width 1280 -Height 720 -Fps 30`. Przy 64 tickach/s mecz trwający 40 minut ma około 153 600 ticków. Zarezerwuj miejsce na pliki robocze CS:DM.

Przy ponownej próbie tego samego fragmentu wybierz inny katalog wyjściowy albo przenieś poprzedni wynik. Dla analizy ruchu sprawdź HUD i tożsamość obserwowanego gracza. Sam obecny plik MP4 tego nie potwierdza.

## Dziesięć perspektyw z jednego meczu

Dla meczów XGuardian obsługiwanych przez rejestr wersji można przygotować osobny harmonogram dla każdego gracza. Zakresy wynikają z jego życia i obecności w drużynie. Krótka próba ułatwia sprawdzenie kamery, synchronizacji i wymiarów przed pełnym renderem.

```powershell
$demo = 'C:\dema\mecz_de_dust2.dem'
.\scripts\Render-Demos.ps1 -Action Plan -InputPath $demo -Resolution 1920x1080 -Fps 60
.\scripts\Render-Demos.ps1 -Action Run -PrepareOnly -InputPath $demo -Resolution 1920x1080 -Fps 60 -ProbeSeconds 10
```

Dostępne są cztery kombinacje **1280×720 lub 1920×1080** oraz **30 lub 60 FPS**. Historyczny renderer najpierw zapisuje odpowiednio 32 lub 64 klatki/s, następnie koduje 30 lub 60 FPS. CS:DM dostaje bezpośrednio wybrane wyjściowe FPS. Pominięcie obu przełączników zachowuje ustawienia konfiguracji i dotychczasowe nazwy zadań. Jawnie wybrane warianty mają osobne katalogi, więc można zestawić ten sam mecz w kilku profilach. Plik konfiguracyjny można przekazać przez `-Config`. [Konfiguracja](configs/render-pipeline.json)

**Wynik przygotowania** trafia do `data/rendered/<mecz>__<hash>__1080p60__probe10s`. W środku są `job.json`, odizolowana kopia DEM, `players.json`, osie czasu Parquet, `manifest.json` z tickami oraz dziesięć plików `csdm/player-XX/record.json`. Przygotowanie planów na Windows działa bez uruchamiania gry. W rejestrze dla 13983 potwierdzono Dust2. Inne mapy wymagają własnego wzorca wczytywania, a patche 13976 i 13978 nie mają kompletu manifestów. [Zgodność wersji](docs/cs2-compatibility.md)

**Eksport przygotowanego meczu przez CS:DM.** Ustaw `$job` na dokładny katalog wypisany przez etap przygotowania. Po analizie odizolowanej kopii DEM można nagrać najpierw jednego gracza, a następnie pozostałych. Ta ścieżka używa klienta gry wskazanego w CS:DM. Dla archiwalnych dem sprawdź na pierwszym POV, czy ten klient odtwarza właściwą wersję i przełącza kamerę.

```powershell
$job = 'C:\sciezka\do\katalogu_z_job.json'
$metadata = Get-Content -Raw -LiteralPath (Join-Path $job 'job.json') -Encoding UTF8 | ConvertFrom-Json
csdm analyze $metadata.demo
if ($LASTEXITCODE -ne 0) { throw 'Analiza DEM nie powiodła się' }
$configs = @(Get-ChildItem (Join-Path $job 'csdm') -Filter record.json -Recurse | Sort-Object FullName)
csdm video --config-file $configs[0].FullName
```

Po sprawdzeniu pierwszego wyniku wykonaj poniższą pętlę w tej samej sesji PowerShell. Każdy eksport ma osobny katalog `csdm/player-XX`. Aby przygotować pełne mecze, powtórz etap `-PrepareOnly` bez `-ProbeSeconds`, a potem wskaż nowy katalog zadania.

```powershell
foreach ($config in ($configs | Select-Object -Skip 1)) {
    csdm video --config-file $config.FullName
    if ($LASTEXITCODE -ne 0) { throw "Nie udalo sie nagrac $($config.Directory.Name)" }
}
```

**Historyczny renderer natywny.** W laboratorium `Render-Demos.ps1 -Action Run` bez `-PrepareOnly` obsługuje checkpointy, flagi HUD, kontrolę hasha oraz pełne dekodowanie dziesięciu wyników. Dla patcha 13983 ścieżka ta wymaga laboratoryjnego adaptera kamery, który modyfikuje pamięć procesu i pozostaje poza tym repozytorium. Sam klon wystarcza do planowania oraz wygenerowania konfiguracji CS:DM. HLAE i DepotDownloader są zewnętrznymi narzędziami. Szczegóły oryginalnego pomiaru, wersji i zasobów opisują [procedura natywna](docs/render-pipeline.md), [pierwszy eksport](docs/single-demo-feasibility.md) oraz [porównanie profili](docs/grant-comparison.md).

## Pozyskiwanie danych

**Cztery pełne DEM.** Ta ścieżka pobiera ograniczony prefiks archiwum XGuardian, rozpakowuje pełne zagnieżdżone dema, kontroluje integralność i parsuje zdarzenia. Polecenie `plan` pokazuje budżety, a `run` rozpoczyna transfer. W historycznym przebiegu wystarczyło 448 MiB danych skompresowanych, lecz skonfigurowany limit transferu wynosi 2 GiB. Uwzględnij także rozpakowane wejścia i miejsce na parser.

```powershell
.\.venv\Scripts\python.exe -m pnw.full_demos plan
.\.venv\Scripts\python.exe -m pnw.full_demos run
Get-ChildItem data/full_demo_pilot/demos -Recurse -Filter *.dem
```

**Pilot gotowych nagrań.** Cztery klipy z dwóch źródeł pozwalają sprawdzić konwersję, manifest i dekodowanie bez instalowania CS2. Wykonaj etapy kolejno z katalogu modułu.

```powershell
.\.venv\Scripts\python.exe -m pnw download
.\.venv\Scripts\python.exe -m pnw normalize
.\.venv\Scripts\python.exe -m pnw validate
.\.venv\Scripts\python.exe -m pnw report
```

Filmy trafiają do `data/processed/videos`, rekordy do `data/processed/manifest.jsonl`, a wyniki QC do `data/reports`. Parser pojedynczego DEM można wywołać niezależnie.

```powershell
.\.venv\Scripts\python.exe -m pnw parse --input C:\dema\mecz.dem --output data/interim/moj-mecz
```

**Większe kolekcje i praca zespołu.** Pilot do 10 GB wymaga tabel źródłowych z potwierdzeniami pobrania. Uruchom `python -m pnw discover`, `python -m pnw.remotezip index` i `python -m scripts.profile_xguardian` z aktywnym środowiskiem modułu, a następnie `.\scripts\XGuardian-Pilot.ps1 -Action Plan`. Zestawy zespołowe buduje się na stanowisku z lokalnymi DEM i narzędziami. [Pilot 10 GB](docs/xguardian-pilot.md) · [Budżet 300 GB](docs/xguardian-c-300gb.md) · [Zadania i paczki zespołu](docs/render-team.md)

## Cechy ruchu z własnego MP4

Ekstraktor przyjmuje film z perspektywy pierwszej osoby, proporcje 16:9 i poziome pole widzenia odpowiadające nagraniu. DEM służył do sprawdzenia jakości metody. Do obliczenia cech z nowego filmu wystarczy MP4.

```powershell
.\.venv\Scripts\python.exe -m pip install opencv-python-headless==5.1.0.95 scipy==1.17.1
.\.venv\Scripts\python.exe scripts/extract_camera_features.py --input C:\nagrania\gracz.mp4 --output data/features/gracz.csv --engine lk --width 640
```

`--width 640` oznacza analizę w 640×360. FPS wynika ze znaczników czasu filmu. `--hfov` przyjmuje poziome pole widzenia w stopniach, a `--limit-frames 120` pozwala zacząć od krótkiej próby. Każdy wiersz opisuje parę sąsiednich klatek i zawiera m.in. zmiany ruchu w osiach kamery, prędkość, przyspieszenie, jerk oraz flagę poprawnego pomiaru. Bezwzględny kierunek patrzenia w świecie gry pozostaje nieznany. [Jednostki i opis cech](results/feature-schema.json)

Dla RAFT zainstaluj zestaw GPU z pliku [wersji eksperymentu](requirements-optical-flow.lock.txt) i użyj `--engine raft`. Pierwszy przebieg potrzebuje wag torchvision. Skrypty `benchmark_optical_flow.py` i `optical_flow_study.py` odtwarzają **konkretny eksperyment** z pięciu sparowanych DEM, renderów i manifestów. Zbiorcze liczby są dostępne od razu. Pełne przeliczenie wymaga odtworzenia wejść i ścieżek selekcji. [Wyniki badania](PODSUMOWANIE.md)

## Diagnostyka

| Objaw | Co sprawdzić |
|---|---|
| PowerShell nie znajduje `csdm` | Włącz CLI z poziomu CS Demo Manager, otwórz nowy terminal, wykonaj `csdm video --help`. |
| Gra odrzuca DEM lub brakuje mapy | Odczytaj patch i nazwę mapy z planu. Dobierz do nich klienta i zasoby mapy. |
| `needs_download` | W ścieżce natywnej brakuje plików historycznej gry. `-PrepareOnly` może nadal przygotować harmonogram. |
| `needs_manifests`, `needs_adapter`, `needs_loading_reference` | Sprawdź dokładny status i wpis w rejestrze. Dla innego patcha lub mapy najpierw potwierdź zgodność na krótkiej próbie. |
| Klip się dekoduje, ale kamera ogląda inną osobę | Porównaj nazwę w HUD z tożsamością gracza zapisaną w planie i obejrzyj próbki po zmianie rundy. |
| `needs_annotations` w planie pilota | Odtwórz trzy tabele i ich potwierdzenia narzędziem `scripts.profile_xguardian`. |
| Brakuje miejsca | Zacznij od krótkiego `-ProbeSeconds 10`. Strumień niezakodowanych klatek jest znacznie większy od MP4. [Plan czyszczenia](docs/render-cleanup.md) |

Parser i kontrolę gotowych wideo sprawdzono również w [kontenerze CPU](docker/pipeline/README.md). [Eksperyment GPU/WSLg](docker/headless/WSLG.md) opisuje próby odtworzenia środowiska graficznego. Pełny render CS2 w tym kontenerze pozostaje niepotwierdzony.
