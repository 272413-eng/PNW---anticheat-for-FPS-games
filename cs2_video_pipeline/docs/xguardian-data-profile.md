# Profil XGuardian i wybór małej próbki — 2026-11-02

Pełne pobieranie zostało zatrzymane na prośbę użytkownika po wyjaśnieniu rozmiaru zbioru. `C:/PNW/XGuardian/STOP.request` pozostaje na miejscu; `job.json` potwierdza `stopped`. Nie usuwać blokady ani nie wznawiać pełnego pobierania w ramach samego profilowania. Zachowane częściowe archiwa zajmują 1 290 797 056 B. Ta liczba nie obejmuje wcześniejszych osobnych cache i plików pilota.

## Co faktycznie sprawdzono

Przeczytano artykuł, opis publikacji v1/v2 i wcześniej zakresowo pobrane README. Z istniejącego indeksu ZIP v1 wybrano trzy małe tabele `train.csv`, `val.csv`, `test.csv` z eksperymentu `5.4.1_Different_Elimination_Window_Sizes/diff_window_comp/results/128_64`. Odczytano wyłącznie pole źródłowe `isCheater`; predykcje modeli nie są etykietami.

Nowy transfer tabel wyniósł **111 219 B**, dzięki istniejącemu cache indeksu i części tabeli testowej. Odczyt zakończenia raw kosztował dodatkowo **9 B**. Nie wznowiono pobierania raw. Pierwsze pozyskanie indeksu ZIP w poprzednich etapach wymagało około 35 MB; nie należy przedstawiać 111 KB jako kosztu odtworzenia wszystkiego od zera. Limit nowego transferu skryptu profilującego wynosi 1 MB i celowo blokuje brakujący duży indeks zamiast automatycznie go pobierać.

| Podzbiór | Mecze | Wpisy gracz–mecz | Źródłowe cheating | Źródłowe non-cheating |
|---|---:|---:|---:|---:|
| Train | 971 | 1819 | 108 | 1711 |
| Validation | 944 | 1786 | 115 | 1671 |
| Test | 988 | 1881 | 127 | 1754 |
| Razem | 2903 | 5486 | 350 | 5136 |

Liczby są zgodne z tabelą 2 publikacji. Nie są spisem wszystkich uczestników tych meczów ani potwierdzeniem liczby unikalnych osób między meczami. Występuje **345 meczów z co najmniej jednym dodatnim wpisem** i 2558 zawierających wyłącznie ujemne wpisy w tych tabelach. Ostatnia grupa nie oznacza, że wszyscy gracze w danym demie zostali zweryfikowani jako uczciwi. Identyfikatory meczów nie powtarzają się między tymi trzema podzbiorami; nie potwierdza to rozłączności graczy.

Daty wyprowadzone z identyfikatorów meczów obejmują **2023-12-01 – 2024-01-05**. Nie są odczytem dat ani wersji gry z nagłówków wszystkich DEM. Artykuł opisuje 31 971 okien trajektorii eliminacji, w tym 8045 z etykietą cheating; są to przetworzone sekwencje telemetrii, nie gotowe filmy. Według autorów etykiety dotyczą gracza w meczu, są ręcznie sprawdzane i binarne, bez rozróżnienia podtypów cheatów. To deklaracja źródła; lokalnie nie przeprowadzono niezależnej weryfikacji tych etykiet.

Wszystkie 5486 wpisów używają zmiennoprzecinkowej postaci SteamID. Oryginalne teksty zachowano, ale utrata precyzji blokuje automatyczne łączenie etykiet z konkretnymi graczami DEM. Potrzebna jest dokładna lista źródłowych ID/etykiet albo osobna kontrola powiązań; nie wolno zaokrąglać i uznawać takiego wyniku za oryginalny identyfikator.

## Co można pobrać selektywnie

| Zasób | Rozmiar | Przydatność |
|---|---:|---|
| Trzy małe tabele gracz–mecz | 168 718 B skompresowanej zawartości ZIP; 578 272 B po ekstrakcji | Katalog kandydatów, etykiety źródłowe, daty z ID; brak patcha/mapy/pozycji w raw |
| Główne `Design/dataset/*_cleaned.csv` | 64 074 931 B skompresowanej zawartości; 526 739 489 B po ekstrakcji | Telemetria trajektorii i ticki; można wyciągnąć bez 22 GB artefaktu, ale nie zastępuje DEM do wideo |
| README i skrypty parsowania | Kilkadziesiąt KB po ekstrakcji | Odtworzenie sposobu przetwarzania; można wyciągać wskazane pliki ZIP |
| Surowe dema | Transfer zależy od położenia w strumieniu | Konieczne do renderowania obrazu; nie są osobnymi plikami Zenodo |

Rozmiary skompresowane to suma zawartości członków ZIP; rzeczywiste HTTP obejmuje także indeks i nagłówki, z uwzględnieniem cache. Tabel głównych nie pobrano w tym etapie: obejrzano tylko krótkie prefiksy. Lokalny indeks v1 zawiera **0 plików `.dem` i 0 `_header.txt`**. Około 10,14 GB skompresowanej zawartości artefaktu zajmuje `.git`, a 11,48 GB — `Experiments`; pobieranie wszystkiego nie jest potrzebne do samego rozpoznania.

Raw to 13 części jednego `tar.zst`, a nie 13 niezależnych paczek pogrupowanych według wersji. W ostatnich 9 bajtach części 013 nie ma standardowego znacznika tablicy losowego dostępu Zstandard (`0x8F92EAB1`). Pierwsza ramka ma okno 1 GiB i nie deklaruje całkowitego rozmiaru po dekompresji. Nie znaleziono zewnętrznego katalogu `demo → patch → etykieta → pozycja w archiwum`. Brak standardowej tablicy nie wyklucza istnienia innego indeksu, ale obecny pipeline nie może po prostu pobrać losowego ZIP-a ze środka strumienia. Znajomość nazwy meczu sama nie usuwa kosztu przesłania danych poprzedzających go w strumieniu.

Publikacja v2 z 2026-02-24 nadal odsyła do tych samych 13 części raw; według opisu zmienia środowiska i skrypty ewaluacji. Nie pobierano ani nie przeglądano całego ZIP v2. Profil lokalny jest jawnie przypięty do już zbadanego v1.

## Rozsądny wybór do pilota wideo

Najpierw ustalić dokładne etykiety i znaleźć pojedyncze mecze z dodatnimi wpisami. Docelowo wybrać **4 całe dema na jednej wersji CS2**: np. dwa z odpowiednio udokumentowanymi dodatnimi graczami i dwa z ujemnymi. Taki podział jest propozycją małego testu technicznego, nie reprezentatywną próbą populacji. Nie ograniczać treningu do przypadkowych pierwszych rekordów archiwum.

Mamy lokalnie pięć pełnych DEM w czterech patchach: 13976, 13978, 13980, 13983. To spis lokalnej próbki, nie całego XGuardian. W małych tabelach odnaleziono identyfikatory dwóch z tych meczów; oba mają tylko pojedynczy źródłowy ujemny wpis. Nie daje to gotowej zrównoważonej próbki cheating/non-cheating. Brakujące trzy identyfikatory mogą dotyczyć materiałów odfiltrowanych przed eksperymentem; przyczyny nie potwierdzono.

Aby ograniczyć transfer raw, potrzebne są albo oddzielne ZIP-y/linki i dokładne etykiety od autorów, albo eksploracja wyłącznie ograniczonego prefiksu archiwum z jawnym limitem transferu. Pełny spis wszystkich patchy może wymagać przejścia całego strumienia; obecne metadane nie gwarantują jego uzyskania małym transferem. Nie uruchamiano kontaktu z autorami ani dalszej eksploracji raw.

## Pliki i odtworzenie

- `data/reports/xguardian-data-profile.json`: pełne liczniki, receipts ZIP, wielkości katalogów, lokalne powiązania meczów i ograniczenia.
- `data/reports/xguardian-match-catalog.csv`: 2903 kandydatów, liczby wpisów dodatnich/ujemnych, podzbiór i data; patch i pozycja w raw pozostają puste.
- `data/reports/xguardian-raw-seek-probe.json`: wynik małego testu końcówki strumienia.
- `data/raw/xguardian-profile/`: trzy oryginalne małe CSV z receipts CRC/SHA-256. Pełna suma kontrolna odległego ZIP nie została zweryfikowana.

```powershell
Set-Location C:\PNW
.venv\Scripts\python -m scripts.profile_xguardian
```

Ta komenda nie usuwa `STOP.request`, nie pobiera DEM ani głównych tabel telemetrycznych i nie uruchamia pobranego kodu. Przy braku wystarczającego cache indeksu kończy się błędem limitu transferu.

Źródła:

- [Artykuł, §5.1.1 i tabela 2](https://arxiv.org/html/2601.18068v1#S5.SS1.SSS1)
- [Artefakt v1](https://zenodo.org/records/17845614), [artefakt v2 i lista zmian](https://zenodo.org/records/18754189)
- [Raw, część 1](https://zenodo.org/records/17838584)
- [Specyfikacja seekable Zstandard](https://github.com/meta/zstd/blob/dev/contrib/seekable_format/zstd_seekable_compression_format.md)
