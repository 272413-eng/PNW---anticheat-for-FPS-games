# Wkład Szymona Woźniaka · pozyskiwanie DEM i nagrywanie MP4

Celem prac było przygotowanie wejścia wideo dla detektora zachowań związanych z celowaniem. Moduł odtwarza mecze w zgodnym kliencie CS2, zapisuje perspektywy graczy i sprawdza poprawność nagrań.

## Co powstało

| Etap | Rezultat | Dokumentacja lub kod |
|---|---|---|
| Rozpoznanie danych | Przegląd materiałów CS2, dostępności surowych dem, klipów, tabel tickowych i pochodzenia etykiet. Kontrakt rozróżnia mecz, gracza, klip i zakres adnotacji. | [Źródła](docs/sources.md) · [Kontrakt datasetu](docs/dataset-contract.md) |
| Pozyskiwanie i parser | Pobieranie zakresowe, wznawianie, limity transferu, kontrola CRC i SHA-256. Mały pilot wideo i osobny pilot czterech pełnych DEM o łącznym czasie 2:14:44. Parser zapisuje eventy do Parquet. | [Pełne DEM](docs/full-demo-pilot.md) · [Słownik danych](docs/data-dictionary.md) |
| Zgodność odtwarzania | Powiązanie nagłówka DEM z patchem gry i parą manifestów Steam. Zweryfikowany historyczny przypadek to patch 13983, CS2 1.39.8.3, Dust2. | [Rejestr wersji](configs/cs2-historical-versions.json) · [Udokumentowana próba](docs/single-demo-feasibility.md) |
| Wytwarzanie wideo | Planowanie żywych fragmentów dla dziesięciu graczy, izolowane wejście, wznawianie natywnego renderu, kodowanie H.264, dekodowanie kontrolne, hash i audyt HUD. | [Procedura laboratoryjna](docs/render-pipeline.md) · [Uruchomienie z klona](README.md) |
| Praca zespołu i zasoby | Przydzielanie meczów oraz profili, generator paczek, pomiary czasu i miejsca. W raporcie grantu zapisano 80 zwalidowanych MP4 i 483,62 min obrazu zsumowane po wariantach i perspektywach. | [Porównanie profili](docs/grant-comparison.md) · [Paczki zespołowe](docs/render-team.md) · [Pomiary etapów](docs/grant-resource-report.md) |

## Status danych i etykiet

W trzech tabelach eksperymentu XGuardian znaleziono 5486 rekordów gracz–mecz, w tym 350 źródłowo dodatnich, dla 2903 odrębnych meczów. Dokładność identyfikatorów graczy w tych CSV jest niewystarczająca do automatycznego przypisania dodatniej etykiety konkretnemu POV. Oznaczenie obecności cheatera w meczu i ocena pokazanego gracza mają różny zakres. Materiały bez takiego powiązania zachowują status `unlabeled`. [Profil danych](docs/xguardian-data-profile.md)

## Co zmieniła konsolidacja

- Skrypty mają jawne parametry nagrywania. W natywnym planie rozdzielczość i FPS przechodzą do zadania i procesu w tle. Dla pojedynczego klipu CS:DM przyjmuje szerokość, wysokość, FPS, zakres ticków oraz opcjonalną kamerę gracza.
- Plan dziesięciu POV można przygotować z pełnego historycznego DEM na stanowisku bez gry. Ten sam plan eksportuje teraz dziesięć konfiguracji dla CLI CS:DM. Wymiary, FPS i zakresy klipów można sprawdzić przed uruchomieniem gry.
- W repozytorium pozostają źródła, konfiguracje, schematy, testy, wzorzec niezbędny do QC i zbiorcze wyniki badawcze. Instalacje gry, binaria narzędzi, paczki wysyłkowe, pełne DEM, gotowe filmy i pliki pośrednie pozostają lokalne.
- Osobne instrukcje opisują eksport przez CS:DM oraz oryginalną procedurę laboratoryjną. Natywne przełączanie kamery w kliencie z grudnia 2023 wymaga lokalnego adaptera spoza repozytorium. Pełny render historyczny w Dockerze/WSLg pozostaje niepotwierdzony.

## Weryfikacja wydania z 8 grudnia 2026

W świeżym środowisku Python 3.11 zainstalowano przypięte zależności i wykonano 72 testy. Na pełnym historycznym DEM Dust2 przygotowano dziesięć konfiguracji dziesięciosekundowych POV w 1920×1080 przy 60 FPS. Osobno sprawdzono plan każdej z czterech kombinacji rozdzielczości i FPS. W istniejących dwudziestosekundowych nagraniach kontrolnych pełny dekoder odczytał 600 klatek przy 30 FPS i 1200 przy 60 FPS, w obu rozdzielczościach.

Na lokalnych kopiach dwunastu przypiętych wejść odtworzono cztery klipy i zweryfikowano ich manifest. Na stanowisku wydania nie było polecenia `csdm` w PATH. Sprawdzono przekazywanie argumentów oraz zawartość konfiguracji. Pełne nagranie przez publiczny backend CS:DM pozostaje do potwierdzenia na komputerze z tym narzędziem i zgodnym klientem gry.
