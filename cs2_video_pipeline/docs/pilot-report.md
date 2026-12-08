# Raport pilotażu — 2026-11-02

To raport pierwszego przebiegu. Aktualne liczebności i nowy selektywny import XGuardian opisuje [raport rozszerzenia](continuation-report.md): 4 MP4 z dwóch źródeł oraz osobne 1881 adnotacji; niektóre poniższe ograniczenia implementacyjne zostały od tego czasu rozwiązane.

## Faktycznie uruchomione

Python 3.11.9, Windows x64; wersje bibliotek w `requirements.lock.txt`. FFmpeg z `imageio-ffmpeg`, dekodowanie PyAV; systemowego FFmpeg/ffprobe nie było w PATH. Około 1,13 TB wolnego miejsca podczas sprawdzenia. Nie znaleziono `csdm` w PATH ani instalacji CS2 w standardowym katalogu Steam sprawdzonym w tej sesji; instalacji w innych lokalizacjach nie wykluczono. Próba `pnw render` zakończyła się kontrolowanym błędem brakujących wymagań, bez uruchomienia gry.

| Źródło | Pobrano | Przetworzono | Etykiety |
|---|---|---|---|
| CS2 Demo Archive | 7 plików: MP4, state.parquet, 4 tabele eventów, metadata.json; 58 534 286 B | 3 × 8 s, razem 24 s = 0,006667 h; 1 mecz, 1 gracz, 1 grupa | 3 unlabeled, 0 cheating, 0 legit, 0 uncertain |
| demoparser test fixture | 1 rzeczywiste demo CS2, 60 601 900 B | nagłówek de_mirage/build 13984, 73 player_death, 10 round_start, 10 round_end | wejście unlabeled; 0 MP4, nie renderowano |
| XGuardian | małe metadane API rekordów artefaktów i raw part 1, bez treści dużych archiwów | rejestr rozmiarów/licencji; brak lokalnej inspekcji dem i mapowania etykiet | żadnych etykiet nie importowano |

MP4 źródłowy: H.265, 1280×720, 16 FPS, 992 klatki = 62 s. Wyjścia: H.264/yuv420p, SAR 1:1, 1280×720, CFR 16 FPS, bez audio, po 128 klatek. Cięcia `[0,8)`, `[30,38)`, `[54,62)`. Brak interpolacji. Manifest jest w `data/processed/manifest.jsonl`; inventory raw w `data/raw/manifest.jsonl`. Dane nie zostały publicznie opublikowane.

## Wyniki weryfikacji

- SHA-256 MP4 i state.parquet zgadza się z LFS oid z przypiętej rewizji Hugging Face. Pozostałe małe LFS tabele również zweryfikowano; checksumy metadata.json i test_demo.dem są lokalnie zaobserwowane, a nie niezależnie opublikowane przez autora.
- Pełne dekodowanie wszystkich 384 wynikowych klatek: poprawne, zgodne rozmiary/format/FPS, brak czarnych klatek i odcinków zamrożenia według zapisanych heurystyk. `data/reports/validation.json` zawiera pomiary, nie tylko deklarację sukcesu.
- Ręcznie obejrzano po 3 reprezentatywne klatki każdego klipu oraz pełną klatkę przy 58 s źródła. Plansza `contact-sheet.jpg` i `frame-58.png` zachowują wynik inspekcji. Nie jest to przegląd wszystkich klatek pod kątem cheatowania ani potwierdzenie czystego POV.
- Ponowne pobieranie: 8 trafień cache. Ponowna normalizacja: identyczny hash manifestu, identyczne hashe i czasy modyfikacji MP4; `idempotence.json`. Manifest może być atomowo przepisany bez zmiany treści.
- Test importu lokalnego: rzeczywiste 2 s źródła remuksowano do MKV i ponownie znormalizowano do MP4 w katalogu tymczasowym; pełna walidacja przeszła. `local-import-check.json`. To test drugiego formatu wejścia, nie niezależne źródło danych.
- Dziewięć testów automatycznych przeszło: zakresy etykiet, zakaz przenoszenia bana na klip, dowody etykiet, niewłaściwy gracz i przedział, półotwarte granice czasu, przechodnie grupowanie także między źródłami, limit łączny pobierania, HTTP Range/wznowienie, restart przy ignorowaniu Range, cache, bezpieczna ekstrakcja ZIP i limit rozpakowania. Szczegółowy log: `data/reports/tests.txt`.

## Odrzucona synchronizacja i ograniczenia obrazu

`state.parquet` ma 3968 ciągłych ticków 56..4023, czyli formalnie 4 × 992 klatki. Metadane podają `freeze_end_tick=56`, lecz `start_tick=1016`. Samo zachowanie równania liczby wierszy i klatek nie potwierdza znaczenia czasu.

W obrazie przy 58 s w kill feedzie widać LOVESTGJW… → Ax1G0D oraz Jammmmm → Neymar Junior. Odpowiadające im eventy mają ticki 6120 i 6156. Deklarowana relacja `56 + 58*64 = 3768` nie jest z tym zgodna. Pierwszy event śmierci przy 3750 dotyczy innych graczy. Nie zgadywano nowego przesunięcia i nie przypisano surowych stanów do obrazu. Aktywne rekordy mają `start_tick/end_tick/tick_rate=null`, `events=[]`, `alignment_status=rejected_source_tick_mapping_visual_mismatch`; oryginały pozostają jako hashujące sidecary. `alignment-audit.json` zapisuje tę sprzeczność. Wstępne wyniki powstałe przed inspekcją przeniesiono do `data/interim/rejected-provisional-mapping/`; nie są częścią aktywnego manifestu.

W filmach jest HUD obserwatora z obiema drużynami, radarem, nazwami i kill feedem. Nie potwierdzono globalnie wyłączenia X-ray ani stałości perspektywy po śmierci. Oznaczono `training_eligibility=excluded_pending_sync_and_spectator_hud_review`. Wymaganie neutralnego POV bez elementów zdradzających klasę pozostaje niespełnione dla nowych renderów, bo render nie został wykonany. Nie utożsamiamy HUD-u z dowodem oszustwa gracza. Natywne 16 FPS traci szybkie zmiany celowania; transkodowanie nie odzyskuje tej informacji.

## Rejestr źródeł i narzędzi sprawdzony w tej sesji

- [CS2 Demo Archive](https://huggingface.co/datasets/Vasy7777/cs2-demo-archive), rewizja `6ddafb9b2dab2b53bf1f3712aab277b07c85fc95`. Wybrany rekord `complete/3691231504_1000003064/round_01/76561198244780440`. Karta deklaruje CC BY 4.0 dla struktury/metadanych; obrazy i dema podlegają warunkom Valve. Nie jest to potwierdzenie prawa do redystrybucji obrazu ani etykiet cheating. Snapshoty API w `data/discovery/`.
- [demoparser](https://github.com/LaihoE/demoparser), fixture z rewizji `314a253ed51488093b5f28f648694e42b561079f`, `src/parser/test_demo.dem`. Użyty demoparser2 0.42.1. Publiczna dostępność fixture nie zastępuje osobnej analizy praw do dema; lokalny test, bez deklaracji zezwolenia na publikację.
- [CS2 Demo to Dataset](https://github.com/vast7777/cs2-demo-to-dataset), inspekcja README, LICENSE, requirements, run_pipeline i przeszukanie ustawień w kodzie, commit `c8b949b9b302a3c7bae756cc5f4d0c2b988f799f`. MIT dla kodu. Wymaga Windows, uruchamialnego CS2, CS Demo Manager i jego zaplecza PostgreSQL, FFmpeg; zależności parsera/Pandas/PyArrow. Repo nie zostało uruchomione ani włączone jako biblioteka projektu. Nie znaleziono jawnej konfiguracji `xray/spec_show/spec_hide` w przeszukanych plikach Python. Sam most renderera nie gwarantuje czystego POV. Dokumentacja upstream opisuje duży koszt TGA — pilotowe oszacowanie 4× raw **nie stosuje się do renderowania dem**.
- [XGuardian artefakty v1](https://zenodo.org/records/17845614): ZIP 21 967 361 705 B, API deklaruje GPL-3.0-or-later. [Raw part 1](https://zenodo.org/records/17838584): `XGuardian_raw.tar.zst.part.001`, 48 318 382 080 B, API również GPL-3.0-or-later. To licencja rekordu, nie osobna ekspertyza praw do gry. Strona artefaktów wskazuje nowszą wersję; pilot zachowuje wskazany rekord v1, nie zakłada równoważności wersji.
- [Dokumentacja XGuardian](https://arxiv.org/html/2601.18068v1) opisuje parsowanie i etykiety cheaterów oraz 13 części raw. Nie otwarto lokalnie archiwów i nie zweryfikowano `cheaterlist.csv` z konkretnym demem. Zakładanie samodzielności part.001 albo gotowego adaptera etykiet byłoby nieuzasadnione. Pełny rozmiar zestawu i rozmiar po ekstrakcji wymagają inwentaryzacji wszystkich części, nie mnożenia na ślepo rozmiaru pierwszej.
- [Awpy](https://github.com/pnxenopoulos/awpy) sprawdzono jako alternatywę analizy dem. Nie instalowano ani nie uruchomiono; demoparser2 wystarczył do pilota. Oba narzędzia nie generują pikseli CS2.

## Co pozostaje poza sprawdzonym wynikiem

Nie ma potwierdzonego przykładu cheating/aim_assist, kompletnego adaptera etykiet XGuardian ani drugiego niezależnego źródła MP4. Jest drugi rzeczywisty pipeline `.dem` → eventy, zakończony przed renderem. FACEIT, dzielony TAR/Zstandard, pobieranie całego XGuardian, render z grą, perceptual dedup oraz przydział train/validation/test nie zostały wdrożone i sprawdzone. Wdrożono wyłącznie grupowanie powiązań oraz jawny split `pilot` dla wszystkich klipów.

Mały pilot nie mierzy reprezentatywności ani jakości klas. Źródło, HUD, kompresja i FPS mogą stać się skrótem dla modelu; przed zbiorem treningowym potrzebne są neutralne renderowanie, niezależny audyt etykiet i zgodna konfiguracja wszystkich źródeł. Grupowanie nie rozpoznaje innych kont tej samej osoby. Nie ma automatycznego pomiaru synchronizacji semantycznej obrazu z eventem, a `alignment_status=verified` jest deklaracją operatora wymagającą dowodów. Heurystyki czerni/zamrożenia wymagają oceny ręcznej przy odrzuceniu statycznej, lecz poprawnej sceny.

Limity dotyczą zadeklarowanych rozmiarów planu/pliku i ekstrakcji; retry może powtórzyć transfer, nie jest twardym limitem sumy ruchu sieciowego. Ekstrakcja obsługuje ZIP, nie wszystkie archiwa. Raport pobierania szacuje miejsce na mały pilot; pełny render wymaga osobnego budżetu według konfiguracji gry. Testy HTTP używają lokalnego serwera i fixture ZIP, a rzeczywisty pilot sprawdza publiczne HTTPS. Nie uruchamiano cheatów ani nie obchodzono ograniczeń dostępu.
