# PNW — uruchomienie paczki zespołowej

> Zapis pilotażu laboratoryjnego. Ścieżki i stany z datowanych pomiarów odnoszą się do ówczesnego stanowiska. Instalację po sklonowaniu, publiczny eksport CS:DM i wymagania historycznego adaptera opisuje [instrukcja modułu](../README.md).

Wydanie: 24 listopada 2026. Przeczytaj też `ASSIGNMENT.md`: zawiera Twoje imię, liczbę dem, zadań i przewidywane miejsce. Paczka zawiera kompletne źródłowe DEM, kod i narzędzia. **Nie zawiera gotowych MP4 ani instalacji CS2.** Gra jest pobierana z serwerów Steam przy pierwszym przygotowaniu.

## 1. Co otrzymujesz i co masz zrobić

| Osoba | Archiwum | Pełne DEM | Profile | Oczekiwane końcowe MP4 |
|---|---|---:|---|---:|
| Kacper | `PNW-kacper.zip` | 7 | 1280×720 / 30 FPS | 70 |
| Julia | `PNW-julia.zip` | 8 | 1280×720 / 30 FPS | 80 |
| Mateusz | `PNW-mateusz.zip` | 7 | 1280×720 / 30 FPS | 70 |
| Szymon | `PNW-szymon.zip` | 5 | 720p30, 720p60, 1080p30, 1080p60 | 200 |

Jedno zadanie to jeden mecz w jednym profilu i po pomyślnym ukończeniu daje dziesięć osobnych MP4. Liczby w tabeli to **cel kolejki**, nie informacja, że te filmy są już wyrenderowane. Dodatkowo kalibracja tworzy po dziesięć krótkich plików na testowany profil, w osobnych katalogach `__probe10s`; nie wliczaj ich do długich wyników. Przydziały bazowych meczów nie powtarzają się między osobami. Szymon renderuje te same pięć swoich meczów cztery razy, aby porównać konfiguracje.

Wyślij każdej osobie tylko jej ZIP. Nie trzeba wysyłać całego projektu, całego XGuardian ani wszystkich czterech paczek. Każda paczka ma identyczny starter, ale inne `worker.json` i DEM. Imię jest kontrolowane: paczka Julii z `-Name kacper` odmówi pracy przed instalacją.

## 2. Wymagania przed startem

- Windows x64 i karta NVIDIA obsługująca NVENC/NVDEC. W tej ścieżce brak wsparcia dla macOS, Linux, AMD i Intel.
- Około **400 GB wolnego miejsca na C** zgodnie z założeniem zespołu; nie wystarczy sam rozmiar ZIP. Prognoza z rezerwą wynosi około 193–198 GB dla pozostałych osób i 315 GB dla Szymona, ale nie jest gwarantowanym maksimum. Klient gry to około 35 GB; pobranie/walidacja wymagają co najmniej 90 GiB wolnego miejsca, a render co najmniej 50 GiB.
- Zainstalowany Steam, własne konto z CS2 w bibliotece, klient Steam uruchomiony i zalogowany. Skrypt nie instaluje Steama ani sterowników NVIDIA. Używajcie własnych kont na swoich komputerach.
- Internet do pobrania historycznych plików gry, ewentualnego instalatora Pythona i zależności. Po przygotowaniu źródłowe DEM nie są już pobierane: znajdują się w ZIP.
- Komputer pozostaje włączony i z dostępną sesją pulpitu. Gra otwiera widoczne okna. Skrypt nie nagrywa pulpitu; nie trzeba udostępniać ekranu ani utrzymywać żółtej ramki przechwytywania. Na czas kolejki zapobiega uśpieniu systemu, bez wymuszania świecenia monitora. Nie używaj jednocześnie drugiego renderera tej samej kopii gry.
- HLAE może zgłosić brak wymaganego środowiska systemowego na czystym Windows. Nie przetestowano pełnej instalacji na drugim, świeżym komputerze. Zatrzymaj się na komunikacie o brakującym składniku i zachowaj log; nie zakładaj, że samo pobranie klienta jest udaną kalibracją.

## 3. Rozpakowanie i pierwsze uruchomienie

Rozpakuj **własny** ZIP do pustego katalogu, np. `C:\PNW-Worker`. Pliki `Start-Worker.ps1`, `worker.json` i `README.md` mają leżeć bezpośrednio w tym katalogu. Nie uruchamiaj skryptów wewnątrz podglądu ZIP ani w OneDrive, folderze sieciowym lub bieżącej instalacji Steam/CS2. Nie łącz dwóch paczek w jednym katalogu. Nie przenoś katalogu po rozpoczęciu pracy: checkpointy zawierają już lokalne ścieżki.

Otwórz PowerShell w rozpakowanym folderze. Wpisz komendę dla siebie; `TWOJ_LOGIN_STEAM` zastąp loginem konta, nie imieniem z zespołu ani nickiem wyświetlanym w grze:

```powershell
cd C:\PNW-Worker

# Kacper:
.\Start-Worker.ps1 -Name kacper -SteamUser TWOJ_LOGIN_STEAM

# Julia:
.\Start-Worker.ps1 -Name julia -SteamUser TWOJ_LOGIN_STEAM

# Mateusz:
.\Start-Worker.ps1 -Name mateusz -SteamUser TWOJ_LOGIN_STEAM

# Szymon (wyłącznie jego własny ZIP):
.\Start-Worker.ps1 -Name szymon -SteamUser TWOJ_LOGIN_STEAM
```

**Wykonujesz tylko jedną z tych komend — swoją.** Parametr PowerShell to `-Name`, z pojedynczym myślnikiem. `--name` jest odpowiednikiem w module Python, np. `.venv\Scripts\python.exe -m pnw.render_team status --name kacper`, ale starter PowerShell jest zalecaną ścieżką.

Jeśli Windows zablokował uruchomienie pobranego pliku, sprawdź najpierw SHA ZIP względem otrzymanego `release.json`/`SHA256SUMS.txt`. Właściwości pobranego ZIP mogą zawierać opcję „Odblokuj”; po jej użyciu rozpakuj pliki ponownie. Dla standardowego ograniczenia wykonywania skryptów można uruchomić pojedynczy proces, bez trwałej zmiany polityki systemu:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-Worker.ps1 -Name kacper -SteamUser TWOJ_LOGIN_STEAM
```

Zmień imię na własne. Jeżeli blokada wynika z polityki organizacji albo antywirusa, zachowaj komunikat i skontaktuj się z właścicielem komputera/administratorem; nie wyłączaj ochrony.

### Co zrobi starter

1. Sprawdzi imię, lokalizację na C oraz SHA-256 i rozmiar plików paczki.
2. Użyje Python 3.11 albo pobierze podpisany instalator do prywatnego `runtime/`; utworzy `.venv` i zainstaluje wersje z `requirements.lock.txt`. Istniejący Python innej wersji może wymagać doinstalowania 3.11.
3. Sprawdzi NVIDIA, zapisze opis sprzętu w `state/hardware.json` i przez dołączony DepotDownloader pobierze dwa konkretne historyczne depoty CS2 do `clients/1.39.8.3`. Sprawdzi wersję i SHA biblioteki gry. Nie zastępuje zwykłego klienta Steam.
4. Zrobi kalibrację: po dziesięć krótkich perspektyw dla każdego przypisanego profilu. Muszą przejść kontrolę obrazu, dekodowania i HUD. Jeżeli kalibracja nie przejdzie, długa kolejka nie wystartuje.
5. Uruchomi właściwą kolejkę w tle. Dopiero po komunikacie „Kolejka uruchomiona” można zamknąć terminal startera. Samo przygotowanie albo pojawienie się okna CS2 nie oznacza startu długiej kolejki.

Pierwsze pobieranie jest interaktywne: DepotDownloader może poprosić o hasło/Steam Guard, nawet gdy zwykły Steam jest już zalogowany. Wpisujesz je **samodzielnie w swoim terminalu**, nie wysyłasz ich zespołowi i nie umieszczasz w komendzie czy plikach. Dostęp do historycznych manifestów zależy od Steam i uprawnień konta; `download_failed`/brak dostępu wymaga wyjaśnienia, a nie ponownego renderowania w niezgodnej wersji.

## 4. Obsługa po uruchomieniu

Przykłady dla Kacpra; Julia/Mateusz/Szymon zmieniają tylko imię:

```powershell
# Status: odczyt, nie uruchamia gry.
.\Start-Worker.ps1 -Name kacper -Action Status

# Zatrzymanie z zachowaniem checkpointów i poprawnych MP4.
.\Start-Worker.ps1 -Name kacper -Action Stop

# Wznowienie po zatrzymaniu/awarii; środowisko i kalibracja muszą już być gotowe.
.\Start-Worker.ps1 -Name kacper -Action Resume

# Raport i ponowne sprawdzenie hashów finalnych wyników, gdy kolejka już nie działa.
.\Start-Worker.ps1 -Name kacper -Action Report

# Sprawdzenie niezmienności zawartości otrzymanej paczki, bez instalacji i gry.
.\Start-Worker.ps1 -Name kacper -Action VerifyPackage
```

`Status` pokazuje `worker_alive` i zadania. `worker_alive=false` samo w sobie **nie oznacza sukcesu**: sprawdź liczbę ukończonych zadań i ostatnie logi. `Stop` tworzy `STOP.request`; nie kasuj losowych plików stanu. `Resume` świadomie usuwa ten znacznik i korzysta z checkpointów. Jeżeli pierwsze przygotowanie/kalibracja nie zostały ukończone, popraw przyczynę i ponów zwykły Start; po świadomym Stop najpierw wymagane jest wznowienie odpowiednio przygotowanej kolejki.

Pełne zadanie ma limit czterech godzin na pojedynczą próbę uruchomienia z kontrolą; nie ma obietnicy ukończenia wszystkich meczów w jedną noc. Po błędzie skrypt zatrzymuje przydział do wyjaśnienia i zachowuje zebrane fragmenty. Powtórzenie nie powinno renderować gotowych i poprawnych plików ponownie. Nie uruchamiaj drugiej kolejki; nie zamykaj ręcznie okien CS2 podczas eksportu. Gra może wielokrotnie uruchamiać się i kończyć między partiami/POV; awarie i ponowienia także trafiają do logów.

## 5. Gdzie powstają wyniki — struktura

```text
C:\PNW-Worker\
├── Start-Worker.ps1                 # główny punkt wejścia z -Name
├── README.md                       # ta instrukcja
├── ASSIGNMENT.md                   # Twój przydział i szacunek miejsca
├── worker.json                     # zamrożona lista Twoich zadań
├── PACKAGE-CONTENTS.json            # hashe zawartości ZIP (bez samego spisu)
├── requirements.lock.txt
├── inputs\<SHA256>\*.dem            # kompletne oryginały; zachowaj je
├── configs\                        # wersje, profile, wzorce map
├── pnw\                            # kod Python
├── scripts\                        # skrypty wykonawcze
├── vendor\                         # HLAE, DepotDownloader i ich licencje
├── docs\                           # dodatkowe instrukcje
│
│  Poniższe katalogi/pliki pojawiają się podczas pracy:
├── runtime\                        # prywatny Python, jeśli był potrzebny
├── .venv\                          # środowisko zależności
├── clients\1.39.8.3\               # pobrana historyczna gra
│   └── game\csgo\csdm\movie\       # duże, przejściowe TGA/WAV
├── state\
│   ├── hardware.json               # opis sprzętu i wolnego miejsca
│   ├── background.json             # PID i ścieżka logu kolejki
│   ├── worker-*.log                # log procesu pracującego w tle
│   ├── render-<zadanie>*.log        # przebieg renderowania zadania
│   ├── task-*.json                 # wyniki i pomiary zadań
│   └── calibrated-*.json           # potwierdzenie kalibracji profilu
├── live-metrics.json                # bieżący czas/RAM/GPU/miejsce
├── outputs\<mecz>__<hash>__<profil>\
│   ├── 01_<gracz>.mp4 ... 10_<gracz>.mp4  # KOŃCOWE FILMY
│   ├── GOTOWE.txt                  # potwierdzenie z ewentualnymi uwagami
│   ├── job.json                    # źródło, wersja gry i ustawienia
│   ├── manifest.json               # gracze, segmenty/ticki i walidacja
│   ├── pipeline-result.json        # końcowe hashe i status
│   ├── pipeline-state.json         # etap / przyczyna zatrzymania
│   ├── pov-audit.json              # heurystyczny audyt HUD
│   ├── collection-times.md         # czas materiału a czas zbierania
│   ├── collection-metrics.json
│   ├── _input\demo.dem             # izolowana kopia wejścia
│   └── _work\                      # checkpointy/fragmenty pośrednie
├── TEAM-REPORT.md                   # zbiorcze podsumowanie ukończonych zadań
├── team-report.json                 # szczegóły zadań i pomiary
└── team-manifest.jsonl              # przenośne ścieżki finalnych MP4
```

Raporty zbiorcze są aktualizowane po zadaniach pełnego renderu i na żądanie `Report`. Nie muszą istnieć przed pierwszym pełnym zadaniem. Dokładne nazwy katalogów wyznacza `worker.json` i profil; krótkie testy mają dodatkowy sufiks `__probe10s`. Jeśli zadanie jest nieukończone, mogą istnieć pojedyncze MP4 i brak `GOTOWE.txt` — to jeszcze nie komplet dziesięciu perspektyw.

## 6. Co oznacza poprawny wynik

Każdy pełny mecz/profil powinien dać dziesięć finalnych MP4 H.264 + AAC, zgodnych z przydzieloną rozdzielczością i FPS. To **żywe odcinki perspektywy gracza po rozpoczęciu meczu**: pominięto rozgrzewkę, martwe i rozłączone fragmenty. Film gracza może być krótszy niż DEM; nie jest ciągłym zapisem całego meczu wraz ze śmiercią. Oryginalne DEM są pełne i pozostają bez zmian.

CS2 zbiera 32 klatki/s dla wyjścia 30 FPS lub 64 dla 60 FPS; nadmiarowe klatki są usuwane, bez interpolacji. Profile to 720p30 3 Mb/s, 720p60 4,5 Mb/s, 1080p30 6 Mb/s, 1080p60 9 Mb/s oraz AAC 128 kb/s. Ten sam profil i scena mają być porównywane pomiędzy komputerami.

`complete` oznacza przejście kontroli; `complete_with_review` oznacza zapisane, zdekodowane i sprawdzone po SHA filmy, ale też flagi HUD wymagające obejrzenia. `needs_attention`, `needs_*`, niezerowy kod procesu albo traceback w logu nie są ukończeniem. Kalibracja wymaga `complete`; nie dopuszcza automatycznie długiego renderu po flagach HUD.

Właściciel ma źródłowo dodatni mecz z adnotacją `isCheater=1`; nie zagwarantowano dodatniego meczu każdej osobie. Dokładne przypisanie źródłowego cheatera do konkretnego POV pozostaje niezweryfikowane z powodu utraconej precyzji SteamID w tabeli źródłowej. **Wszystkie eksportowane etykiety POV pozostają `unlabeled`.** Nie oznaczaj wszystkich graczy z dodatniego meczu jako cheaterów ani pozostałych jako legit. Warianty, perspektywy i klipy tego samego meczu nie mogą być rozdzielane między train/test.

## 7. Co oddać koordynatorowi

Po zakończeniu zatrzymaj kolejkę, jeśli nadal działa, poczekaj na `worker_alive=false`, a potem wykonaj `Report`. Przekaż:

- `TEAM-REPORT.md`, `team-report.json`, `team-manifest.jsonl`, `worker.json`;
- katalogi ukończonych zadań w `outputs/`: finalne MP4 oraz `manifest.json`, `job.json`, `pipeline-result.json`, `pipeline-state.json`, `pov-audit.json`, `collection-times.md`, `collection-metrics.json`, `GOTOWE.txt`;
- `state/hardware.json`, `state/task-*.json` i logi błędnych zadań do wyjaśnienia, jeśli wystąpiły. Dane sprzętu/logi mogą zawierać lokalne ścieżki, nazwy użytkownika lub SteamID; przekazuj je wewnątrz zespołu.

Nie trzeba przekazywać `clients`, `runtime`, `.venv`, TGA/WAV, sesji Steam ani całego katalogu roboczego. Zachowaj lokalnie `inputs`, `_input`, `_work` i stan do czasu odbioru materiału; pliki `job.json` zawierają lokalne ścieżki, a do przenoszenia służy `team-manifest.jsonl` ze ścieżkami względnymi. Filmy ze statusem wymagającym przeglądu przekaż razem z flagami, bez ukrywania ich.

## 8. Miejsce, awarie i ograniczenia

Klatki są dzielone na fragmenty do 30 sekund i partie szacowane na maksymalnie 24 GB. Po zakodowaniu i pełnym dekodowaniu fragmentu jego TGA/WAV są usuwane. Dla całego katalogu pracownika obowiązuje budżet **400 GB z 30 GB zapasu**: zatrzymanie przy około 370 GB. Sprawdzane są też progi wolnego miejsca na dysku. To nie jest twarda kwota systemu plików; chwilowy przyrost pomiędzy kontrolami jest możliwy. ZIP zachowany poza katalogiem pracownika też zajmuje miejsce na C.

Po ukończeniu i kontroli finalnych plików usuwane są redundantne MP4 pośrednie. Oryginalne DEM, finalne MP4 i nieznane pliki nie są automatycznie kasowane. Nie usuwaj ręcznie całego `movie` podczas pracy. Dodatkowe bezpieczne sprzątanie opisuje `docs/render-cleanup.md`; w nazwanej paczce dodaj do `scripts/Render-Team.ps1` również `-Name TWOJE_IMIE`.

Pomiary zadań obejmują czas, próbkowaną co 5 sekund sumę RSS własnych procesów, pamięć GPU całego urządzenia i rozmiar katalogu pracownika. To przybliżenia: RSS może liczyć wspólne strony wielokrotnie, GPU obejmuje inne aplikacje, próbki mogą ominąć krótkie maksimum. Nie ma pomiaru energii. Koszty nieudanych prób są zachowywane przy wznowieniu w `previous_attempts`; czas per-POV jest osobną metryką od czasu całego zadania.

To sprawdzony lokalnie renderer historycznego Windows CS2 1.39.8.3 / Dust2, nie uniwersalny konwerter wszystkich DEM. Inne wersje/mapy są wyłączone z tego wydania. Przed pakowaniem potwierdzono SHA DEM, zdarzenie początku meczu i dziesięciu graczy w metadanych; pełna oś graczy nadal jest sprawdzana podczas renderu. Sześć źródeł z 11–12 graczami wyłączono z przydziałów. ZIP-y i kod są sprawdzane automatycznie; **instalacja od zera i render na pozostałych komputerach wymagają kalibracji i nie zostały jeszcze empirycznie potwierdzone**. Docker/WSLg nie jest częścią tej instrukcji i dotąd nie dał poprawnego MP4 z CS2.

HLAE uruchamia wyłącznie lokalne DEM z `-insecure`; tej kopii z narzędziem nie używaj do gry na serwerach chronionych VAC. Zachowano licencje HLAE i jego zależności w `vendor/hlae-2.153.1/LICENSES`, dokumentację w `readme.txt`, a licencję DepotDownloader w `vendor/DepotDownloader/LICENSE`. Źródła narzędzi: advancedfx/advancedfx i SteamRE/DepotDownloader na GitHub. Źródło danych: XGuardian / Zenodo 17838584 (raw) i 17845614 (artefakty). Ta paczka nie ustanawia nowych warunków licencyjnych dla danych ani nie potwierdza prawa ich publicznej redystrybucji; przekazuj materiały w ramach ustalonych warunków projektu.
