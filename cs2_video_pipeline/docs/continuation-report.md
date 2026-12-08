# Rozszerzenie pilota — 2026-11-02, proces 0.2.1

Aktualny wynik zastępuje liczebności z pierwszego [raportu](pilot-report.md). Schemat MP4 pozostaje v0.2.0 z opcjonalnym opisem natywnych PTS; adnotacje gracz–mecz mają odrębny kontrakt v0.1.0. Nie są rekordami wideo.

## Wyniki rzeczywiste

| Źródło | Wynik | Etykiety |
|---|---|---|
| CS2 Demo Archive | 3 MP4, 24 s; zachowane surowe tabele | 3 unlabeled |
| [X-EGO-CS](https://huggingface.co/datasets/wangyz1999/X-EGO-CS) | nowy niezależny MP4 8 s; źródłowe wideo, trajektoria, offsets.json i metadane razem 4 083 263 B | 1 unlabeled |
| demoparser fixture | jak wcześniej: demo → 93 eventy | unlabeled, brak obrazu |
| [XGuardian v1](https://zenodo.org/records/17845614) | 7 wybranych członków ZIP: README, LICENSE, 4 skrypty do inspekcji, tabela wyników 1881 graczy/meczów z 988 meczów | 127 cheating, 1754 uncertain; wyłącznie metadata, bez powiązanych MP4 |

Wspólny manifest wideo: **4 filmy, 32 s = 0,008889 h, 512 klatek, 2 źródła wideo, 2 grupy, wszystkie unlabeled**. Wszystkie 4 pliki przeszły pełne dekodowanie, kontrolę H.264/yuv420p/1280×720/CFR16 i heurystyki czerni/zamrożenia. Nie powstał jeszcze przykład cheating z powiązanym obrazem. Source labels z XGuardian nie zostały przypisane obcym filmom.

`data/reports/counts.json` zawiera liczniki MP4 oraz 12 zwykłych pobrań (123 219 449 B). Wyodrębnione członki XGuardian i ich transport zakresowy są rozliczane osobno w receipts oraz raportach `xguardian-range-*.json` i `xguardian-labels.json`, nie są wliczone w inventory pełnych zasobów HTTP.

## XGuardian: sprawdzona zawartość bez pobierania całego ZIP

Nowy moduł `pnw.remotezip` wykorzystuje publiczne HTTP Range i standardowy parser ZIP64. Serwer musi odpowiedzieć dokładnym `206 Content-Range`; ignorowanie Range zatrzymuje odczyt. Jest cache zakresów z hashami, limit realnie przeczytanych bajtów odpowiedzi, retry, kontrola rozmiarów po dekompresji, CRC członków i SHA-256 zapisanych wyników. Domyślny budżet sieciowy jednego przebiegu: 96 MB; budżet rozpakowania wybranych plików: 2 MB / 20 członków. Nie uruchomiono żadnego kodu z ZIP.

Odczyt katalogu centralnego pobrał **35 249 114 B**, odsłaniając 132 699 wpisów i sumę deklarowanych rozmiarów po ekstrakcji 77 929 303 247 B. To indeks artefaktów, nie surowego 13-częściowego TAR/Zstandard. Następnie pobrano 16 444 B na README/LICENSE i 66 935 B na cztery skrypty oraz CSV. Kopie zakresów są w `data/cache/ranges/`; są odtwarzalne z publicznego URL. CRC jest kontrolą spójności ZIP, nie dowodem autentyczności autora. **Nie sprawdzono pełnego MD5 22 GB archiwum** — receipts jawnie zapisują `archive_full_checksum_verified=false`.

Indeks wykazał trzy właściwe tabele `Design/dataset/{Train,Validation,Test}_cleaned.csv`, po około 170–182 MB po rozpakowaniu. Próba wybrania ich w małym profilu została poprawnie zatrzymana przez limit ekstrakcji. Nie pobrano ich treści. Nie znaleziono członka o nazwie cheaterlist.csv w indeksie tego ZIP-a. README opisuje tworzenie takich plików po stronie surowych dem.

Mała tabela `Experiments/5.4.1_Different_Elimination_Window_Sizes/diff_window_comp/results/128_64/test.csv` ma 197 898 B i zawiera zarówno `isCheater`, jak i osobne wyniki modelu. Importer `pnw.xguardian_labels` bierze **wyłącznie `isCheater`**, nigdy predykcje modelu. Odczytany skrypt preprocessing tworzy tę flagę przez członkostwo Steam ID na liście cheaterów; skrypt Inspector używa jej jako etykiety, osobno od predykcji. Wspólne mapowanie `xguardian-isCheater-v1`:

- `1` → `cheating`, zakres `player_match`, `source_annotation`, `imported_unverified`, typ `unknown`.
- `0` → `uncertain`: brak na liście nie jest potwierdzeniem uczciwej gry.

Każdy rekord zachowuje oryginalny wiersz CSV, numer linii, hash pliku, nazwę członka ZIP i źródło. 1881 rekordów zwalidowano według `configs/xguardian-annotation.schema.json`. To deklaracje źródłowe, bez ręcznej oceny cheatowania. Nie ustalono rodzaju cheatów i nie oznaczono ich automatycznie jako aimbot.

Identyfikatory w tej tabeli mają postać `7.656119880599549e+16`; utraciły dokładne cyfry Steam ID. Import zachowuje oryginalny ciąg i zakres `xguardian_lossy_scientific_notation_not_joinable_to_steamid`. Nie zaokrągla do rzekomo poprawnego ID. `video_path/clip_id=null`, `video_join_status=blocked_lossy_identity_and_no_corresponding_demo`. Do powiązania z obrazem potrzebne są dokładne tożsamości ze źródła oraz odpowiadające demo. Nie pobrano wielkiego surowego archiwum.

## X-EGO-CS i natywne znaczniki czasu

Przypięta rewizja `b08112faec1c51d0d94a98184932eea8ce7d5916`, mecz `1-0076bc6b-4ce9-45fa-8e0b-35fd140ddd60-1-1`, gracz `76561198131414911`, runda 1. Ścieżki, rozmiary i checksumy są w `configs/xego-assets.json` oraz scalonym `configs/assets.json`. Hash źródłowego MP4 i Parquet zgadza się z LFS. Małe JSON-y mają lokalnie zaobserwowane hashe. Karta opisuje MIT dla adnotacji/kodu i odsyła do warunków FACEIT/Valve dla obrazu oraz dem — nie stwierdzamy prawa do ich publicznej redystrybucji.

Źródło: H.264/720p, 291 klatek, średni FPS około 29,999794, PTS z drobnym jitterem. Użycie iloczynu średniego FPS i sekund do sprawdzania granic byłoby błędne: np. klatka 240 ma PTS 7,9999556 s. Dodano jawny tryb `cut_mode=source_pts`: cięcie według PTS, reset do pierwszej zachowanej klatki, zrzut pełnych natywnych PTS i jawne przepróbkowanie do wspólnego CFR16, bez interpolacji. Wyjście jest ograniczone do żądanych 8 s i ma 128 klatek; brakujące klatki nie są dopisywane, a niezgodna liczba blokuje walidację.

`source_timing` w manifeście zawiera pierwszy/ostatni zachowany PTS, przesunięcie początku, liczbę zachowanych klatek, odstępy PTS i hash pliku czasu. Nie deklaruje dokładnej relacji output_frame ↔ tick. Zachowano zmierzone przez autora `offset_sec=-1.06666` i znak `video_time=game_sec+offset_sec`. Zgodność strukturalna trajektorii (662 ticki 4414..5075, game_sec=tick_norm/64) oraz czas klatki wskazanej przez źródło są w `xego-audit.json`. Synchronizacja semantyczna pozostaje `imported_unverified`; manifest nie dostaje niepotwierdzonych ticków ani zsynchronizowanych eventów. Obejrzano planszę reprezentatywnych klatek. HUD obu drużyn jest widoczny; deklaracji źródła o wyłączeniu X-ray nie potraktowano jako niezależnego audytu ustawień. Status treningowy pozostaje wykluczający do przeglądu.

## Powtórzenia i testy

**11 testów przeszło**, w tym nowe sprawdzenia zakresowego odczytu ZIP/cache, odrzucenia serwera ignorującego Range, limitów transportu i ekstrakcji, niebezpiecznych ścieżek, źródłowego `isCheater` niezależnie od odwrotnych predykcji modelu oraz zachowania niedokładnych identyfikatorów i blokady łączenia z wideo.

`scripts.verify_repeatability` ponownie uruchamia normalizację, importer adnotacji i ekstrakcję zakresową. Hash manifestu, wszystkich 4 MP4 i 1881 adnotacji pozostaje ten sam, MP4 zachowują mtime, powtórna ekstrakcja etykiet przesyła 0 B z sieci. Wynik: `data/reports/idempotence.json`. Test lokalnego MKV pozostaje sprawdzony.

W badaniu pierwszego źródła sprawdzono także hipotezę startu przy ticku 2712 z kolejnego wpisu metadanych. Przewidywane okolice zdarzeń 16,22 / 53,25 / 60,06 s są zbliżone do obrazu kill feedu, ale HUD ma opóźnienie i nie ustalono dokładnej kotwicy klatka–tick. Obraz kontrolny `hf-sync-hypothesis-feed.png` zachowano jako wskazówkę do dalszej diagnozy. **To hipoteza, nie zaakceptowana poprawka**; oryginalne odrzucenie mapowania 56 ticków nadal obowiązuje.

Nadal niewykonane: pełny raw XGuardian, dokładne mapowanie jego cheaterlist do dema, render przy użyciu CS2/csdm, wideo z potwierdzonym cheating, perceptual dedup i produkcyjny podział train/test. Nowe wyniki dają dwa rzeczywiste źródła MP4 i trzeci niezależny przepływ ujednolicania etykiet, z rozdzieleniem zakresu dowodów.
