# PNW · wykrywanie oszustw w nagraniach CS2

Czy z samego obrazu da się odzyskać ruch celownika wystarczająco dokładnie, by wykrywać aimbota? Projekt bada to w dwóch krokach. Na danych z serwera mierzymy, ile informacji o celowaniu zachowuje detektor przy różnych częstotliwościach próbkowania. Na nagraniach tych samych meczów sprawdzamy, z jakim błędem można odzyskać ruch kamery z pikseli.

| Chcę… | Gdzie zacząć |
|---|---|
| Zamienić fragment DEM na MP4, wybrać gracza, rozdzielczość i FPS | [Nagranie przez CS Demo Manager](cs2_video_pipeline/README.md#nagranie-fragmentu-dem-do-mp4) |
| Przygotować dziesięć perspektyw graczy z historycznego dema | [Plan dziesięciu POV](cs2_video_pipeline/README.md#dziesięć-perspektyw-z-jednego-meczu) |
| Wyciągnąć cechy ruchu z własnego MP4 | [Ekstrakcja z filmu](optical_flow/README.md#cechy-ruchu-z-własnego-mp4) |
| Odtworzyć model XGuardian lub eksperyment ze zmianą FPS | [Kod, dane i komendy](xguardian_repro/README.md) |
| Przeczytać wyniki | [Detekcja na trajektoriach](xguardian_repro/PODSUMOWANIE.md) · [Odzyskiwanie ruchu z obrazu](optical_flow/PODSUMOWANIE.md) |

## Jak łączą się oba eksperymenty

DEM przechowuje stan rozgrywki. Parser odczytuje z niego m.in. zdarzenia oraz kąty yaw i pitch. Żeby otrzymać piksele, zgodny klient CS2 musi odtworzyć mecz z wybranej kamery. Przy uczeniu na filmach ta różnica ma znaczenie. Spadek rozdzielczości, ruch postaci, cięcie kamery albo błąd synchronizacji mogą zmienić estymowaną trajektorię mimo identycznego celowania w DEM.

| Moduł | Wejście → wynik | Co zmierzono |
|---|---|---|
| [xguardian_repro](xguardian_repro/) | Trajektorie z logów → ocena gracza w meczu | Przy próbkowaniu 30 Hz model trenowany na 30 Hz osiągnął AUC 0,808. Model trenowany na 64 Hz i oceniany na 30 Hz osiągnął 0,773. [Warunki porównania](xguardian_repro/PODSUMOWANIE.md) |
| [cs2_video_pipeline](cs2_video_pipeline/) | DEM → MP4 z perspektywy gracza | Pilotaż objął cztery profile nagrania (720p i 1080p przy 30 i 60 FPS) oraz kontrolę poprawności gotowych filmów. [Pomiary i zakres](cs2_video_pipeline/PODSUMOWANIE.md) |
| [optical_flow](optical_flow/) | MP4 → cechy ruchu kamery, porównanie z kątami z DEM | Na pięciu klipach Lucas–Kanade przy 640×360 i 60 FPS osiągnął korelację 0,94 z DEM dla szczytowej prędkości w skali 100 ms. Dla zmiany kierunku było to 0,51. [Wyniki i liczebności](optical_flow/PODSUMOWANIE.md) |

Pierwszy eksperyment zakłada dostęp do trajektorii z gry. Drugi mierzy jakość jej przybliżenia z wideo. Skuteczność detektora uruchomionego na cechach pochodzących wyłącznie z MP4 pozostaje otwartym pytaniem.

## Pierwsze uruchomienie

Z PowerShella na Windows można sprawdzić część danych bez uruchamiania gry. Poniższe polecenia tworzą środowisko Pythona 3.11 i wyświetlają plan małego pilota, w tym liczbę plików i budżet transferu.

```powershell
git clone https://github.com/272413-eng/PNW---anticheat-for-FPS-games.git
cd PNW---anticheat-for-FPS-games/cs2_video_pipeline
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
.\.venv\Scripts\python.exe -m pnw plan
```

Dla gotowego DEM, klienta CS2 zgodnego z wersją meczu i zainstalowanego polecenia `csdm` nagranie fragmentu w 1080p60 wygląda tak. Przy 64 tickach/s zakres 1200–1840 odpowiada 10 sekundom rozgrywki.

```powershell
.\scripts\Render-Clip.ps1 -InputPath C:\dema\mecz.dem -StartTick 1200 -EndTick 1840 -Width 1920 -Height 1080 -Fps 60
```

Opcja `-Plan` pokazuje argumenty nagrania przed startem. Instrukcja modułu opisuje wybór POV, instalację CS:DM, położenie wyniku, przygotowanie pełnego meczu, kontrolę MP4 i diagnostykę. [Uruchomienie pipeline’u wideo](cs2_video_pipeline/README.md)

## Reprodukcja XGuardian na danych tickowych

Uruchamiaj polecenia z katalogu `xguardian_repro`. Model korzysta z PyTorch oraz scikit-learn, a skrypty operują na trzech tabelach z Zenodo. Instrukcja modułu podaje dokładne nazwy członków archiwum. Możesz też zacząć od zapisanych wyników i wag w `runs/`. [Dane i eksperymenty](xguardian_repro/README.md)

Poniższy przykład PowerShell pobiera tylko trzy tabele, sprawdza zgodność cech przy 64 tickach/s i zapisuje nowy trening dla 30 Hz w osobnym katalogu. Zainstaluj PyTorch odpowiedni dla swojej platformy i sterownika GPU. Polecenia zakładają, że `python` wskazuje na środowisko tej części projektu.

```powershell
python -m pip install numpy pandas scikit-learn scipy torch
$prefix = 'home2/data1/J.Zhang/XGuardian/XGuardian/Design/dataset'
python tools/remote_zip.py get "$prefix/Train_cleaned.csv" "$prefix/Validation_cleaned.csv" "$prefix/Test_cleaned.csv" --out data/zenodo
python check_features.py
python run_xguardian.py --out runs/local_fps30 --train-fps 30
```

## Kontrybucje

| Zakres | Kod i dokumentacja |
|---|---|
| Reprodukcja XGuardian w PyTorch, weryfikacja z predykcjami autorów, wpływ FPS, eksperymenty z podziałem okien i tempem eliminacji | [xguardian_repro/PODSUMOWANIE.md](xguardian_repro/PODSUMOWANIE.md) |
| Szymon Woźniak · pozyskiwanie i kontrola DEM, wersjonowanie CS2, renderowanie i kontrola MP4, rozdysponowanie pracy, pomiary zasobów | [Podsumowanie prac nad nagraniami](cs2_video_pipeline/PODSUMOWANIE.md) |
| Szymon Woźniak · badanie optical flow względem DEM i ekstraktor ruchu kamery z MP4 | [Podsumowanie badania](optical_flow/PODSUMOWANIE.md) |

Kod wideo, konfiguracje, schematy, testy i zbiorcze wyniki wchodzą w skład repozytorium. Surowe dema, instalacje gry, klatki robocze i filmy powstają lokalnie. Pochodzenie danych i ograniczenia etykiet opisuje [katalog źródeł](cs2_video_pipeline/docs/sources.md).
