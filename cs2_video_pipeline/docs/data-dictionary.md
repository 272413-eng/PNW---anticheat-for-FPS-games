# Kontrakt wdrożony v0.2.0

Aktualny pilot czterech **całych DEM** używa odrębnego kontraktu `configs/full-demo.schema.json` v0.1.0 i manifestu `data/full_demo_pilot/manifest.jsonl`. Każdy rekord zawiera źródło/revision/URL, członka TAR, ZIP i DEM, rozmiary/CRC/SHA, zakres `entire_original_demo_member_no_clipping`, mapę/build, czas FileInfo, liczebności eventów, raport walidacji i hash raportu, `recording_complete=true`, `parse_success=true`, `rendered=false`. Etykiety pozostają unlabeled bez powiązanej listy cheaterów. Kompletność nagrania weryfikują komendy do EOF oraz Stop/FileInfo, nie oznacza ona automatycznie zakończonego wyniku sportowego. Poniższy kontrakt MP4 dotyczy wcześniejszego testu wideo.

Normatywny schemat: `configs/manifest.schema.json`; implementacja: `pnw/core.py`, `pnw/video.py`. Dokument `dataset-contract.md` opisuje pierwotne założenia; poniższy kontrakt konkretyzuje pilot.

| Pola | Znaczenie |
|---|---|
| schema_version, processing_version | Wersja manifestu i procesu; obecnie 0.2.0 |
| clip_id | Pierwsze 24 znaki SHA-256 specyfikacji: raw hash + konfiguracja + profil + wersja procesu |
| source, source_record_id, source_url, source_revision | Dostawca, oryginalny rekord i adres, niezmienna rewizja |
| retrieved_at | UTC z receipt; null dla lokalnego wejścia bez receipt |
| raw_path, raw_sha256 | Oryginalny plik wejściowy i jego SHA-256 |
| video_path, video_sha256 | Względna względem C:\PNW ścieżka wynikowa i hash |
| game, game_build, map | Gra, build, mapa; nieznane null (mapy z inspekcji nie imputujemy do metadanych źródła) |
| match_id, session_id | Identyfikatory źródła, namespacowane źródłem przy grupowaniu |
| player_id_pseudo, player_identity_scope | SHA-256 zakresu tożsamości i oryginalnego ID. To pseudonim, nie gwarancja anonimowości; surowe metadane nadal zawierają Steam ID i nazwy |
| perspective, renderer_settings | Deklaracja perspektywy; null ustawień oznacza brak potwierdzonej konfiguracji renderera |
| start_seconds, end_seconds | Przedział półotwarty w surowym wideo, pozycje na granicach natywnych klatek |
| start_tick, end_tick, tick_rate | Opcjonalne granice ticków w tej samej konwencji; null w aktywnym pilocie po odrzuceniu synchronizacji |
| native_fps, output_fps | FPS źródła i wyjścia. 16 → 16, bez interpolacji; konfiguracja może jawnie odrzucać/powielać klatki przy zmianie FPS |
| width, height, duration_seconds | Wymiary i długość wyjścia; SAR=1, proporcje zachowane przez scale/pad |
| transformations | Jawna lista cięcia, resetu PTS, FPS, skalowania/paddingu, usunięcia audio, kodowania |
| label | cheating / legit / uncertain / unlabeled |
| cheat_types | aim_assist / wallhack_esp / triggerbot / other / unknown; puste dla unlabeled |
| label_scope | account / player_match / interval / clip / null |
| evidence_type, evidence_ref | none / source_annotation / manual_review / controlled_session / platform_ban oraz referencja dowodu |
| verification_status | not_applicable bez adnotacji; imported_unverified dla importowanej deklaracji. Kod nie podnosi automatycznie do verified |
| original_annotation | Oryginalny obiekt adnotacji; nigdy nie zastępuj ogólnego bana wymyślonym typem aimbota |
| annotated_at, annotation_version | Dane z adnotacji albo null, bez imputacji daty/pewności |
| license_ref, usage_status | Referencja warunków i stan wykorzystania. Nie jest to automatyczne zezwolenie na redystrybucję |
| events | Lista zsynchronizowanych sidecarów, hashy, liczebności i raw path/hash. Pusta w pilocie. Wiersze eventów mają clip_seconds od początku wyjścia |
| source_sidecars | Ścieżki i hashe zachowanych niesynchronizowanych tabel i metadanych |
| alignment_status | verified wymagane przed wycinaniem zdarzeń po tickach; rejected_source_tick_mapping_visual_mismatch w pilocie |
| training_eligibility | excluded_pending_sync_and_spectator_hud_review w pilocie |
| group_id, split | Spójna składowa relacji raw/video hash, gracz, mecz, sesja; split=pilot, bez deklaracji train/test |
| duplicate_provenance | Opcjonalne dodatkowe pochodzenie identycznego wynikowego pliku |
| source_timing | Opcjonalne dane cięcia według źródłowych PTS: pierwszy/ostatni zachowany timestamp, przesunięcie początku, liczba klatek, min/max odstępy oraz ścieżka/hash pełnej osi PTS. Nie oznacza dokładnego przypisania ticków do wyjściowych klatek |

Aktualny proces: 0.2.1, schemat MP4 nadal 0.2.0. Klipy X-EGO-CS mają jawny tryb `source_pts`, bo średni FPS nie definiuje dokładnych timestampów. Start/end oznaczają żądane przedziały; ewentualne przesunięcie do pierwszej dostępnej klatki jest zapisane w source_timing. Zapisany zrzut PTS jest objęty walidacją hasha.

Adnotacje XGuardian w `data/processed/annotations/xguardian.jsonl` mają osobny schemat `configs/xguardian-annotation.schema.json` v0.1.0: record_type=player_match_annotation, identyfikator adnotacji, źródło/rewizja/członek ZIP, hash CSV, oryginalny ref gracza, match_id, source_label, wspólne pola etykiet i pełny oryginalny wiersz. `video_path/clip_id=null`. Predykcje modelu pozostają wyłącznie w oryginalnym wierszu; nigdy nie zastępują etykiety. Mapowanie `isCheater` 1 → cheating/unknown, 0 → uncertain, zakres player_match i imported_unverified. Niedokładne ID w notacji naukowej zachowuje się jako string w odrębnym zakresie tożsamości; nie wolno łączyć ich z dokładnymi Steam ID przez zaokrąglenie. Szczegóły: [raport rozszerzenia](continuation-report.md).

## Adnotacje i czas

Adapter przyjmuje wyłącznie jawne etykiety wspólnego słownika. Inne nazwy źródłowe wymagają osobnego, udokumentowanego mapowania; nie ma mapowania XGuardian bez lokalnie sprawdzonej tabeli. `annotation` w konfiguracji zawiera `label`, `scope`, `evidence_type`, `evidence_ref`, opcjonalnie `cheat_types`, `annotated_at`, `version`. Dowód odnoszący się do klipu/przedziału musi obejmować cały przedział i właściwy `player_id` i `match_id`. Etykieta player_match wymaga zgodności gracza i meczu, zachowuje szerszy zakres i nie dowodzi widocznego cheatowania w klipie. Account/platform_ban → uncertain z oryginalnym zakresem, nigdy automatycznie cheating. Brak bana nie daje legit. Brak dowodów daje unlabeled.

Mapowanie czasu, gdy rzeczywiście potwierdzone: `tick = origin + seconds * tick_rate`, `clip_seconds = (event_tick - start_tick) / tick_rate`. Granice muszą leżeć na całkowitych tickach, zdarzenia spełniają `start_tick <= tick < end_tick`. Strukturalna zgodność liczby klatek z tickami nie wystarcza do potwierdzenia synchronizacji — pilot jest tego kontrprzykładem.

Grupowanie korzysta z dostępnej tożsamości gracza i zamyka relacje przechodnio. SHA-256 Steam ID nie rozwiązuje aliasów, alternatywnych kont ani konfliktów ID między źródłami. Zakres tożsamości trzeba dobrać świadomie. Nie ma automatycznego globalnego rejestru graczy, perceptual dedup ani gwarancji izolacji tożsamości dla anonimowych źródeł. Aktualnie wideo pilota należy do dwóch grup i żadna próbka nie jest w zbiorze testowym. Osobne adnotacje XGuardian nie stanowią podziału treningowego.
