# Środowisko GPU do prób renderowania przez SSH

**Nowsza próba tego samego dnia:** [WSLg został rzeczywiście uruchomiony, Steam zalogowany, OpenGL i Vulkan wykryły RTX 5070 Ti](WSLG.md). Gra nadal nie dała zwalidowanego MP4: WineD3D wywraca się na teksturach, DXVK/Dozen nie ma wymaganych funkcji D3D11, a bezpośredni Vulkan kończy błędami poleceń. Poniższy pierwotny test Xorg nie jest ogólnym dowodem braku grafiki w WSL.

**Stan sprawdzony 22.11.2026:** oba obrazy zbudowane, oba kontenery uruchomione na lokalnym Docker Desktop/WSL2. NVIDIA, NVENC i wymuszony NVDEC działają. Vulkan nie znajduje sterownika fizycznego GPU, Xorg nie znajduje urządzenia do ekranu. Render CS2 w Dockerze **nie został wykonany**. Dalsze lokalne renderowanie realizuje działający renderer Windows, opisany w `docs/grant-comparison.md`.

`compose.probe.yaml` to mały test GPU/video/Vulkan bez Steam i gry. `compose.lab.yaml` uruchamia eksperymentalny pulpit GPU z Xorg na bazie Selkies 26.04, przypięty do faktycznie pobranego digestu. Nie uruchamia automatycznie CS2. Wymagań graficznych nie można zastąpić pozytywnym wynikiem `nvidia-smi`.

Niezależny [obraz pipeline'u CPU](../pipeline/README.md) został zbudowany i rzeczywiście sparsował ten sam pełny dodatni DEM w kontenerze; sprawdził też gotowe MP4. Ta część Dockera działa już teraz. Nie oznacza to działającego renderowania gry w kontenerze.

## Doprecyzowanie: możliwa alternatywa dla WSL

Nieudana próba natywnego Xorg/NVIDIA w obrazie Selkies **nie dowodzi braku możliwości grafiki w WSL**. WSLg ma inną ścieżkę: wirtualne GPU `/dev/dxg`, biblioteki `/usr/lib/wsl` i udostępniane gniazda X11/Wayland. Microsoft opisuje ich użycie również przez kontenery: [WSLg — containerized GUI and vGPU](https://github.com/microsoft/wslg/blob/main/samples/container/Containers.md). W obecnym pliku lab tej integracji nie skonfigurowano; ustawia on własny ekran Xorg `:20` dla natywnego Linux.

Na tym komputerze odczytano WSLg 1.0.71 i WSL 2.6.3; zarejestrowana jest tylko dystrybucja `docker-desktop`. Można osobno przygotować zwykłą dystrybucję WSL i kontener korzystający z WSLg, następnie sprawdzić sprzętowy OpenGL i możliwości Vulkan przez odpowiednią warstwę Mesa. Nie testowano jeszcze tej alternatywy. Wymagań CUDA/NVENC nie wolno utożsamiać z możliwościami OpenGL/Vulkan. Nie należy instalować natywnego sterownika Linux NVIDIA do WSL — [NVIDIA wymaga sterownika Windows](https://docs.nvidia.com/cuda/wsl-user-guide/).

Nawet udana grafika WSLg pozostawi osobny test zgodności CS2/HLAE i mostu kamery Windows przez Wine/Proton. WSLg jest zależne od hosta Windows i nie jest docelową konfiguracją serwera grantowego z natywnym Linux. Dla serwera pozostaje osobna ścieżka Xorg/EGL/NVIDIA. Bieżącego renderowania Windows nie przerwano przy tym rozpoznaniu.

## Na natywnym serwerze Linux z NVIDIA

Administrator zapewnia Docker Engine + Compose, sterownik NVIDIA z obsługą grafiki oraz NVIDIA Container Toolkit. Według dokumentacji użytego obrazu potrzeba Toolkit co najmniej 1.20.1. Pakiet sterownika wyłącznie do compute/headless może być niewystarczający. Kontener potrzebuje uprawnień GPU `compute,utility,graphics,video,display,compat32`; nie wymaga `--privileged` ani montowania ekranu hosta.

Skopiuj kod projektu, bez `data/`, `vendor/`, `.venv/`, `XGuardian*/`, plików `.env`. Kontekst budowy jest celowo ograniczony `.dockerignore` do kilku niewielkich plików; nie wysyłaj datasetu jako kontekstu. Sprawdzony transfer kontekstu obrazu probe wyniósł około 11 KB.

Z katalogu głównego projektu:

```bash
docker compose -f docker/headless/compose.probe.yaml build
docker compose -f docker/headless/compose.probe.yaml run --rm probe
cat docker/headless/reports/gpu.json
```

Kod 2 oznacza brak wymaganego elementu; lista `blockers` wskazuje konkretny problem. Dekoder jest wymuszony jako `h264_cuvid`, aby udany fallback na CPU nie udawał działającego NVDEC. Nawet `infrastructure_ready` nie potwierdza gry — pole `cs2_render_verified` pozostaje false.

Do testu ekranu:

```bash
export PNW_LAB_PASSWORD="$(openssl rand -hex 24)"
docker compose -f docker/headless/compose.lab.yaml build
docker compose -f docker/headless/compose.lab.yaml up -d
docker compose -f docker/headless/compose.lab.yaml exec -T lab \
  python3 /opt/pnw/preflight.py --mode graphics --output /workspace/graphics.json
cat docker/headless/state/work/graphics.json
docker compose -f docker/headless/compose.lab.yaml logs --tail 100
docker compose -f docker/headless/compose.lab.yaml down
```

`PNW_LAB_PASSWORD` to hasło użytkownika kontenera, **nie hasło Steam**. Zachowaj je w swoim środowisku, jeśli chcesz potem logować się do pulpitu. Pamięć domu i pracy pozostaje w `docker/headless/state/`. Te pliki i lokalne `.env` są wyłączone z kontroli wersji. Nie udostępniaj ich jako pakiet kodu lub danych.

Domyślnie nie ma żadnego portu hosta. Opcjonalny widok do pierwszego logowania/testów:

```bash
docker compose -f docker/headless/compose.lab.yaml -f docker/headless/compose.debug.yaml up -d
# Na swoim laptopie, w osobnym terminalu:
ssh -L 8080:127.0.0.1:8080 user@server
```

Następnie lokalnie otwórz `http://127.0.0.1:8080`. Port jest wystawiany wyłącznie na loopback serwera. Potem usuń debugowy kontener przez `down` i uruchom sam plik lab, bez portu. Steam Guard może wymagać interakcji; nie omijamy go i nie zapisujemy hasła Steam w skrypcie. Logowanie nie było lokalną blokadą — test zatrzymał się wcześniej, na grafice.

## Co jeszcze blokuje właściwy renderer

Nasz sprawdzony pipeline używa **Windows CS2 1.39.8.3 + HLAE + mostu kamery Win32**, sprawdzającego dokładny hash `client.dll`. Linux CS2 ma inny moduł i nie obsłuży automatycznie tego mostu. HLAE nie deklaruje natywnego wsparcia Linux; użycie Wine/Proton wymaga osobnego testu. Sam kontener Selkies nie rozwiązuje tego problemu.

Po pozytywnym teście infrastruktury potrzebny jest rzeczywisty test Windows CS2/HLAE przez Wine/Proton i Windows Python, zgodne historyczne depoty oraz kontrola kamery, dziesięciu POV, ticków, dźwięku, FPS i pełnego dekodowania. Alternatywą jest osobny natywny adapter Linux, którego obecnie nie ma. Dlatego nie ma komendy, która przedstawiałaby niezweryfikowane środowisko jako gotowy renderer. Nie mamy jeszcze dostępu SSH do serwera grantowego, więc jego wyniku nie można potwierdzić na podstawie lokalnego WSL.

Raporty faktycznych lokalnych prób: `reports/gpu.json`, `reports/graphics.json`, `reports/lab-startup.log`, `reports/probe-run.log`. Po próbie kontener lab został zatrzymany. Nie kasowano cudzych obrazów, wolumenów ani kontenerów.

## Dokumentacja wykorzystana przy wdrożeniu

- [NVIDIA: GPU i capabilities dla kontenerów](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/docker-specialized.html).
- [Selkies: wymagania i środowisko grafiki bez monitora](https://github.com/selkies-project/docker-selkies-glx-desktop).
- [HLAE: wsparcie Linux](https://github.com/advancedfx/advancedfx/wiki/FAQ#does-hlae-work-on-linux).

Pliki Compose i preflight są sprawdzone lokalnie; dostępność grafiki na docelowym serwerze oraz render gry pozostają niewykonanymi testami.
