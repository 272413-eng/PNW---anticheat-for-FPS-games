# Sprawdzony pipeline CPU w kontenerze

Ten obraz obsługuje parsowanie DEM i dotychczasowe etapy przetwarzania wideo/manifestów. **Nie uruchamia CS2 ani HLAE.** Wymaga Docker Engine/Compose, bez GPU.

Z katalogu głównego:

```bash
docker build -f docker/pipeline/Dockerfile -t pnw-pipeline:local .
mkdir -p outputs
docker run --rm --cpus 2 --memory 4g \
  --mount "type=bind,source=/absolute/path/match.dem,target=/input/demo.dem,readonly" \
  --mount "type=bind,source=$PWD/outputs,target=/work" \
  pnw-pipeline:local parse --input /input/demo.dem --output /work/parsed
```

W PowerShell podaj rzeczywistą bezwzględną ścieżkę Windows w `source=`, np. `C:\PNW\...\match.dem`; argument `--mount` pozostaje jednym argumentem w cudzysłowie. Wejście montujemy tylko do odczytu. Wyniki są w katalogu hosta `outputs/parsed`: eventy Parquet, `parse-report.json`, hash DEM i wersja parsera.

Sprawdzono lokalnie **rzeczywisty dodatni mecz** `g151-n-20231226230442743902713` (73 MB, patch 13983). Kontener zakończył pracę kodem 0, około **2,62 s wraz ze startem Dockera** przy ograniczeniu do 2 CPU / 4 GB. Odczytał 15 round_start, 15 round_end, 112 player_death; SHA oryginału zgodny `beeacc50b744b38dedd60bd8ed97e8d014f41e239a1e9ca391f3cc699c3e8ace`. Raport wykonania: `C:/PNW/data/docker-pipeline-check/run-receipt.json`; dane: `parsed/parse-report.json` i trzy Parquet. Ten pojedynczy pomiar nie jest benchmarkiem wielu dem ani pomiarem maksymalnego RAM.

Sprawdzono również pełne programowe dekodowanie przykładowego MP4 pierwszego gracza z gotowych profili przez `pnw.video.validate_video` wewnątrz kontenera. Faktyczne profile i wyniki są w `data/docker-pipeline-check/video-qc.json`. Nie ma tu cichego zastąpienia renderera parsowaniem: piksele tych MP4 wcześniej wygenerowała gra Windows, a kontener tylko je sprawdził.

Następnie sprawdzono **wszystkie 40 MP4** w `all-video-qc.json`: pełne dekodowanie, SHA, parametry, czas, jednolite PTS i brak czarnych klatek; około 180,64 s. 26 plików przeszło również heurystykę ruchu, 14 dostało wyłącznie flagę małego ruchu ≥2 s do przeglądu. To może być zwykłe stanie podczas zakupów. Zestaw kompletnych czwórek bez tych flag liczy 20 MP4. Kontekst hashów i ograniczeń kontenera: `all-video-qc-context.json`.

Pozostałe polecenia: `docker run --rm pnw-pipeline:local --help`. Etapy normalize/validate wymagają odpowiednich konfiguracji i montowań; ścieżki Windows trzeba zastąpić ścieżkami widzianymi wewnątrz kontenera. W tej próbie nie uruchamiano pobierania całego XGuardian ani zdalnych integracji. Kontrakt i etykiety pozostają takie same jak w projekcie.
