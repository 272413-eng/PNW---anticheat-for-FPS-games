# Wkład Szymona Woźniaka · od dema do cech ruchu kamery

Celem prac było przygotowanie wejścia wideo dla detektora zachowań związanych z celowaniem. DEM pełni dwie role. Zawiera dane potrzebne do odtworzenia meczu i dostarcza referencyjne kąty, z którymi można porównać ruch odczytany z pikseli.

## Co powstało

| Etap | Rezultat | Dokumentacja lub kod |
|---|---|---|
| Rozpoznanie danych | Przegląd materiałów CS2, dostępności surowych dem, klipów, tabel tickowych i pochodzenia etykiet. Kontrakt rozróżnia mecz, gracza, klip i zakres adnotacji. | [Źródła](docs/sources.md) · [Kontrakt datasetu](docs/dataset-contract.md) |
| Pozyskiwanie i parser | Pobieranie zakresowe, wznawianie, limity transferu, kontrola CRC i SHA-256. Mały pilot wideo i osobny pilot czterech pełnych DEM o łącznym czasie 2:14:44. Parser zapisuje eventy do Parquet. | [Pełne DEM](docs/full-demo-pilot.md) · [Słownik danych](docs/data-dictionary.md) |
| Zgodność odtwarzania | Powiązanie nagłówka DEM z patchem gry i parą manifestów Steam. Zweryfikowany historyczny przypadek to patch 13983, CS2 1.39.8.3, Dust2. | [Rejestr wersji](configs/cs2-historical-versions.json) · [Udokumentowana próba](docs/single-demo-feasibility.md) |
| Wytwarzanie wideo | Planowanie żywych fragmentów dla dziesięciu graczy, izolowane wejście, wznawianie natywnego renderu, kodowanie H.264, dekodowanie kontrolne, hash i audyt HUD. | [Procedura laboratoryjna](docs/render-pipeline.md) · [Uruchomienie z klona](README.md) |
| Praca zespołu i zasoby | Przydzielanie meczów oraz profili, generator paczek, pomiary czasu i miejsca. W raporcie grantu zapisano 80 zwalidowanych MP4 i 483,62 min obrazu zsumowane po wariantach i perspektywach. | [Porównanie profili](docs/grant-comparison.md) · [Paczki zespołowe](docs/render-team.md) · [Pomiary etapów](docs/grant-resource-report.md) |
| Analiza obrazu | Dwa pilotaże porównawcze oraz ekstraktor, który wylicza lokalny ruch kamery bez DEM. Zbiorcze wyniki obejmują Lucas–Kanade, RAFT i dwa warianty geometrii. | [Ekstraktor](scripts/extract_camera_features.py) · [Kod eksperymentu](scripts/optical_flow_study.py) · [Tabela wyników](results/optical-flow-summary.csv) |

## Co pokazały pomiary optical flow

W pierwszej próbie porównano pięć klipów z pięciu różnych DEM z odpowiadającymi im yaw i pitch. Średni błąd zmiany między sąsiednimi klatkami wyniósł około **0,43° yaw i 0,23° pitch**. Po sumowaniu małych błędów rozbieżność kąta rosła. W poszczególnych filmach średni błąd odtworzonego yaw wynosił od 0,86° do 113,66°. To skłoniło nas do osobnego sprawdzenia lokalnych cech ruchu. [Kod pierwszego porównania](scripts/benchmark_optical_flow.py)

W drugim badaniu około 178,5 s materiału z pięciu meczów posłużyło do **80 porównań**. Każdy klip oceniono przy dwóch rozdzielczościach analizy (640×360 i 1280×720), dwóch częstotliwościach (30 i 60 FPS), dwóch estymatorach przepływu (Lucas–Kanade i RAFT) i dwóch modelach geometrii (obrót oraz model hybrydowy). Wariant 30 FPS wykorzystał co drugą klatkę tego samego materiału 60 FPS.

| Cecha, Lucas–Kanade, model obrotu, 640×360 i 60 FPS | Okna oceny | Korelacja Pearsona z DEM |
|---|---:|---:|
| Droga obrotu kamery | 120 | 0,894 |
| Szczyt prędkości w skali 100 ms | 120 | 0,938 |
| Szczyt przyspieszenia w skali 100 ms | 120 | 0,930 |
| Jerk RMS w skali 100 ms | 120 | 0,930 |
| Zmiana kierunku w skali 100 ms | 64 | 0,510 |

Okna oceny mają po jednej sekundzie. Kolumna liczebności wskazuje, dla ilu okien obie strony porównania miały zdefiniowaną cechę. Zmiana kierunku miała słabszą zgodność i mniej użytecznych obserwacji. Pięć niezależnych meczów ogranicza możliwość uogólnienia wyniku. [Tabela wszystkich wariantów z MAE i RMSE](results/optical-flow-summary.csv)

![Porównanie zgodności wybranych cech w badanych wariantach optical flow](results/feature-reliability.png)

Rozsądnym ustawieniem wyjściowym do następnego eksperymentu jest zapis **60 FPS** i analiza w **640×360**. W tej próbce większa rozdzielczość analizy nie dała wyraźnej przewagi w cechach liczonych w skali 100 ms. RAFT lepiej zachowywał część szybkich ruchów przy 30 FPS. Przy porównywaniu metod istotne pozostają model kamery, cięcia sceny, ruch postaci i dopasowanie czasu. Synchronizację kalibrowano na danych DEM, bez niezależnej telemetrii ticka dla każdej wyrenderowanej klatki.

## Status danych i etykiet

W trzech tabelach eksperymentu XGuardian znaleziono 5486 rekordów gracz–mecz, w tym 350 źródłowo dodatnich, dla 2903 odrębnych meczów. Dokładność identyfikatorów graczy w tych CSV jest niewystarczająca do automatycznego przypisania dodatniej etykiety konkretnemu POV. Oznaczenie obecności cheatera w meczu i ocena pokazanego gracza mają różny zakres. Materiały bez takiego powiązania zachowują status `unlabeled`. Żaden podany tu współczynnik korelacji nie mierzy wykrywalności aimbota. [Profil danych](docs/xguardian-data-profile.md)

## Co zmieniła konsolidacja

- Skrypty mają jawne parametry nagrywania. W natywnym planie rozdzielczość i FPS przechodzą do zadania i procesu w tle. Dla pojedynczego klipu CS:DM przyjmuje szerokość, wysokość, FPS, zakres ticków oraz opcjonalną kamerę gracza.
- Plan dziesięciu POV można przygotować z pełnego historycznego DEM na stanowisku bez gry. Ten sam plan eksportuje teraz dziesięć konfiguracji dla CLI CS:DM. Wymiary, FPS i zakresy klipów można sprawdzić przed uruchomieniem gry.
- W repozytorium pozostają źródła, konfiguracje, schematy, testy, wzorzec niezbędny do QC i zbiorcze wyniki badawcze. Instalacje gry, binaria narzędzi, paczki wysyłkowe, pełne DEM, gotowe filmy i pliki pośrednie pozostają lokalne.
- Osobne instrukcje opisują eksport przez CS:DM oraz oryginalną procedurę laboratoryjną. Natywne przełączanie kamery w kliencie z grudnia 2023 wymaga lokalnego adaptera spoza repozytorium. Pełny render historyczny w Dockerze/WSLg pozostaje niepotwierdzony.

## Weryfikacja wydania z 8 grudnia 2026

W świeżym środowisku Python 3.11 zainstalowano przypięte zależności i wykonano 72 testy. Na pełnym historycznym DEM Dust2 przygotowano dziesięć konfiguracji dziesięciosekundowych POV w 1920×1080 przy 60 FPS. Osobno sprawdzono plan każdej z czterech kombinacji rozdzielczości i FPS. W istniejących dwudziestosekundowych nagraniach kontrolnych pełny dekoder odczytał 600 klatek przy 30 FPS i 1200 przy 60 FPS, w obu rozdzielczościach.

Na lokalnych kopiach dwunastu przypiętych wejść odtworzono cztery klipy i zweryfikowano ich manifest. Ekstraktor Lucas–Kanade przetworzył 47 par klatek rzeczywistego MP4. Na stanowisku wydania nie było polecenia `csdm` w PATH. Sprawdzono przekazywanie argumentów oraz zawartość konfiguracji. Pełne nagranie przez publiczny backend CS:DM pozostaje do potwierdzenia na komputerze z tym narzędziem i zgodnym klientem gry.
