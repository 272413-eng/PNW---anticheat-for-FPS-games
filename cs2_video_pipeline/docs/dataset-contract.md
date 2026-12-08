# Proponowany kontrakt datasetu v0.1

Aktualny wdrożony kontrakt: [v0.2.0](data-dictionary.md) i `configs/manifest.schema.json`. Ten plik zachowuje założenia projektu; opis pilota i odstępstw znajduje się w [raporcie](pilot-report.md).

To propozycja wdrożeniowa, nie wcześniej zatwierdzona specyfikacja. Agent ma ją skonkretyzować po pilotażu i wersjonować.

## Jednostka i pliki

Jedna próbka = ciągły klip jednego gracza z jednego meczu/perspektywy. MP4 przechowuje obraz; etykiety i pochodzenie są w maszynowo czytelnym manifeście JSONL, nie tylko w nazwach folderów. Surowe dane zachować bez zmian, tabele/eventy jako opcjonalne pliki towarzyszące.

Proponowana struktura: `data/raw/<source>/`, `data/interim/`, `data/processed/videos/`, `data/processed/events/`, `data/processed/manifest.jsonl`, `data/reports/`. Nie commitować dużych danych ani sekretów.

## Obraz

- Jeden konfigurowalny profil wyjściowy; propozycja kompatybilnego kontenera: MP4, H.264, yuv420p, stały FPS, zachowane proporcje obrazu.
- Docelową rozdzielczość i FPS ustalić po pomiarze źródeł. Źródło 16 FPS nie staje się materiałem 60 FPS przez powielanie klatek. Zapisywać native FPS i transformacje; nie stosować domyślnie interpolacji AI.
- Nie rozciągać obrazu; skalowanie/padding jawne. Obsługa klipów krótszych i uszkodzonych jawna, bez cichego uzupełniania.
- Render POV bez obserwatorskiego X-ray, dodatkowych ramek i komentarzy zdradzających etykietę. Zapisywać wersję gry/mapy/renderera i ustawienia kamery.
- Zachować relację timestamp ↔ tick; nie zakładać 64 Hz dla każdego źródła. Zweryfikować timebase i przesunięcia po cięciu/transkodowaniu.

## Etykiety

Oddzielać status konta, ocenę gracza w meczu i dowód dotyczący przedziału klipu.

- `label`: `cheating`, `legit`, `uncertain`, `unlabeled`.
- `cheat_types`: lista z wersjonowanego słownika, np. `aim_assist`, `wallhack_esp`, `triggerbot`, `other`, `unknown`. Nie zgadywać typu na podstawie ogólnego bana.
- `label_scope`: `account`, `player_match`, `interval`, `clip`.
- `evidence_type`: np. `source_annotation`, `manual_review`, `controlled_session`, `platform_ban`, `none`.
- `verification_status`: np. `imported_unverified`, `verified`, `disputed`.
- `confidence`: opcjonalna ocena według opisanej rubryki; brak sztucznych prawdopodobieństw bez uzasadnienia.

Brak bana ≠ legit. Gracz z banem ≠ cheating w każdym klipie. Mecz z cheaterem ≠ wszyscy gracze cheating. Klip gracza oznaczonego jako cheater może nie zawierać obserwowalnego oszustwa; zachować zakres oryginalnej etykiety. Brak informacji = unlabeled; sprzeczne/niejednoznaczne dowody = uncertain.

## Minimalne pola manifestu

`schema_version`, `clip_id`, `source`, `source_record_id`, `source_url`, `source_revision`, `retrieved_at`, `raw_sha256`, `video_sha256`, `video_path`, `game`, `game_build`, `match_id`, `player_id_pseudo`, `player_identity_scope`, `session_id`, `map`, `perspective`, `start_seconds`, `end_seconds`, `start_tick`, `end_tick`, `tick_rate`, `native_fps`, `output_fps`, `width`, `height`, `duration_seconds`, `label`, `cheat_types`, `label_scope`, `evidence_type`, `evidence_ref`, `verification_status`, `annotated_at`, `annotation_version`, `license_ref`, `usage_status`, `processing_version`, `transformations`, `split`, `group_id`.

Nieznane wartości jako null, a nie wymyślone dane. Pseudonimy muszą być stabilne w dostępnym zakresie; jeśli źródło anonimizuje graczy niezależnie per mecz, nie deklarować gwarantowanego podziału po graczach między meczami. Oryginalne adnotacje zachować osobno z mapowaniem na wspólny schemat.

## Podział i kontrola jakości

- Grupować po graczu, meczu i źródłowej sesji w zakresie dostępnych identyfikatorów; powiązane perspektywy, nakładające się klipy i augmentacje nie mogą przeciekać między splitami.
- Raportować brak możliwości wykluczenia przecieku tożsamości w anonimizowanych źródłach.
- Sprawdzać dekodowalność, długość, FPS, rozmiar, brak czarnych/zamrożonych klatek i synchronizację eventów; błędy trafiają do raportu/kwarantanny.
- Deduplikacja hashami plików oraz, jeśli potrzebne, podobieństwem obrazu dla ponownie zakodowanych kopii.
- Kontrolować powiązanie źródła/kompresji/HUD z etykietą: model nie powinien rozpoznawać źródła zamiast oszustwa.
