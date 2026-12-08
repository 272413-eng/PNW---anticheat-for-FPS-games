# Źródła i stan dowodów

Najnowsza weryfikacja raw XGuardian: **wyodrębniono cztery całe dema** ze strumieniowo odczytanego prefiksu części 001. Pobranie całych 13 części nie było potrzebne dla tych konkretnych pierwszych członków. Sprawdzono to na rzeczywistych plikach; szczegóły i ograniczenia sum całego archiwum: [pilot pełnych dem](full-demo-pilot.md).

Aktualizacja rozszerzenia: dodano rzeczywisty mały pilotaż [X-EGO-CS](https://huggingface.co/datasets/wangyz1999/X-EGO-CS) oraz zakresową inspekcję i ekstrakcję wybranych członków XGuardian. Rewizje, licencje, dokładne ograniczenia adnotacji i potwierdzone wyniki są w [raporcie rozszerzenia](continuation-report.md).

Aktualizacja 2026-11-02: ponowna weryfikacja wybranych źródeł, przypięte rewizje, rozmiary z API, inspekcja kodu renderera i rzeczywiste pobrania opisane są w [raporcie pilotażu](pilot-report.md). W szczególności wykryto niezgodność synchronizacji w badanym filmie CS2 Demo Archive. Poniższy katalog zachowuje starsze rozpoznanie; pozostałe pozycje nie zostały ponownie sprawdzone.

Liczby i dostępność poniżej pochodzą z poprzedniego rozpoznania. Agent wdrażający ma ponownie sprawdzić aktualne karty, listy plików, licencje i wersje. Opis autora nie jest równoznaczny z lokalną inspekcją archiwum.

| Źródło | Forma i skala według dokumentacji | Etykiety i zastosowanie | Stan / ograniczenia |
|---|---|---|---|
| [CS2CD](https://huggingface.co/datasets/CS2CD/CS2CD.Counter-Strike_2_Cheat_Detection) | CSV ticków + JSON eventów; 795 meczów: 478 bez oznaczonego cheatera, 317 z co najmniej jednym; ok. 52,6 GB | Zachowanie, celowanie, zdarzenia; model porównawczy | Opublikowana wersja przetworzona i anonimizowana, bez gotowych filmów i surowych dem. Autorzy ostrzegają, że część negatywna nie jest w pełni zweryfikowana. CC BY 4.0 według karty |
| [Context_window_256](https://huggingface.co/datasets/CS2CD/Context_window_256) | Sekwencje 256 ticków: 3,5 s przed zabójstwem i 0,5 s po nim; ok. 9,39 GB według karty | Gotowe wejście do modelu sekwencyjnego | Dziedziczy ograniczenia CS2CD; zawiera augmentacje. Brak podstaw do odtworzenia oryginalnych pikseli z samych tabel |
| [CS2 Demo Archive](https://huggingface.co/datasets/Vasy7777/cs2-demo-archive) | MP4 + Parquet stanów/eventów; opis: 6 meczów z 10 POV i 13 z 3 POV na rundę; 720p, 16 FPS, H.265 | Pilot przetwarzania obrazu i synchronizacji | Brak etykiet cheating/non-cheating. Autor nazywa zbiór demonstracją pipeline'u. Opis katalogów ~113,7 GB, interfejs pokazywał 122 GB. CC BY 4.0 dotyczy struktury i metadanych; materiały gry podlegają warunkom Valve |
| [XGuardian artefakty](https://zenodo.org/records/17845614) | Paczka kodu/danych przetworzonych/artefaktów ok. 22 GB | Badania trajektorii i etykiet cheaterów | Nie utożsamiać paczki artefaktów z surowymi demami |
| [XGuardian raw część 1](https://zenodo.org/records/17838584) | `XGuardian_raw.tar.zst.part.001`, 48,3 GB; archiwum dzielone na 13 części | Najbardziej obiecujący trop dem do renderowania i powiązanych etykiet | Dokumentacja pokazuje `.dem`, listę cheaterów i procedurę tworzenia `cheaterlist.csv`. Nie potwierdziliśmy lokalnie zawartości archiwum, dostarczenia kompletnych etykiet ani zgodności odtwarzania. Część 1 nie jest samodzielnym archiwum |
| [BotScreen](https://github.com/softsec-kaist/botscreen), [dane](https://zenodo.org/records/8058051) | Przetworzone sekwencje CS:GO, modele i materiały reprodukcyjne | Porównanie metod sekwencyjnych | Autorzy nie publikują surowych danych ze względu na prywatność; nie jest źródłem MP4 |
| [ESTA](https://github.com/pnxenopoulos/esta) | Trajektorie i akcje z profesjonalnego CS:GO | Kontekst zachowania / pretraining | Brak docelowych etykiet oszustw; nie zakładać automatycznie klasy legit |
| [EgoCS-400K](https://egocs-400k.github.io/) | Projekt wideo POV zsynchronizowanego z akcjami | Potencjalne źródło obrazu | W poprzednim sprawdzeniu pełne dane oznaczono „Coming soon”; konieczna nowa weryfikacja |
| [FACEIT Data API](https://docs.faceit.com/api/data/) | Profile, historia, statystyki, mecze, bany | Metadane i wybór kandydatów do adnotacji | Wymaga klucza; ban konta nie jest etykietą konkretnego klipu |

## Dema i narzędzia

- [FACEIT: instrukcja pobierania](https://support.faceit.com/hc/en-us/articles/10622392832412-How-to-download-and-watch-a-CS2-demo): według dokumentacji dema z ostatnich 30 dni.
- [FACEIT Download API](https://docs.faceit.com/getting-started/Guides/download-api/): podpisane URL; uprawnienia do Data API nie oznaczają dostępu do masowego pobierania dem.
- [Lista banów FACEIT](https://www.faceit.com/en/ban-list?reason=banned): lista kandydatów, filtrować powód cheating; toxicity/smurfing nie są etykietą aimbota.
- [CS2 Demo to Dataset](https://github.com/vast7777/cs2-demo-to-dataset): pipeline `.dem` → per-round/per-player MP4 + Parquet + eventy. Kandydat do wykorzystania po inspekcji kodu, licencji i wymagań.
- [demoparser2](https://github.com/LaihoE/demoparser): ekstrakcja ticków/eventów; parser nie renderuje sam obrazu gry.
- [Awpy](https://github.com/pnxenopoulos/awpy): analiza dem, eventy i widoczność; nie utożsamiać wizualizacji 2D z nagraniem POV.
- HLTV / własne mecze / materiały od uczestników za zgodą: dodatkowe źródła dem lub nagrań, ale etykiety i warunki wykorzystania wymagają osobnego ustalenia.
- [Kaggle CSGO cheating dataset](https://www.kaggle.com/datasets/emstatsl/csgo-cheating-dataset): znaleziono stronę, nie potwierdzono zawartości ani licencji.

## Literatura: jaki typ wejścia?

W przejrzanych pracach o aimbotach często występuje telemetria i szeregi czasowe, czasem wycinane wokół eventów. To obserwacja z wybranych publikacji, nie ilościowy przegląd całej literatury.

- [AntiCheatPT (2025)](https://arxiv.org/abs/2508.06348): Transformer na sekwencjach danych CS2; nie surowe wideo.
- [XGuardian (2026)](https://arxiv.org/abs/2601.18068): pitch/yaw i trajektorie celowania; nie piksele. [Pełna dokumentacja, surowe dane i dodatek](https://arxiv.org/html/2601.18068v1).
- [YAACS (2026)](https://arxiv.org/abs/2607.04336): sekwencje cech zachowania i LSTM.
- [Robust Vision-Based Cheat Detection (2021)](https://research.nvidia.com/index.php/publication/2021-03_robust-vision-based-cheat-detection-competitive-gaming): wykrywanie widocznych nakładek na klatkach, inne zadanie niż wykrywanie aimbota z czystego obrazu.
- [Waldo](https://github.com/Mr-Homeless/waldo): otwarty projekt analizy klipów wideo; nie traktować deklaracji repozytorium jako niezależnie potwierdzonej skuteczności naukowej.

Ważne: „CV aimbot” może oznaczać cheat używający CV, a nie detektor analizujący wideo. Render dema nie odtworzy nakładki ESP z komputera gracza. Wideo nie daje dokładnego fizycznego ruchu myszy; pokazuje wynikowy ruch kamery.
