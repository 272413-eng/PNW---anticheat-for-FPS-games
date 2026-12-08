# Optical flow · ruch kamery z nagrań CS2

Moduł przyjmuje gotowy film MP4 i estymuje ruch kamery między kolejnymi klatkami. Możesz użyć własnego nagrania z perspektywy pierwszej osoby. Do ekstrakcji wystarczą film, jego pole widzenia i Python. W badaniu użyliśmy dodatkowo oryginalnych DEM, aby porównać estymację z kątami zapisanymi przez grę.

**Wynik pilota.** Dla pięciu meczów Lucas–Kanade przy 640×360 i 60 FPS osiągnął korelację 0,938 z DEM dla szczytowej prędkości w skali 100 ms. Dla zmiany kierunku było to 0,510. Wyniki opisują wierność pomiaru ruchu. Skuteczność wykrywania aimbota na tych cechach pozostaje do zbadania. [Metoda, liczebności i wykres](PODSUMOWANIE.md) · [Wyniki wszystkich wariantów](results/optical-flow-summary.csv)

## Cechy ruchu z własnego MP4

Polecenia PowerShell wykonaj w katalogu `optical_flow`. Podstawowy wariant używa CPU i własnego środowiska Python 3.11.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/extract_camera_features.py --input C:\nagrania\gracz.mp4 --output data/features/gracz.csv --engine lk --width 640
```

Skrypt zakłada obraz CS2 w proporcjach 16:9. Parametr `--width 640` ustala rozdzielczość **analizy** na 640×360. FPS wynika ze znaczników czasu klatek w pliku. Parametr `--hfov` określa poziome pole widzenia w stopniach (domyślnie około 106,26°). Do krótkiego sprawdzenia można dodać `--limit-frames 120`.

W pliku CSV każdy wiersz odpowiada jednej parze sąsiednich klatek. Kolumny obejmują czas, prędkości kątowe w osiach kamery, przyspieszenie, jerk i flagę `valid`. Brak pomiaru jest zapisywany jako puste pole. Kamera może obracać się w dowolnym kierunku początkowym, dlatego wynik opisuje ruch względny. [Jednostki i opis cech](results/feature-schema.json)

## Porównanie z kątami z DEM

Pierwszy pilot mierzy błąd zmian yaw/pitch oraz dryf po zsumowaniu kolejnych obrotów. Drugi bada, jak dobrze obraz zachowuje krótkie cechy ruchu. Porównuje dwie rozdzielczości analizy, 30 i 60 FPS, Lucas–Kanade i RAFT oraz dwa modele geometrii.

Do odtworzenia historycznego porównania potrzebne są oryginalne sparowane dema, filmy i manifesty pięciu meczów. `--input-root` wskazuje katalog danych, w którym znajdują się `XGuardian-Pilot/videos`, `data/grant-comparison/full/match-live` i `data/full-demo-10pov`. Drugi pilot odczytuje także dwa źródłowe rendery z `data/optical-flow-benchmark-v2/renders` pod tym samym katalogiem. Ścieżki do DEM i MP4 zapisane w manifestach muszą wskazywać istniejące pliki. Wyniki i cache powstają osobno w `optical_flow/data/`.

```powershell
$zrodla = 'C:\PNW'   # katalog z danymi historycznych pilotów
.\.venv\Scripts\python.exe -m pip install -r requirements-benchmark.txt
.\.venv\Scripts\python.exe scripts/benchmark_optical_flow.py --input-root $zrodla
.\.venv\Scripts\python.exe scripts/optical_flow_study.py prepare --input-root $zrodla
.\.venv\Scripts\python.exe scripts/optical_flow_study.py extract --engine lk
```

Pełna druga seria obejmuje również RAFT-Small. Na stanowisku badawczym użyto CUDA 12.8. Zainstaluj opcjonalne pakiety w tym samym środowisku, gdy masz zgodne GPU i sterownik. Przy pierwszym uruchomieniu torchvision pobierze wagi. Po obu ekstrakcjach etap `evaluate` zapisze zestawienie 80 porównań.

```powershell
.\.venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cu128 -r requirements-raft.txt
.\.venv\Scripts\python.exe scripts/optical_flow_study.py extract --engine raft
.\.venv\Scripts\python.exe scripts/optical_flow_study.py evaluate
```

Raporty HTML powstają w `data/optical-flow-benchmark/report.html` i `data/optical-flow-benchmark-v2/report.html`. Opublikowane wyniki można przeczytać bez danych źródłowych i instalacji zależności. [Podsumowanie badania](PODSUMOWANIE.md)
