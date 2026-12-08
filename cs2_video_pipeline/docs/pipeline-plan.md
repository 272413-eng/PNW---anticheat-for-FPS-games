# Plan implementacji i odbiór

Nowa jednostka pilotażu na wyraźne polecenie użytkownika: 4 całe dema. [Wykonano pobranie, wyodrębnienie, kontrolę kompletności i parsowanie](full-demo-pilot.md). Nie zastępować tych czterech plików kilkusekundowymi filmami przy raportowaniu stanu zadania.

Najnowszy postęp: [rozszerzenie pilota](continuation-report.md): drugie źródło MP4 oraz selektywna ekstrakcja i ujednolicenie 1881 źródłowych adnotacji XGuardian. Adnotacji nie połączono z wideo z powodu niedokładnych tożsamości i braku odpowiednich dem.

Stan realizacji i niespełnione kryteria: [raport pilotażu](pilot-report.md). Wdrożono i uruchomiono pozyskanie wideo, normalizację, manifest, walidację, raporty, parser drugiego źródła i testy. Render jest nieuruchomionym mostem wymagającym środowiska gry; pełny XGuardian i etykiety nie są gotowe. Plan poniżej pozostaje listą docelowych wymagań, nie deklaracją wykonania.

## Etapy

1. Audyt repozytorium i środowiska: instrukcje AGENTS.md, Python, FFmpeg/ffprobe, dostęp do CS2/Steam/GPU, wolne miejsce. Niczego nie zakładać na podstawie starego środowiska.
2. Rejestr źródeł: aktualne pliki, wersje, licencje, prawa użycia/redistribucji, dostęp do API, rozmiary i dowody etykiet. Oddzielać potwierdzone od hipotez.
3. Adapter gotowego wideo: CS2 Demo Archive jako pierwszy mały test pobierania, ekstrakcji, standaryzacji i manifestu. Jego próbki pozostają unlabeled.
4. Adapter surowych dem: sprawdzić XGuardian, strukturę archiwum, mapowanie cheaterów i możliwość renderowania. Dzielone archiwum może wymagać całego kompletu; nie obiecywać selektywnej ekstrakcji bez testu.
5. Parser i renderer: `.dem` → indeks eventów → render właściwego POV → cięcie MP4. Zachować wersje gry/map; parser i FFmpeg nie zastępują renderera CS2.
6. Adapter importu lokalnych nagrań/dem i opcjonalny FACEIT przez oficjalne, dostępne uprawnienia. Brak klucza nie blokuje niezależnej części pracy.
7. Normalizacja etykiet i danych; walidacja, deduplikacja, podziały grupowe, raport jakości/liczebności.

CS2CD i BotScreen pozostają źródłami tabelarycznymi/porównawczymi. Nie generować pozornego wideo z tabel ani przypisywać ich etykiet do obcych filmów.

## Wymagania operacyjne

- Powtarzalne CLI z configiem; osobne kroki discover/download/extract/parse/render/normalize/validate/report, stosownie do wybranej implementacji.
- Tryb planowania bez pobierania, limity bajtów/plików, retry z backoff, wznowienia, checksumy, cache, logi i idempotencja.
- Najpierw najmniejsza użyteczna próbka. Pełne pobieranie wieluset GB jako jawna opcja, nie domyślny start. Przed nim raport zapotrzebowania na miejsce i rozmiaru ekstrakcji, jeśli znany.
- Sekrety z env; szablon konfiguracji bez kluczy. Nie obchodzić ograniczeń dostępu ani instalować/uruchamiać cheatów w ramach tej pracy.
- W przypadku braków infrastruktury zostawić działające niezależne etapy, precyzyjny błąd i instrukcję dokończenia. Nie deklarować wykonanego renderowania po samym napisaniu kodu.

## Kryteria odbioru

- Działający, lokalnie sprawdzony przepływ dla dostępnej próbki prawdziwego materiału; docelowo przynajmniej dwa źródła. Źródła nieosiągalne jawnie opisane, nie zastępowane fikcyjnymi danymi.
- Każdy MP4 ma rekord manifestu z pochodzeniem, transformacjami i uzasadnieniem/zakresem etykiety.
- Potwierdzona walidatorem zgodność profilu wideo i manifestu; ręczna inspekcja reprezentatywnych klipów i synchronizacji.
- Testy istotnych mapowań etykiet, zakresów czasu i izolacji splitów; test wznowienia bez duplikowania.
- README z instalacją i komendami, słownik danych, raport pilotażu: filmy, godziny, klasy, źródła, błędy, koszty miejsca i ograniczenia.
- Brak treningu finalnego modelu w zakresie tego zadania. Wynik to dane i pipeline'y.
