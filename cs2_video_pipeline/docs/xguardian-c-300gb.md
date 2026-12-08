# XGuardian: pobieranie i sortowanie DEM na C, limit 300 GB

Skrypt: `C:/PNW/scripts/Get-XGuardian.ps1`. Implementacja: `pnw/xguardian_bounded.py`, konfiguracja: `configs/xguardian-c-300gb.json`.

Wszystkie nowe archiwa, dema, pliki robocze, baza i logi powstają w **`C:/PNW/XGuardian-300GB`**. Limit wynosi **300 000 000 000 bajtów**, czyli 300 GB dziesiętnych / około 279,4 GiB. Dotyczy sumy rozmiarów plików w tym katalogu, wliczając istniejące pliki, części archiwów, tymczasowe ZIP-y i DEM-y, bazę SQLite/WAL oraz raporty. Zapas na raporty wynosi 64 MiB i mieści się wewnątrz limitu. Dodatkowo skrypt zostawia co najmniej 20 GB wolnego miejsca na dysku; może więc zakończyć wcześniej. Rozliczane są logiczne rozmiary plików, bez narzutu systemu plików NTFS. Limit nie dotyczy RAM ani całkowitego transferu sieciowego. Wcześniejsze dane/cache poza katalogiem wyjściowym, Python i sama gra nie wchodzą do tego budżetu.

Pełne raw ma **584 899 923 942 B** przed rozpakowaniem. Nie zmieści się w tym budżecie. Skrypt pobiera i przetwarza kolejno dostępny prefiks zbioru, a następnie zatrzymuje się na limicie. Wynik jest częściowy i tak zostaje oznaczony. Nie gwarantuje reprezentatywnej próbki ani kompletnego spisu wszystkich wersji CS2.

## Uruchomienie

W istniejącym środowisku projektu wystarczy:

```powershell
Set-Location C:\PNW
.\scripts\Get-XGuardian.ps1 -Action Plan
.\scripts\Get-XGuardian.ps1 -Action Run -Background
```

`Plan` niczego nie pobiera. `Run -Background` uruchamia ukryty proces w tle; można zamknąć terminal po jego uruchomieniu. Skrypt nie uruchamia się automatycznie po restarcie komputera. Ponowne uruchomienie korzysta z pobranych prefiksów. Bez `-Background` proces działa w bieżącym terminalu.

Jeśli nie ma środowiska `.venv`, najpierw:

```powershell
Set-Location C:\PNW
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.lock.txt
```

W przypadku lokalnych ograniczeń uruchamiania PowerShell można użyć bezpośrednio Pythona:

```powershell
.venv\Scripts\python -u -m pnw.xguardian_bounded run
```

Polecenia obsługi:

```powershell
.\scripts\Get-XGuardian.ps1 -Action Status
.\scripts\Get-XGuardian.ps1 -Action Stop
.\scripts\Get-XGuardian.ps1 -Action Resume -Background
```

`Stop` zapisuje plik żądania zatrzymania; pracownik kończy się przy najbliższej obsłudze wejścia lub członka archiwum. `Resume` jawnie usuwa ten znacznik, kontynuuje pobieranie od zapisanych bajtów i odtwarza dekompresję od początku lokalnego prefiksu. Ponowne przejście dekompresji wymaga czasu CPU, ale nie powtarza pobierania już zapisanych zakresów. Przy osiągniętym limicie dysku samo `Resume` nie daje dodatkowej pojemności. Nie należy usuwać plików wskazanych przez manifest ani części źródła w celu obejścia limitu: baza i pozycje wznowienia nadal ich potrzebują.

Dodatkowy opcjonalny limit nowego transferu na jedno uruchomienie, niezależny od limitu dysku:

```powershell
.\scripts\Get-XGuardian.ps1 -Action Run -MaxDownloadGB 2
```

`-MaxDownloadGB 0` dopuszcza tylko istniejące lokalne pliki i sprawdzone zakresy z cache na C. Tego trybu użyto do rzeczywistej walidacji. `Run` bez tego argumentu nie ma dodatkowego limitu transferu; nadal obowiązuje 300 GB na katalog wyjściowy. Retry również wlicza pobrane bajty do licznika transferu danego uruchomienia.

## Wyniki

```text
C:/PNW/XGuardian-300GB/
  archives/                        # oryginalne części/prefiksy raw
  demos/CS2/
    cs2_1.39.7.6__patch_13976/      # całe oryginalne DEM
    cs2_1.39.7.8__patch_13978/
    cs2_1.39.8.3__patch_13983/
    ...
    unknown_patch/                # CS2 bez odczytanego numeru
  demos/other_games/               # inne/nieznane sygnatury
  work/                            # pliki tymczasowe
  quarantine/                      # uszkodzone wewnętrzne ZIP-y
  inventory.sqlite                 # rekordy i zakończone członki TAR
  manifest.jsonl                   # kompletne wyodrębnione DEM i ich pochodzenie
  versions.csv                     # liczby i rozmiary per patch
  versions.json                    # stan częściowego/pełnego spisu
  container-errors.json            # problemy archiwów
  job.json                         # status, limit, bajty, transfer, pozycja
  collection.log
```

Nazwy plików zachowują oryginalny rdzeń i mają dodany prefiks SHA-256, aby uniknąć kolizji. Identyczna zawartość jest deduplikowana, a każdy źródłowy rekord pozostaje w bazie. Wersja pochodzi z rzeczywistego `FileHeader.patch_version`, a nie daty w nazwie. Grupowanie nie jest potwierdzeniem odtwarzalności w Steam ani mapowaniem na Manifest ID. Nie przypisuje się automatycznie etykiet cheating/legit; rekordy pozostają `unlabeled`.

## Ochrona limitu i integralności

- Pobieranie jest sekwencyjne i wywoływane zapotrzebowaniem dekompresora, zakresami do 8 MiB, bez osobnych pobierających w tle. Wymagane jest dokładne HTTP 206/Content-Range. Odpowiedź ignorująca Range nie jest zapisywana jako całe archiwum.
- Przed przyjęciem całego ZIP-a rezerwowane jest miejsce na jego pełny rozmiar. Ta rezerwacja jest uwzględniana podczas równoczesnego dopisywania kolejnych bajtów źródła. Analogicznie sprawdzany jest pełny DEM przed ekstrakcją. Z tego powodu praca może skończyć się z wolnym fragmentem budżetu, jeśli następny plik już się nie mieści.
- Sprawdzane są CRC pełnych członków ZIP, SHA-256 każdego DEM i struktura komend Source2. Błędy struktury są zapisywane w `framing_error`; nie należy uznawać takiego DEM za zwalidowany do użycia. Pełne części raw otrzymują weryfikację MD5 wydawcy i SHA-256. Niepełny prefiks nie jest deklarowany jako zweryfikowany sumą całej części. Suma końcowa Zstandard jest sprawdzana dopiero po dotarciu do końca pełnego źródła.
- Przy wznowieniu istniejące DEM-y z bazy są sprawdzane SHA-256. Wykrycie brakującego lub zmienionego pliku zatrzymuje pracę, zachowując materiały do wyjaśnienia. Nie naprawia się tego przez nadpisanie oryginału w ciemno.
- Rozpakowanie odrzuca niebezpieczne ścieżki i nie uruchamia pobranego kodu. Ograniczenia: okno Zstandard 1 GiB, pojedynczy ZIP/DEM do 16 GiB, do 100 000 wpisów w ZIP. Są to limity techniczne; proces potrzebuje dodatkowego RAM poza oknem dekodera.
- Przerwany tymczasowy ZIP/DEM zostaje zachowany do zakończenia procesu. Następne uruchomienie usuwa tylko rozpoznane pliki robocze własnego pipeline'u i odtwarza bieżącego członka z zapisanego źródła. Zakończone DEM-y oraz oryginalne części raw pozostają.
- Blokada plikowa uniemożliwia dwóm pracownikom równoległe zapisywanie tego samego zbioru.

`job.json` aktualizuje się podczas czytania źródła mniej więcej co 10 sekund i na końcu; weryfikacja dużego pliku lub dłuższa operacja bez odczytu źródła może wydłużyć ten odstęp. `Status` dodatkowo podaje aktualny rozmiar katalogu oraz stan tabel wersji.

Statusy końcowe: `disk_limit_reached`, `transfer_limit_reached`, `stopped`, `failed`, `source_scanned_requires_review`, `complete`. Tylko `complete` oznacza pełne zakończenie bez wykrytych nierozpoznanych kontenerów/nagłówków. `source_scanned_requires_review` oznacza koniec źródła z problemami wymagającymi przeglądu. Kod procesu Python: 0 dla `complete`, 2 dla zatrzymania/limitu/przeglądu, 1 dla błędu. Niezależnie od statusu trzeba sprawdzić `framing_error` przed użyciem konkretnego DEM.

## Wykonana walidacja

Rzeczywisty przebieg na istniejącym cache XGuardian, bez nowego transferu raw: **4 pełne DEM, 573 206 511 B, 3 wersje**. Każdy plik ma zgodny SHA-256 z wcześniej zwalidowanym pilotem, poprawne CRC ZIP i brak błędu struktury. Zachowany prefiks raw ma 469 762 048 B. Cały katalog po próbie zajmuje około **1,05 GB**, wliczając niedokończony kolejny ZIP. Te dema są już dostępne w katalogach powyżej. Nie są nowymi niezależnymi przykładami względem wcześniejszego pilota.

Raport: `data/reports/xguardian-c-300gb-validation.json`. Próba zakończyła się oczekiwanym `transfer_limit_reached` przy `-MaxDownloadGB 0`. Nie uruchomiono wielogigabajtowego pobierania w tle.

**23 testy przeszły.** Testy używają rzeczywistego lokalnego serwera HTTP i dzielonego TAR/Zstandard: pobieranie, grupowanie, bezpośredni DEM w TAR, MD5, idempotencja, zatrzymanie na małym limicie dysku, ponowne wznowienie, rezerwacje dla plików tymczasowych, zerowy limit transferu, jawne wznowienie po Stop i odmowa pełnej odpowiedzi HTTP. Sprawdzono też odrzucenie błędnej sumy MD5 wydawcy. Wszystkie dane nowych testów powstają na C.

```powershell
.venv\Scripts\python -m unittest discover -s tests -v
```

Starszy pełny pipeline `pnw.xguardian_collection` i konfiguracja `xguardian-complete.json` nie zapewniają limitu 300 GB. **Nie używać ich do tego zadania.** Stary katalog `XGuardian` pozostaje zatrzymany; nowy skrypt nie czyta ani nie zapisuje wcześniejszych części na D/E i nie usuwa tamtych plików.
