# Aktualny pilot: cztery całe dema XGuardian

Aktualizacja próby renderowania 2026-11-02: CS2 znaleziono w `D:/Steam`, Steam i gra zostały uruchomione przez użytkownika. Zatwierdzona mapa Dust2 pobrała się (267 882 027 B), ale gra odrzuciła pierwsze demo komunikatem o niezgodnej wersji. Render nie wystartował; pozostałych trzech dem nie ogłaszamy sprawdzonymi w grze. [Pomiary zasobów i ich ograniczenia](grant-resource-report.md) dotyczą osobno parsowania oraz transkodowania istniejących filmów.

W odpowiedzi na zmianę jednostki pilotażu pobrano **cztery pełne, oryginalne pliki `.dem`**. Nie wycinano z nich czasu, rund ani perspektyw. Wcześniejsze 8-sekundowe filmy pozostają oddzielnym testem technicznym i nie są liczone jako te cztery próbki.

Źródło: [XGuardian raw, Zenodo 17838584](https://zenodo.org/records/17838584), początek `XGuardian_raw.tar.zst.part.001`. Wybrano pierwsze cztery ZIP-y zawierające dema w kolejności strumienia. To jawny dobór techniczny, nie reprezentatywne losowanie klas.

| Oryginalny plik DEM | Mapa | Czas zapisany w FileInfo | Rozmiar DEM | Zdarzenia round_end |
|---|---|---:|---:|---:|
| g161-n-20240103233204733122351_de_dust2.dem | de_dust2 | 39:38,20 | 172 915 264 B | 25 |
| g161-n-20240101180327154099502_de_inferno.dem | de_inferno | 30:13,11 | 135 455 490 B | 18 |
| g161-20231206190516041939363_de_dust2.dem | de_dust2 | 39:19,19 | 163 955 039 B | 25 |
| g151-n-20231208034754362538554_de_mirage.dem | de_mirage | 25:33,95 | 100 880 718 B | 18 |

Łącznie **2:14:44,45 zapisanej rozgrywki**, 573 206 511 B plików DEM, 86 zdarzeń końca rund. Czas pochodzi z końcowych metadanych nagrania; może obejmować rozgrzewkę i przerwy. Potwierdzamy kompletność zapisanych plików, nie wnioskujemy z niej automatycznie o zakończonym wyniku sportowym meczu.

## Pliki i odtworzenie

- `data/full_demo_pilot/demos/` — cztery całe pliki DEM w osobnych katalogach.
- `data/full_demo_pilot/archives/` — cztery oryginalne ZIP-y z raw, łącznie 464 473 116 B. Każdy zawierał dokładnie jeden DEM; nie zawierały cheaterlist.csv.
- `data/full_demo_pilot/manifest.jsonl` — cztery rekordy z pochodzeniem, nazwą członka TAR i ZIP, rozmiarami, CRC, SHA-256, czasem, mapą i raportem parsowania.
- `data/interim/full_demo_pilot/<hash>/` — pełne eventy Parquet `round_start`, `round_end`, `player_death`, `weapon_fire`, `player_hurt` i raport dla każdego dema.
- `data/reports/full-demo-validation.json`, `full-demo-summary.json` — wyniki walidacji i liczebności.
- `data/full_demo_pilot/range-report.json` — rzeczywisty transfer, odczytany prefiks i członkowie źródłowego TAR.

PowerShell, od zera:

```powershell
Set-Location C:\PNW
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.lock.txt
.venv\Scripts\python -m pnw.full_demos plan
.venv\Scripts\python -m pnw.full_demos run
.venv\Scripts\python -m unittest discover -s tests -v
```

Oddzielne etapy: `pnw.full_demos acquire` (pobranie i rozpakowanie) i `pnw.full_demos validate` (kontrola struktury + parser). Konfiguracja: `configs/full-demos.json`. Powtórne `acquire` weryfikuje hashe czterech DEM i ZIP i korzysta z gotowego pilota bez sieci. Częściowe zakresy źródła są cache'owane; po przerwaniu można ponownie odtworzyć strumień od początku lokalnie i pobierać brakujące zakresy. Nie ma obowiązku ściągania całego part.001 ani pozostałych 12 części.

## Co sprawdzono

1. Pobrano i zdekompresowano prefiks Zstandard/TAR do czwartego całego ZIP-a, bez czasowego cięcia dem. Transfer: **469 762 048 B = 448 MiB**. Strumień zatrzymano po czwartej próbce. Sam plik part.001 ma 48 318 382 080 B; nie jest samodzielnym archiwum, ale przetestowany odczyt od początku pozwolił odzyskać te cztery kompletne członki przed granicą części.
2. Sprawdzono rozmiary TAR/ZIP, CRC wszystkich wyciąganych DEM, sygnaturę CS2 i SHA-256 oryginalnych ZIP-ów oraz wyjściowych DEM. Brak powielonych hashy DEM.
3. Osobny skaner `pnw/demo_framing.py` przeszedł po wszystkich komendach każdego DEM aż do EOF: bez urwanego payloadu, ze startowym FileHeader, pojedynczym terminalnym `Stop` i późniejszym `FileInfo`. Liczba playback_ticks z FileInfo zgadza się z tickiem Stop, a playback_time jest dodatni. Schemat: [Source 2 demo.proto](https://github.com/SteamDatabase/Protobufs/blob/master/csgo/demo.proto).
4. demoparser2 0.42.1 przeczytał całe cztery pliki, nagłówki oraz pięć typów zdarzeń. Wynik: łącznie 991 player_death, 23 980 weapon_fire, 3668 player_hurt, 86 round_start i 86 round_end. Oryginalne dema pozostają bez zmian.

Przeszło **14 testów automatycznych**, w tym nowe testy odzyskania dokładnie czterech całych DEM ze strumienia TAR/Zstandard, zachowania wszystkich bajtów, blokowania niebezpiecznych ścieżek i wykrywania uciętego DEM lub brakującego Stop/FileInfo. To syntetyczne fixtures wyłącznie do testów; cztery dostarczone próbki są rzeczywistymi plikami XGuardian. Log: `data/reports/tests.txt`. Powtórne pobieranie skorzystało z gotowego cache, a ponowne parsowanie zachowało hash manifestu — `data/reports/full-demo-idempotence.json`.

Limity są jawne: docelowo 4 dema, maksymalnie 2 GiB nowego transferu w przebiegu, 4 GiB deklarowanych danych TAR przed zatrzymaniem, ZIP do 512 MiB, DEM do 2 GiB, okno Zstandard do 1 GiB. Plan rezerwuje konserwatywnie 12 GiB miejsca dla tego profilu; rzeczywiste ZIP + DEM + cache to około 1,51 GB, plus małe raporty/eventy i środowisko Python. Odczyt wymaga pamięci na okno Zstandard i parser, nie jest operacją o stałym koszcie kilku MB RAM. Podwyższenie budżetów jest osobną zmianą konfiguracji, nie automatycznym przejściem do pobierania całego datasetu.

## Etykiety i ograniczenia

Surowa ścieżka kategorii `Wallhack_and_Aimbot` jest zachowana w provenance. Nie mówi, który gracz ani jaki fragment ma potwierdzone oszustwo. Wszystkie cztery nagrania mają więc `unlabeled`, bez rozciągania kategorii katalogu na graczy. Nie powiązano ich z niedokładnymi Steam ID z wcześniejszej tabeli wyników XGuardian. Pełne DEM-y pozwalają dalej pracować na oryginalnych tożsamościach i tickach, ale potrzeba właściwej tabeli cheaterlist / listy źródłowej z dokładnymi ID.

Nie pobrano końca całego strumienia Zstandard, więc nie zweryfikowano jego końcowej sumy ani opublikowanego MD5 całego part.001. Manifest i raporty jawnie rozróżniają to od zweryfikowanych CRC zagnieżdżonych ZIP-ów i kompletności czterech nagrań.

**Nie wykonano renderu do MP4.** Pozyskano i zweryfikowano dokładnie żądane cztery całe dema. Odtworzenie obrazu wymaga zgodnego CS2/map oraz CS Demo Manager; samo parsowanie ich nie zastępuje. Dotychczasowy test dostępności renderera wykazał brak csdm. Stan `rendered=false` jest zapisany w manifeście i raportach. Warunki rekordu Zenodo i materiałów gry pozostają do uwzględnienia przed redystrybucją.
