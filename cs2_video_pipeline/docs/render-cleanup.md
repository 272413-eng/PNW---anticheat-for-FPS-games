# Sprzątanie natywnych klatek CS2

Katalog `<klient>/game/csgo/csdm/movie` zawiera surowe klatki TGA/JPG i dźwięk WAV z `startmovie`. To materiały pośrednie, nie pliki gry ani oryginalne DEM. Po poprawnym zakodowaniu i pełnym zdekodowaniu MP4 renderer już usuwa klatki danego klipu. Awaria lub zatrzymanie przed zakończeniem kodowania mogły pozostawić duże ilości danych.

## Odczytany stan 22 listopada 2026

Sprawdzono `C:/PNW/data/cs2-archive/1.39.8.3/game/csgo/csdm/movie`, bez uruchamiania gry lub renderowania. Rozmiar: **269 221 506 165 B = około 269,2 GB / 250,7 GiB**. Stąd około 251 GB pokazywane w Eksploratorze Windows. Występuje 72 811 TGA, 1133 WAV oraz 600 JPG.

| Kategoria | Pliki | Bajty | Znaczenie |
|---|---:|---:|---|
| Zbędne po zakodowaniu | 6447 | 19 989 675 680 | Istnieje zapis MP4 i receipt pełnego dekodowania; przy zapisanym hashu sprawdzono także hash |
| Niezakodowane, odtwarzalne | 59 891 | 220 789 204 050 | Potwierdzono zachowany źródłowy DEM zgodny SHA-256; po usunięciu trzeba ponownie zebrać niezapisane fragmenty |
| Nieprzypisane/chronione | 8206 | 28 442 626 435 | Brak wystarczającego powiązania z zadaniem; skrypt ich nie usuwa |

Plan z opcją odrzucenia niezakończonych przechwyceń obejmuje **66 338 plików / 240 778 879 730 B**. **Nie wykonano usunięcia rzeczywistych plików.** Pełny plan: `data/reports/native-cleanup-plan.json`.

## Polecenia

Domyślnie przygotowywany jest tylko plan:

```powershell
cd C:\PNW
.\scripts\Clean-RenderCache.ps1 -Action Plan

# Plan uwzględniający też niezakończone, odtwarzalne przechwycenia:
.\scripts\Clean-RenderCache.ps1 -Action Plan -DiscardUnencoded
```

Usunięcie następuje dopiero po jawnym `Apply`:

```powershell
# Tylko redundantne surowe klatki/dźwięk po zapisanych MP4:
.\scripts\Clean-RenderCache.ps1 -Action Apply

# Dodatkowo odrzuć znane, niezakończone przechwycenia:
.\scripts\Clean-RenderCache.ps1 -Action Apply -DiscardUnencoded
```

Ten sam mechanizm jest dostępny przez istniejący punkt wejścia:

```powershell
.\scripts\Render-Demos.ps1 -Action Cleanup -ClientRoot C:\PNW\data\cs2-archive\1.39.8.3 -DiscardUnencoded
# Dodanie -Apply wykonuje opisane usunięcie.
```

Na przyszłych stanowiskach zespołu, gdzie `clients/` i `outputs/` znajdują się wewnątrz rozpakowanego pakietu:

```powershell
.\scripts\Render-Team.ps1 -Action Cleanup
.\scripts\Render-Team.ps1 -Action Cleanup -Apply -DiscardUnencoded
```

## Warunki usuwania

- Rozpoznawane są wyłącznie pliki TGA/JPG/WAV z natywnych katalogów datowanych i prefiksami `pnw10_...` przypisanymi do konkretnego manifestu lub zapisanego harmonogramu XML.
- Przed kwalifikacją sprawdzany jest SHA-256 zachowanego DEM. Przed usunięciem źródło jest sprawdzane ponownie. Brak źródła lub zmieniony hash blokuje kwalifikację.
- Oryginalne DEM, MP4, pliki gry, nieznane nazwy i dowiązania nie są usuwane. Poza katalogiem `movie` nie usuwa się żadnego pliku.
- Działający klient CS2 lub encoder używający tego katalogu blokuje sprzątanie. Używana jest także blokada klienta, respektowana przez renderer.
- Ręczne sprzątanie pomija pliki młodsze niż godzina. Plik zmieniony od przygotowania planu do usuwania jest pomijany.
- Wszystkie docelowe ścieżki są sprawdzane przed pierwszym usunięciem. Usuwane są pojedyncze pliki; katalogi są usuwane wyłącznie wtedy, gdy są puste. Nie stosuje się rekursywnego kasowania drzewa gry.
- Raporty `native-cleanup-*.json` zapisują plan oraz listę rzeczywiście usuniętych ścieżek i ich rozmiary. Nie zawierają kopii usuniętych klatek; ich odtworzenie wymaga ponownego renderu z DEM.

## Zapobieganie ponownemu narastaniu

Nowa obsługa sprzątania została podłączona do renderera. Po nieudanej próbie, gdy proces gry/encodera zakończył pracę, usuwa wyłącznie rozpoznane pozostałości **własnego zadania**, o ile jego DEM jest zachowany i zgodny z hashem. Zakodowane MP4 i checkpointy pozostają. Pozostałości innych zadań nie są automatycznie kasowane. Błąd sprzątania zostaje zapisany w stanie zadania; nie ukrywa pierwotnego błędu renderowania.

W razie potrzeby zachowania surowych materiałów do diagnostyki można ustawić `cleanup_failed_native: false` w konfiguracji nowego zadania. Ręczne sprzątanie pozostaje osobnym, jawnym poleceniem. Dotychczasowe limity przestrzeni i ograniczenie wielkości partii klatek pozostają aktywne.

Sprawdzono testami: ochronę DEM/MP4 i nieznanych plików, jawne odrzucanie niezakodowanych przechwyceń, zmianę źródła, próbę wyjścia poza katalog, działającego klienta, zmianę klatki po planie oraz ograniczenie automatycznego sprzątania do własnego zadania. Testy używają małych plików tymczasowych; nie uruchamiają CS2 ani renderowania.
