# XGuardian a częstotliwość próbkowania – podsumowanie

**Pytanie:** czy detektor cheatów XGuardian (Zhang i in., USENIX Security '26) zadziała na trajektorii
celownika wyciągniętej z nagrania .mp4 w 60 / 30 / 16 fps, skoro autorzy używają logów serwera
CS2 w 64 tickach? Jak zmienia się skuteczność przy downsamplingu logów (i przy upsamplingu do 128)?

**Odpowiedź w skrócie**

| fps nagrania | czy się da? |
|---|---|
| 60 | **tak**, praktycznie bez straty |
| 30 | **tak, ale** ze stratą ~12 pp. wykrywalności i tylko po przekalibrowaniu progu |
| 16 | słabo – wykrywa się wyraźnie mniej cheaterów |
| 128 (interpolacja) | nic nie daje – interpolacja nie dodaje informacji |

Wszystko to przy **idealnej** trajektorii (dokładne kąty z logów). Błąd estymacji kąta z obrazu
pogorszy wyniki dodatkowo – tego jeszcze nie badaliśmy.

---

## 1. Co zostało zrobione

1. **Kod, modele i dane autorów** – pobrane z Zenodo (tylko potrzebne pliki, ~0.5 GB zamiast 22 GB).
2. **Reimplementacja w PyTorch** (TensorFlow nie ma GPU na Windows) – 1:1 z oficjalnego kodu Keras,
   liczba parametrów identyczna jak w papierze (57 217 + 6 849).
3. **Modele autorów** (opublikowane wagi `.keras`) wczytane do naszej implementacji.
4. **Surowe dema `.dem`** – 35 meczów strumieniowo wyciągniętych z surowego archiwum (585 GB,
   pobraliśmy ~13.5 GB, dema po przetworzeniu usunięte, zostały wyciągi 300 KB), sparsowane
   demoparser2 (ten sam parser co awpy2 u autorów).
5. **Downsampling / upsampling** trajektorii do dowolnego fps (8–128), z losowym przesunięciem
   klatek względem ticków (wideo nie jest zsynchronizowane z serwerem), bez gubienia strzałów i killi.

## 2. Weryfikacja – czy to na pewno działa jak u autorów

| test | wynik |
|---|---|
| nasze trenowanie od zera (test, split C) | acc **0.870** (papier: 0.889, rozrzut w papierze ±0.012) |
| model autorów w naszej implementacji | acc **0.889**, F1 **0.907** – dokładnie jak w papierze |
| predykcje vs predykcje autorów | średnia różnica 0.0001 na eliminację |
| trajektorie z `.dem` vs dane autorów | **100%** zgodności `x,y` i strzałów (426 eliminacji, 35 meczów) |
| downsampling logów z `.dem` vs z danych CSV | **identyczne** predykcje modelu |

Ostatni punkt jest kluczowy: konwersja kąta → piksel u autorów działa tick po ticku, więc
downsampling logów z dema i downsampling ich danych to matematycznie to samo. Dlatego wyniki
downsamplingu liczymy na **pełnym zbiorze testowym** (1881 graczo-meczów, 127 cheaterów),
a dema posłużyły jako dowód zgodności i do testu 128.

## 3. Wyniki – model autorów (trenowany na 64 tickach) na danych o różnym fps

Zbiór testowy C, średnia z 3 losowych przesunięć klatek (rozrzut < 0.01).

| fps | Accuracy | Wykryci cheaterzy | Fałszywe alarmy | AUC | Wykryci przy 10% fałsz. alarmów |
|---|---|---|---|---|---|
| 128 (interp.) | 0.827 | 94% | 18% | 0.912 | 73% |
| **64 (oryginał)** | 0.889 | 76% | 10% | 0.918 | **76%** |
| 60 | 0.897 | 71% | 9% | 0.915 | 74% |
| 48 | 0.909 | 59% | 7% | 0.911 | 72% |
| 32 | 0.916 | 38% | 4% | 0.898 | 64% |
| **30** | 0.917 | 32% | 4% | 0.896 | **64%** |
| 24 | 0.925 | 25% | 3% | 0.886 | 60% |
| 20 | 0.924 | 18% | 2% | 0.880 | 58% |
| **16** | 0.931 | 14% | 1% | 0.875 | **57%** |
| 12 | 0.934 | 7% | 0.4% | 0.871 | 56% |
| 8 | 0.933 | 0% | 0% | 0.873 | 55% |

Kolumny:
* **Wykryci cheaterzy / Fałszywe alarmy** – z progiem decyzyjnym autorów (ustalonym na 64 tickach);
  fałszywe alarmy = odsetek uczciwych graczy oznaczonych jako cheaterzy.
* **AUC** – jak dobrze model *układa* graczy od najbardziej do najmniej podejrzanych (bez progu).
* **Wykryci przy 10% fałszywych alarmów** – ilu cheaterów złapiemy, jeśli próg przestawimy tak,
  żeby oznaczać 10% uczciwych graczy (tyle, ile ma oryginał). To najuczciwsze porównanie.

### Wnioski

1. **Accuracy nie nadaje się do tego badania.** Rośnie przy niższym fps tylko dlatego, że model
   przestaje kogokolwiek oznaczać – przy 93% uczciwych graczy „nikt nie oszukuje” daje 0.93.
2. **Model z 64 ticków na wideo 30 fps z oryginalnym progiem jest bezużyteczny** – łapie 32%
   cheaterów zamiast 76%. Wyniki modelu przesuwają się w dół, bo snapy aimbota (kilka ticków)
   wygładzają się przy niższym fps i cheaterzy wyglądają „bardziej ludzko”.
3. **Po przekalibrowaniu progu informacja w dużej mierze zostaje**: 60 fps → 74%, 30 fps → 64%,
   16 fps → 57% wykrytych cheaterów (przy 10% fałszywych alarmów). AUC spada łagodnie
   (0.918 → 0.896 przy 30 fps).
4. **Upsampling do 128 przez interpolację nie pomaga** – AUC lekko spada, fałszywych alarmów
   przybywa. Interpolacja nie tworzy nowej informacji o ruchu celownika.
5. Na poziomie pojedynczego killa model jest słaby (AUC ~0.75); dobry wynik na poziomie meczu
   bierze się z uśrednienia wielu killi gracza. Przy wideo trzeba mieć nagrane kilka–kilkanaście
   killi na gracza.

### Ten sam test na 35 surowych demach

426 eliminacji (172 cheaterskie), 68 graczo-meczów, tylko 7 cheaterów.

| fps | AUC eliminacji (35 dem) | AUC eliminacji (pełny test) |
|---|---|---|
| 128 | 0.699 | 0.730 |
| 64 | 0.741 | 0.746 |
| 30 | 0.733 | 0.736 |
| 16 | 0.710 | 0.723 |

Na poziomie eliminacji mały zbiór pokazuje ten sam trend co pełny. Na poziomie meczu
(7 cheaterów) wyniki są przypadkowe – dlatego główne wnioski opieramy na pełnym zbiorze testowym.

## 4. Uwagi do papieru (ważne przy cytowaniu)

* **„FPR” w papierze to nie FPR** – ich skrypt liczy w praktyce `1 − weighted precision`
  (w Tabeli 3 FPR + Precision = 1.000 w każdym wierszu). „Weighted recall” = accuracy.
* „90.7% recall przy 4.1% FPR” z abstraktu to w rzeczywistości accuracy i 1 − precision.
  Faktycznie: **76% wykrytych cheaterów przy 10% fałszywych alarmów** (wg predykcji autorów),
  ok. 2 na 3 oskarżonych to uczciwi gracze (precision ≈ 0.35).
* Współrzędne celownika są zaokrąglane do pikseli (1 px = 0.19°) – w 48% ticków prędkość = 0.
* W oryginale okna przesuwne zachodzą na sąsiednie eliminacje (~5% okien przy 64 fps, ~25% przy
  16 fps) – w naszym badaniu domyślnie okna nie przekraczają granic eliminacji.

## 5. W toku

**Sweep: XGuardian trenowany od zera na każdym fps** (11 wartości 128–8, 3 powtórzenia,
33 treningi, ~8–9 h). Odpowie, czy model uczony od razu na danych 30/16 fps wypada lepiej niż
model z 64 ticków z przekalibrowanym progiem (czyli: czy warto trenować na danych z wideo).
Wyniki: `runs/sweep_paper/results.csv`, wykres: `python experiments/plot_sweep.py runs/sweep_paper`.

## 6. Co dalej (propozycje)

* Dodać do trajektorii **szum / ograniczoną precyzję kąta** symulującą błąd estymacji z obrazu
  (np. ±0.1°, ±0.5°, ±1°) – to powie, jak dokładny musi być nasz pipeline CV.
* Symulacja **gubienia klatek** / zmiennego fps nagrania.

## 7. Pliki

| plik | co |
|---|---|
| `README.md` | opis kodu i komend |
| `runs/paper_ABC_global/` | nasza reprodukcja papieru |
| `runs/pretrained_authors/results.csv` | model autorów × fps (tabela z sekcji 3) |
| `runs/dem_authors/results.csv` | test na 35 surowych demach |
| `runs/sweep_paper/` | sweep (w toku) |

Dane na dysku: ~0.56 GB (C:) + 300 KB wyciągów z dem (D:).
