# XGuardian – reprodukcja (PyTorch) + badanie downsamplingu

Reprodukcja INSPECTOR-a z *XGuardian* (Zhang, Sun, Qian, USENIX Security '26, arXiv 2601.18068)
na oficjalnym zbiorze CS2, przepisana 1:1 z oficjalnego kodu Keras na PyTorch (GPU na Windows),
plus narzędzia do sprawdzania zależności **częstotliwość próbkowania trajektorii celownika ↔ skuteczność**.

## Struktura

| plik | co robi |
|---|---|
| `tools/remote_zip.py` | wyciąga pojedyncze pliki z 22 GB zipa na Zenodo (HTTP Range) |
| `xguardian/data.py` | wczytuje `Train/Validation/Test_cleaned.csv` (splity A/B/C), cache `.npz` |
| `xguardian/resample.py` | downsampling 64 tick → `fps` + liczenie cech (Eq. 1–6) |
| `xguardian/models.py` | GRU-CNN (Tab. 14) i MLP agregujący (Tab. 15), init jak w Keras |
| `xguardian/pipeline.py` | okna → GRU-CNN → MLP per eliminacja → RandomForest per gracz-mecz, metryki |
| `run_xguardian.py` | pojedynczy run (CLI) |
| `experiments/sweep_downsampling.py` | sweep po fps × seed → `results.csv` |
| `experiments/eval_saved.py` | ponowna ewaluacja zapisanych modeli sweepu → `results_tpr.csv` (TPR przy 5/10% FPR) |
| `experiments/plot_sweep.py` | wykres metryk vs fps |
| `check_features.py` | test: przy 64 fps cechy == oficjalne cechy z CSV |

## Dane

Pobrane już do `data/zenodo/Design/dataset/` (3 × ~175 MB). Ponowne pobranie:

```
python tools/remote_zip.py get home2/data1/J.Zhang/XGuardian/XGuardian/Design/dataset/Train_cleaned.csv \
   home2/data1/J.Zhang/XGuardian/XGuardian/Design/dataset/Validation_cleaned.csv \
   home2/data1/J.Zhang/XGuardian/XGuardian/Design/dataset/Test_cleaned.csv --out data/zenodo
```

Każda próbka = 96 kolejnych ticków wokół killa (−63/+32), `x,y` = pitch/yaw → piksele 1920×1080
(Algorithm 1, **rzutowane na int**). Liczności zgadzają się z Tab. 2 (A: 10334 elim., 108 cheaterów…).

## Jak działa downsampling (`xguardian/resample.py`)

Sygnał źródłowy: 64 tick/s. Docelowo `fps` klatek/s, r = 64/fps ticków na klatkę.

* `--mode hold` (domyślnie) – klatka pokazuje stan ostatniego ticka (`x(floor(t))`);
  `--mode linear` – interpolacja między tickami (yaw rozwijany przez granicę 0/1920).
* `--phase random` (domyślnie) – losowe przesunięcie klatek względem ticków (wideo nie jest
  zsynchronizowane z serwerem); `zero` – wyrównane.
* `--flags or` (domyślnie) – `isFiring/isKilling` = czy zdarzenie wystąpiło w tickach pokrytych
  przez klatkę; `sample` – tylko z próbkowanego ticka (zdarzenia mogą zniknąć).
* Cechy liczone tak samo jak w oryginale, z `dt = r` (jednostki px/tick → porównywalne między fps).
* Okno eliminacji zawsze obejmuje ten sam czas (~1.5 s); przy niższym fps jest w nim mniej klatek
  (64→96, 30→43, 16→22, 8→10). Okno przesuwne `--window` (domyślnie 6 klatek) – można zmienić.

Przy 64 fps wynik jest identyczny z oficjalnymi cechami (max |diff| 2e-7, `python check_features.py`).

## Uruchamianie

```
# 1) reprodukcja papieru (oryginalne okienkowanie "global", hiperparametry z papieru)
python run_xguardian.py --out runs/paper_ABC_global --windowing global

# 2) pojedynczy run przy 30 fps
python run_xguardian.py --out runs/fps30 --train-fps 30

# 3) model trenowany na 64 tick, testowany przy wielu fps (jedno trenowanie)
python run_xguardian.py --out runs/cross --extra-test-fps 60,30,24,16,8

# 4) pełny sweep (matched + cross), szybki profil, 3 seedy, potem wykres
python experiments/sweep_downsampling.py --out runs/sweep_fast --profile fast --seeds 0,1,2
python experiments/plot_sweep.py runs/sweep_fast

# 5) sweep z wynikami w PODSUMOWANIE.md (profil paper, ~6 h na RTX 3060) + TPR przy 10% FPR
python experiments/sweep_downsampling.py --out runs/sweep_paper --profile paper --seeds 0,1,2 --family both
python experiments/eval_saved.py runs/sweep_paper
python experiments/plot_sweep.py runs/sweep_paper
```

Profile: `paper` = batch 256, EarlyStopping 50, ReduceLR 20 (≈17 s/epokę przy 64 fps na RTX 3060);
`fast` = batch 1024, patience 12/5, max 80 epok. Każdy hiperparametr można nadpisać flagą.

Wyniki runu: `metrics.json` (train/val/test, match + elimination + window), `log.txt`,
`history_*.csv`, `*_predictions_test.csv`, wagi `.pt`.

## Modele autorów i surowe dema (.dem)

| plik | co robi |
|---|---|
| `xguardian/pretrained.py` | ładuje opublikowane modele Keras 3 autorów (`.keras`) do PyTorch |
| `run_pretrained.py` | model autorów (bez trenowania) na teście przy dowolnym fps |
| `tools/stream_raw.py` | strumieniuje surowe archiwum (13 × 48 GB `tar.zst`) i wyciąga wybrane dema |
| `tools/dem_extract.py` | parsuje `.dem` (demoparser2 = parser awpy2) → okna eliminacji z surowych float pitch/yaw |
| `run_dem.py` | ścieżka CSV vs ścieżka .dem na tych samych eliminacjach, model autorów, dowolny fps |

```
python run_pretrained.py --fps 128,64,60,48,32,30,24,20,16,12,8 --seeds 0,1,2 --out runs/pretrained_authors
python tools/stream_raw.py extract --want data/want_BC.txt --out D:/xguardian_raw/zips --last-part 1
python tools/dem_extract.py --zips D:/xguardian_raw/zips --out D:/xguardian_raw/samples --watch
python run_dem.py --samples D:/xguardian_raw/samples --fps 128,64,32,16 --seeds 0,1,2
```

Zweryfikowane:
* port modeli autorów jest dokładny: przy 64 tick acc 0.889 / F1w 0.907 / recall 0.756 / FPR 0.101 –
  identycznie jak ich opublikowane predykcje (średnia |Δp| per eliminacja 1e-4);
* dema → okna: `x,y` i `isFiring` zgadzają się z oficjalnym CSV w 100% ticków;
* downsampling logów z .dem (`hold`) daje **bit-identyczne** predykcje jak downsampling z CSV
  (Algorithm 1 to operacja punktowa per tick) → do downsamplingu wystarcza CSV (pełny test set),
  .dem jest potrzebne tylko do upsamplingu (interpolacja prawdziwych kątów float, nie pikseli).

## Różnice vs papier / uwagi metodologiczne

* **"FPR" w papierze to nie FPR.** `round_eval_metrics_stats.py` liczy per-klasę odsetek błędnych
  predykcji w kolumnie macierzy pomyłek i waży – to jest dokładnie `1 − weighted precision`
  (w Tab. 3 FPR + Precision = 1.000 w każdym wierszu). "Weighted recall" = accuracy z definicji.
  Pipeline raportuje oba: `paper_fpr` (do porównania z papierem) i `true_fpr` = FP/(FP+TN) dla
  uczciwych graczy, plus precision/recall/F1 klasy *cheater* oraz ROC-AUC/PR-AUC (bez progu –
  najlepsze do krzywej fps→skuteczność).
* **Okienkowanie.** Oryginał tnie okna po sklejonych próbkach, więc 5 okien na próbkę
  zaczyna się w poprzedniej eliminacji. Przy 64 fps to ~5%, ale przy 16 fps już ~25% okien → zaburza
  badanie downsamplingu. Co ważniejsze, przez cechę `tick` te okna przenoszą **odstęp od poprzedniego
  killa** – tempo zabijania, które samo daje AUC 0.93 (szczegóły: `PODSUMOWANIE.md`, sekcja 3).
  Domyślnie `per_sample` (okna nie przekraczają granic), `--windowing global` = wierne odtworzenie.
* **Cecha `tick`** = surowy numer ticka w meczu (standaryzowany) – tak jak w papierze (Tab. 5).
* **RandomForest** na poziomie meczu jest uczony na predykcjach ze zbioru treningowego (jak w
  oryginale); `--match-fit val` uczy go na walidacji.
* Etykieta eliminacji = etykieta gracza (cheater/nie) – wszystkie killi cheatera są "pozytywne".
* PyTorch zamiast TF: TF 2.13 na Windows nie ma GPU. Parametry zgadzają się co do sztuki
  (57 217 trenowalnych w GRU-CNN, 6 849 w MLP), init/BN/LN/Adam jak w Keras.
