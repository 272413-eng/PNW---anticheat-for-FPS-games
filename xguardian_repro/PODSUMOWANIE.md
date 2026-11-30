# XGuardian a częstotliwość próbkowania – podsumowanie

**Pytanie:** czy detektor cheatów XGuardian (Zhang i in., USENIX Security '26) zadziała na trajektorii
celownika wyciągniętej z nagrania .mp4 w 60 / 30 / 16 fps, skoro autorzy używają logów serwera
CS2 w 64 tickach? Jak zmienia się skuteczność przy downsamplingu logów (i przy upsamplingu do 128)?

## Odpowiedź w skrócie

**1. Samo fps nagrania nie jest problemem – pod warunkiem, że model trenujemy na danych w tym samym fps.**
XGuardian wytrenowany na 30, 16, a nawet 8 fps działa tak samo dobrze jak na 64 tickach.
Model wytrenowany na 64 tickach i puszczony na danych o niższym fps traci tym więcej, im niższy fps.

| fps nagrania | model z 64 ticków | model trenowany na tym fps |
|---|---|---|
| 64 (oryginał) | AUC 0.805 · 32% wykrytych | – |
| 60 | 0.806 · 32% – **bez straty** | 0.815 · 36% – **bez straty** |
| 30 | 0.773 · 26% – strata | 0.808 · 29% – **bez straty** |
| 16 | 0.749 · 21% – wyraźna strata | 0.820 · 29% – **bez straty** |
| 8 | 0.725 · 11% – duża strata | 0.802 · 27% – **bez straty** |
| 128 (interpolacja) | 0.765 · 20% – gorzej | 0.772 · 26% – gorzej |

„% wykrytych” = odsetek cheaterów złapanych przy progu ustawionym tak, żeby fałszywie oskarżać
10% uczciwych graczy. Średnia z 3 treningów; rozrzut między treningami ok. ±0.01–0.02 AUC i ±2–6 pp.

**2. Uwaga – sam sygnał z celowania jest słaby.** Liczone wyłącznie na ruchu celownika XGuardian
łapie ok. **30% cheaterów przy 10% fałszywych alarmów** (AUC ≈ 0.81), a nie 76% (AUC 0.92) jak w
papierze. Wysoki wynik z papieru w dużej części bierze się z **tempa zabijania**: w oryginalnym
kodzie odstęp czasu od poprzedniego killa przecieka do modelu przez sposób cięcia okien (sekcja 3).

**3. Upsampling do 128 przez interpolację niczego nie daje** – wszędzie jest gorzej niż przy 64.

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
6. **Sweep:** 33 treningi od zera (11 wartości fps × 3 seedy), ok. 6 h na RTX 3060.

## 2. Weryfikacja – czy to na pewno działa jak u autorów

| test | wynik |
|---|---|
| nasze trenowanie od zera, okna jak w oryginale (test, split C) | acc **0.870**, AUC 0.914 (papier: acc 0.889 ± 0.012) |
| model autorów w naszej implementacji | acc **0.889**, F1 **0.907** – dokładnie jak w papierze |
| predykcje vs predykcje autorów | średnia różnica 0.0001 na eliminację |
| trajektorie z `.dem` vs dane autorów | **100%** zgodności `x,y` i strzałów (426 eliminacji, 35 meczów) |
| downsampling logów z `.dem` vs z danych CSV | **identyczne** predykcje modelu |

Ostatni punkt jest kluczowy: konwersja kąta → piksel u autorów działa tick po ticku, więc
downsampling logów z dema i downsampling ich danych to matematycznie to samo. Dlatego wyniki
downsamplingu liczymy na **pełnym zbiorze testowym** (1881 graczo-meczów, 127 cheaterów),
a dema posłużyły jako dowód zgodności.

## 3. Odkrycie: skąd naprawdę bierze się wynik XGuardiana

XGuardian tnie trajektorię na okna po 6 ticków. W oryginalnym kodzie okna tnie się po **sklejonych**
eliminacjach, więc każda eliminacja dostaje 5 okien zaczynających się w **poprzedniej** eliminacji
(zwykle poprzednim killu tego samego gracza). Jedną z cech jest surowy numer ticka w meczu – w tych
5 oknach model widzi więc, **ile czasu minęło od poprzedniego killa**.

A tempo zabijania w tym zbiorze samo w sobie prawie idealnie wskazuje cheaterów:

| sygnał (zbiór testowy) | AUC na poziomie gracza |
|---|---|
| sama liczba killi gracza w meczu | **0.97** |
| sama mediana odstępu między killami (cheater 45 s, uczciwy 130 s) | **0.93** |
| XGuardian z papieru (model autorów) | 0.918 |

Test przyczynowy – ten sam model autorów, ta sama trajektoria, 64 ticki:

| wariant | AUC | wykryci przy 10% FPR |
|---|---|---|
| okna jak w oryginale (z 5 „pożyczonymi” oknami) | 0.918 | 76% |
| okna tylko z własnej eliminacji | **0.764** | **18%** |
| nasz model trenowany od zera, okna jak w oryginale | 0.914 | – |
| nasz model trenowany od zera, okna jak w oryginale, **bez cechy `tick`** (1 trening) | **0.823** | **35%** |
| nasz model trenowany od zera, okna tylko z własnej eliminacji (sweep) | 0.805 | 32% |

Usunięcie samej cechy `tick` (przy oryginalnych oknach) daje ten sam spadek co usunięcie
„pożyczonych” okien – czyli wyciek idzie właśnie przez numer ticka. Sama sieć na oknach (GRU-CNN)
jest we wszystkich wariantach tak samo słaba (AUC okien 0.61–0.62). Różnica powstaje dopiero przy
agregacji okien w eliminację, czyli tam, gdzie wchodzą „pożyczone” okna.

**Wniosek dla nas:** to, co XGuardian umie powiedzieć o *celowaniu*, to AUC ≈ 0.81 i ok. 30%
wykrytych cheaterów przy 10% fałszywych alarmów. Reszta to tempo killi – którego zresztą nie
trzeba wyciągać z ruchu celownika (z wideo widać killfeed). Uwaga: tak silny sygnał z samej liczby
killi to też cecha tego zbioru (cheaterzy w nim to głównie „rage”), na prawdziwych meczach
z dobrymi uczciwymi graczami nie musi działać tak dobrze.

Dlatego sweep (sekcja 4) liczymy z oknami tylko z własnej eliminacji – mierzy on wtedy wyłącznie
informację z ruchu celownika, czyli to, co chcemy wyciągać z wideo.

## 4. Wyniki sweepu – XGuardian trenowany od zera, tylko trajektoria celownika

![sweep](runs/sweep_paper/downsampling.png)

Niebieska linia: model trenowany i testowany na tym samym fps. Pomarańczowa: model trenowany na
64 tickach, testowany na danym fps. Pas = ± odchylenie standardowe z 3 treningów.

| fps | AUC: model z 64 | AUC: trenowany na fps | wykryci przy 10% FPR: model z 64 | wykryci: trenowany na fps |
|---|---|---|---|---|
| 128 (interp.) | 0.765 | 0.772 | 20% | 26% |
| **64** | 0.805 | 0.805 | 32% | 32% |
| 60 | 0.806 | 0.815 | 32% | 36% |
| 48 | 0.797 | 0.826 | 30% | 34% |
| 32 | 0.776 | 0.828 | 27% | 32% |
| **30** | 0.773 | 0.808 | 26% | 29% |
| 24 | 0.763 | 0.813 | 25% | 30% |
| 20 | 0.756 | 0.811 | 24% | 31% |
| **16** | 0.749 | 0.820 | 21% | 29% |
| 12 | 0.742 | 0.804 | 17% | 28% |
| 8 | 0.725 | 0.802 | 11% | 27% |

### Wnioski

1. **Trenowanie na docelowym fps usuwa całą stratę.** Krzywa „trenowany na fps” jest płaska od 8 do
   60 fps (AUC 0.80–0.83, wykrywalność 27–36%) – różnice mieszczą się w rozrzucie między treningami.
   Lekki spadek wykrywalności poniżej 30 fps (36% → 27–29%) jest na granicy szumu.
2. **Model z 64 ticków na niższym fps traci stopniowo**: 30 fps −0.03 AUC, 16 fps −0.06, 8 fps −0.08.
   To nie jest utrata informacji, tylko niedopasowanie – ruch przy 16 fps wygląda dla modelu inaczej
   niż ten, na którym się uczył.
3. **Interpolacja do 128 szkodzi** w obu wariantach – wygładzona trajektoria nie ma nowej informacji,
   a wygląda inaczej niż prawdziwe dane.
4. **Accuracy nie nadaje się do tego badania** (dolny środkowy wykres): przy modelu z 64 ticków rośnie
   przy niższym fps tylko dlatego, że model przestaje kogokolwiek oznaczać.
5. Dla projektu z wideo: **30 fps w zupełności wystarcza, 16 fps też**, jeśli model trenujemy
   na trajektoriach w tym samym fps (czyli np. downsamplowanych logach albo na trajektoriach z wideo).

## 5. Model autorów (opublikowane wagi) na danych o różnym fps

Ten test był zrobiony wcześniej, na modelu autorów bez dotrenowania i z oryginalnym cięciem okien
– czyli **z wyciekiem tempa killi z sekcji 3**. Przy niższym fps „pożyczone” okna stanowią coraz
większą część (5 z 96 przy 64 fps, 5 z 22 przy 16 fps), więc ta tabela miesza dwa efekty. Do
odpowiedzi na nasze pytanie lepszy jest sweep z sekcji 4. Zbiór testowy C, średnia z 3 losowych
przesunięć klatek (rozrzut < 0.01).

| fps | Accuracy | Wykryci cheaterzy (próg autorów) | Fałszywe alarmy | AUC | Wykryci przy 10% fałsz. alarmów |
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

Wniosek, który z tego zostaje: **modelu z 64 ticków nie wolno puszczać na wideo z oryginalnym progiem**
– przy 30 fps łapie 32% cheaterów zamiast 76%, bo jego wyniki przesuwają się w dół.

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

## 6. Uwagi do papieru (ważne przy cytowaniu)

* **Wyciek tempa killi przez cięcie okien** – sekcja 3. Bez niego AUC spada z 0.92 do ok. 0.81.
* **„FPR” w papierze to nie FPR** – ich skrypt liczy w praktyce `1 − weighted precision`
  (w Tabeli 3 FPR + Precision = 1.000 w każdym wierszu). „Weighted recall” = accuracy.
* „90.7% recall przy 4.1% FPR” z abstraktu to w rzeczywistości accuracy i 1 − precision.
  Faktycznie: **76% wykrytych cheaterów przy 10% fałszywych alarmów** (wg predykcji autorów),
  ok. 2 na 3 oskarżonych to uczciwi gracze (precision ≈ 0.35).
* Współrzędne celownika są zaokrąglane do pikseli (1 px = 0.19°) – w 48% ticków prędkość = 0.
* Na poziomie pojedynczego killa model jest słaby (AUC 0.65–0.75); wynik na poziomie meczu bierze
  się z uśrednienia wielu killi gracza – przy wideo trzeba mieć kilka–kilkanaście killi na gracza.

## 7. Co dalej (propozycje)

* Dodać do trajektorii **szum / ograniczoną precyzję kąta** symulującą błąd estymacji z obrazu
  (np. ±0.1°, ±0.5°, ±1°) – to powie, jak dokładny musi być nasz pipeline CV.
* Symulacja **gubienia klatek** / zmiennego fps nagrania.
* Tempo killi jako **osobny, jawny sygnał** (killfeed z wideo) – mocny w tym zbiorze, ale trzeba
  sprawdzić, czy nie oznacza po prostu dobrych graczy.

## 8. Pliki

| plik | co |
|---|---|
| `README.md` | opis kodu i komend |
| `runs/sweep_paper/` | sweep: `results.csv`, `results_tpr.csv`, `summary_*.csv`, `downsampling.png` |
| `runs/paper_ABC_global/` | nasza reprodukcja papieru (okna jak w oryginale) |
| `runs/paper_ABC_global_notick/` | kontrola: okna jak w oryginale, bez cechy `tick` |
| `runs/pretrained_authors/results.csv` | model autorów × fps (tabela z sekcji 5) |
| `runs/pretrained_authors_per_sample/results.csv` | model autorów bez „pożyczonych” okien (sekcja 3) |
| `runs/dem_authors/results.csv` | test na 35 surowych demach |

Dane na dysku: ~0.6 GB (C:) + 300 KB wyciągów z dem (D:).
