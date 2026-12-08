# Pomiary zasobów do wniosku grantowego — pilotaż 2026-11-02

**Status: pomiary etapów pozyskiwania, parsowania i przekodowania istniejących filmów. Koszt renderowania czterech DEM w CS2 pozostaje niezmierzony.**

Próba rzeczywistego odtworzenia pierwszego DEM w uruchomionej grze zakończyła się komunikatem „Plik dema nie jest kompatybilny z tą wersją gry”. CS2 jest zainstalowany na D:\Steam; zatwierdzona przez użytkownika mapa Dust2 (267 882 027 B) pobrała się poprawnie. Render nie wystartował. Wynik diagnostyki: data/reports/render-preflight.json. Wykonanie pomiarów pełnego DEM → MP4 wymaga najpierw zgodnego starszego builda gry i map.

## Sprzęt i metoda

Intel Core i7-14700KF (20 rdzeni, 28 wątków logicznych), Windows 11 Education, 31.83 GiB pamięci dostępnej dla systemu. GPU obecny: RTX 5070 Ti; pomiar kodowania używał CPU/libx264, bez NVENC. Nie zmierzono RAM/VRAM renderera gry.

Trzy powtórzenia każdego przypadku, osobny proces Pythona i świeży katalog wyników. Łącznie 27 udanych operacji. Nie czyszczono cache systemu plików. Rozpakowanie korzystało z lokalnego cache 448 MiB prefiksu archiwum, z wymuszonym zerowym transferem sieciowym podczas pomiaru. Czas obejmuje uruchomienie procesu i importy; szczegółowe czasy wewnętrznych etapów są w surowych pomiarach.

Pamięć monitorowano dla procesu zadania i jego potomków, także FFmpeg. Próbkowanie żądane co 10 ms; rzeczywisty odstęp może być większy. RSS to suma stron rezydujących, która może podwójnie liczyć strony współdzielone. Private/commit to prywatne zobowiązanie pamięci, a nie ilość RAM całego komputera. CPU/IO są ostatnimi zaobserwowanymi licznikami; krótkie procesy potomne mogą być niedoszacowane. Liczniki IO nie stanowią pomiaru fizycznych odczytów z SSD.

## Wyniki zmierzone

| Operacja | Długość materiału | Mediana czasu | Min–max | Szczyt RSS | Szczyt private/commit |
|---|---:|---:|---:|---:|---:|
| Rozpakowanie 4 całych DEM z cache (four_full_demos) | 8084.45 s | 5.210 s | 5.189–5.650 s | 496.4 MiB | 1080.3 MiB |
| DEM: checksumy + struktura + 5 typów eventów + Parquet (g161-n-20240103233204733122351_de_dust2) | 2378.20 s | 1.461 s | 1.431–3.260 s | 259.2 MiB | 906.8 MiB |
| DEM: checksumy + struktura + 5 typów eventów + Parquet (g161-n-20240101180327154099502_de_inferno) | 1813.11 s | 1.255 s | 1.253–1.297 s | 224.9 MiB | 871.0 MiB |
| DEM: checksumy + struktura + 5 typów eventów + Parquet (g161-20231206190516041939363_de_dust2) | 2359.19 s | 1.390 s | 1.382–1.396 s | 238.6 MiB | 867.2 MiB |
| DEM: checksumy + struktura + 5 typów eventów + Parquet (g151-n-20231208034754362538554_de_mirage) | 1533.95 s | 1.157 s | 1.150–1.203 s | 193.0 MiB | 864.7 MiB |
| Pełne istniejące wideo → H.264 (hf_full_62s) | 62.00 s | 11.414 s | 10.182–11.850 s | 376.9 MiB | 1139.7 MiB |
| Pełne dekodowanie i walidacja MP4 (hf_full_62s) | 62.00 s | 7.714 s | 7.689–7.849 s | 79.6 MiB | 800.1 MiB |
| Pełne istniejące wideo → H.264 (xego_full_9s) | 9.70 s | 2.657 s | 2.600–2.898 s | 360.1 MiB | 1131.4 MiB |
| Pełne dekodowanie i walidacja MP4 (xego_full_9s) | 9.69 s | 1.719 s | 1.617–1.773 s | 81.1 MiB | 801.2 MiB |

Cztery DEM obejmują 2.2457 h nagrań. Suma median ich oddzielnych przebiegów wynosi 5.262 s. To odczyt pięciu typów eventów, bez ekstrakcji wszystkich cech każdego gracza co tick i bez generowania obrazu. Pierwszy przebieg największego DEM trwał 3,260 s — zachowano go w zakresie min–max; nie usuwano wolniejszego pomiaru.

## Przekodowanie wideo i miejsce na dysku

Przetworzono całe dostępne źródłowe nagrania: 62,00 s H.265/720p/16 FPS oraz 9,7001 s H.264/720p/~30 FPS. Żadne z tych wejść nie powstało z czterech DEM XGuardian. Wynik: H.264, yuv420p, 1280×720, CFR 16 FPS, CRF 18, preset medium, bez audio. Enkoder miał ustawione 8 wątków, dekoder 4; pozostałe wątki bibliotek/filtrów nie są globalnie ograniczone do 8. Pełne polecenia FFmpeg są w measurement.json.

Dla próbki 62 s: kodowanie 11.41 s, osobna walidacja 7.71 s, wynik 53.61 MB. Liniowy przelicznik: około 18.51 min kodowania i walidacji na godzinę GOTOWEGO wideo oraz 3.11 GB MP4 na godzinę. Nie jest to czas DEM → MP4.

Cztery źródłowe DEM: 573,21 MB; oryginalne ZIP-y: 464,47 MB; cache prefiksu: 469,76 MB. Razem około 1,51 GB bez środowiska, benchmarków i renderu. Tabele pięciu typów eventów zajmują łącznie około 0,37 MB. Pełne tabele ticków nie są objęte tym wynikiem.

Jeżeli render zapisuje nieskompresowane klatki 1280×720/16 FPS, sama arytmetyka daje 159,25 GB/h dla RGB24 lub 212,34 GB/h dla RGBA32, bez narzutów. Dla całego pilota i 10 pełnych perspektyw byłoby to około 3,58–4,77 TB, gdyby zachować wszystkie klatki naraz. To obliczenie formatu, nie zmierzony rozmiar renderu. Strumieniowe kodowanie lub przetwarzanie rundami ogranicza miejsce tymczasowe; wymaga sprawdzenia implementacji.

## Scenariusze planistyczne — ekstrapolacja, nie pomiar

Pełne pokrycie czasowe; video_hours = demo_hours × liczba perspektyw. Bez powielania zdarzeń parsera dla każdej perspektywy. Czasy dotyczą pojedynczego kolejnego zadania na badanym komputerze i nie zawierają renderu gry ani pobierania z sieci.

| Godziny DEM | Pełne POV | Godziny wideo | Parsowanie DEM | Kodowanie + QC | MP4 |
|---:|---:|---:|---:|---:|---:|
| 100 | 1 | 100 | 0.07 h | 30.9 h | 311 GB |
| 100 | 10 | 1000 | 0.07 h | 308.5 h | 3113 GB |
| 1000 | 1 | 1000 | 0.65 h | 308.5 h | 3113 GB |
| 1000 | 10 | 10000 | 0.65 h | 3085.2 h | 31131 GB |

Do planu zasobów można przyjąć roboczo 4 GiB RAM na jeden proces parsowania/konwersji plus pamięć systemu i zapas operacyjny. Jest to założenie planistyczne powyżej zmierzonego commit około 1,14 GiB, nie przetestowane minimalne wymaganie i nie budżet CS2. Nie testowano równoległych zadań ani GPU-enkodowania. W kosztorysie nie wolno pomijać niezmierzonego renderu, konfiguracji zgodnych wersji gry/map, ręcznej kontroli etykiet, kopii zapasowych i przechowywania plików tymczasowych. Wyższy FPS/rozdzielczość wymaga osobnego benchmarku.

## Fragment do wykorzystania we wniosku

W pilotażu pozyskano cztery kompletne nagrania demonstracyjne CS2 o łącznej długości 2.25 godziny. Na stacji z procesorem Intel Core i7-14700KF i 32 GB RAM przeprowadzono trzy powtórzenia pomiarów. Kontrola integralności i ekstrakcja pięciu typów zdarzeń z pojedynczego pełnego nagrania trwały medianowo 1,16–1,46 s. Osobny eksperyment na pełnym 62-sekundowym materiale wideo wykazał medianę 11,41 s przekodowania do H.264/720p/16 FPS i 7,71 s pełnej walidacji. Szczytowe prywatne zobowiązanie pamięci badanych etapów wyniosło około 1,14 GiB. Wyniki stanowią wstępne pomiary składowych procesu; nie obejmują generowania obrazu z plików DEM przez silnik gry, którego koszt wymaga osobnego eksperymentu.

## Odtworzenie i materiał dowodowy

```powershell
.venv\Scripts\python -m pnw.benchmark --output data/benchmarks/grant-pilot-next
.venv\Scripts\python -m pnw.benchmark_report --input data/benchmarks/grant-pilot-next
```

Każdy przebieg wymaga nowego pustego katalogu --output; istniejące wyniki nie są nadpisywane. Po pierwszym powtórzeniu użyj kolejnej nazwy katalogu, aby uniknąć cache-hit zamiast rzeczywistej ekstrakcji.

Benchmark tworzy osobne kopie wyników w data/benchmarks/grant-pilot i nie zastępuje manifestów pilota. Zachowane są pełne MP4 benchmarku, kopie rozpakowanych DEM, próbki pamięci, logi procesów, konfiguracje i hashe. Rozpakowanie w benchmarku wymaga uprzednio pobranego cache prefiksu XGuardian. Jednorazowe przygotowanie 32-bajtowego zakresu nagłówka zapisano osobno jako setup, poza pomiarem zerowego transferu.

- Dane surowe: data/benchmarks/grant-pilot/measurements.jsonl (27 rekordów).
- Podsumowanie do arkusza: data/benchmarks/grant-pilot/summary.csv.
- Sprzęt, wersje, metoda: data/benchmarks/grant-pilot/environment.json.
- Scenariusze: data/reports/resource-budget-scenarios.csv oraz .json.
- SHA-256 pomiarów: `4013f207857bd10b3814e8bd4e3180d16a4a77031995e477a7e181565af9b440`.

Ograniczenia: tylko cztery DEM i dwa krótkie, ale pełne źródłowe wideo; jedna stacja, trzy powtórzenia; brak estymacji przedziałów ufności, zimnego cache dysku, czasu sieciowego, kosztów chmury i całego renderu. Wartości czasu i miejsca nie powinny być przedstawiane jako uniwersalne wymagania produkcyjne.
