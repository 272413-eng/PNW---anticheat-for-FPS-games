# Rzeczywista próba WSLg — 22 listopada 2026

## Wynik

Uruchomiono kontener z dostępem do WSLg, zalogowano Steam z pomocą użytkownika i rzeczywiście uruchamiano historyczny Windows CS2 1.39.8.3 przez Wine. **Nie uzyskano zwalidowanego eksportu DEM → MP4 w kontenerze.**

| Etap | Wynik |
|---|---|
| Docker Desktop + Ubuntu WSL2 | Działa, osobna dystrybucja `PNW-Render` |
| Sprzętowy OpenGL | D3D12 / RTX 5070 Ti, OpenGL 4.6, Accelerated=yes |
| NVENC / wymuszony NVDEC | Rzeczywisty test syntetycznego kodowania/dekodowania przeszedł |
| Vulkan na GPU | Dozen / Mesa 26.0.8, **device API 1.2.335**, vendor 0x10de |
| Logowanie Steam | Wykonane samodzielnie przez użytkownika; gra uzyskała dostęp do Steam API |
| Gra przez WineD3D / OpenGL | Access violation przy przesyłaniu tekstury w `wined3d_texture_gl_upload_data` |
| Gra przez DXVK 1.10.3 / Dozen | Brak obsługi wymaganego poziomu D3D11 |
| Windows CS2 `-vulkan` / Dozen | Limit czasu, brak potwierdzonego obrazu; `VK_ERROR_OUT_OF_DEVICE_MEMORY` przy `vkEndCommandBuffer` |
| HLAE i prawidłowe POV w kontenerze | Niezweryfikowane — test zatrzymał się na podstawowym odtwarzaniu gry |

Zapytania Vulkan wskazują m.in. `tessellationShader=false`, `multiViewport=false`, `dualSrcBlend=false`, `fullDrawIndexUint32=false`. DXVK wymaga części tych funkcji dla D3D11. Nie zmieniano tych wartości na pozornie obsługiwane. Sam Vulkan 1.2 oraz wykrycie GPU nie potwierdzają możliwości uruchomienia CS2.

Kod błędu pamięci z próby natywnego Vulkan nie jest pomiarem wymaganej pojemności VRAM. Podczas rozpoznania urządzenie miało dużo wolnej pamięci i nie odnotowano zabicia procesu przez OOM kontenera. Przyczyna tego błędu w eksperymentalnym sterowniku nie została ostatecznie ustalona.

## Środowisko i dane

- WSL 2.6.3, WSLg 1.0.71; Ubuntu 24.04 w `C:/PNW/data/wsl/PNW-Render`.
- Klient i prefix w Linux ext4: `/opt/pnw-render/cs2` i `/opt/pnw-render/prefix`. Dysk wirtualny tej dystrybucji jest na C.
- Kopia plików gry do ext4 trwała około 263 s; około 35 GB. Uruchomienie EXE bezpośrednio z udziału Windows powodowało wcześniejszą awarię na początku programu. Kopia do ext4 przeszła dalej, aż do inicjalizacji grafiki.
- SHA `client.dll`: `0422adbf3f12b95bc8ccc020d0054dcfa73e3f2a085d1a6b80909998e455076c`, zgodny z wersją używaną na Windowsie.
- Wine staging 11.21, Wine Mono 11.3.0, Steam z oficjalnego instalatora Valve.
- Kontener `pnw-wslg-render`, obraz `pnw-headless-lab:local`; limit 8 CPU, 10 GiB pamięci i 2 GiB `/dev/shm`. Gra zawsze `-insecure`, wyłącznie lokalny DEM.
- Nowy klient, prefix i wyniki są na C. Docker Desktop korzysta z dotychczasowego, globalnego magazynu obrazów; nie przenoszono istniejącego magazynu aplikacji.

Prefix zachowuje prywatną sesję Steam. Do pakietów kodu/danych nie dołączać prefixu, domu użytkownika ani minidumpów gry. `data/` jest wyłączone z kontroli wersji. Przygotowane wcześniej paczki pilota nie zawierają tych danych.

Po zakończeniu prób zatrzymano oba własne kontenery (`pnw-wslg-render` i pomocniczy `pnw-wslg-session`), pozostawiając klienta i sesję w prywatnym prefixie. Kolejka Windows nadal pracuje. Nowe uruchomienia skryptu wyłączają odziedziczony test zdrowia Selkies, ponieważ ten ekran zastępuje WSLg; źródłowy klient Windows montują tylko do odczytu.

## Powtarzanie prób

Skrypt diagnostyczny: `C:/PNW/scripts/test_wslg.py`.

```powershell
cd C:\PNW
.venv\Scripts\python.exe scripts\test_wslg.py status
.venv\Scripts\python.exe scripts\test_wslg.py probe
.venv\Scripts\python.exe scripts\test_wslg.py probe --backend vulkan

# Rzeczywiste próby uruchomienia gry; obecnie nie są udanym rendererem:
.venv\Scripts\python.exe scripts\test_wslg.py game --backend wined3d
.venv\Scripts\python.exe scripts\test_wslg.py game --backend dxvk
.venv\Scripts\python.exe scripts\test_wslg.py game --backend vulkan
```

`start` tworzy przygotowany kontener; `steam` otwiera jego klienta Steam; `prepare-client` kopiuje już przygotowane pliki gry do ext4, gdy gra nie pracuje; `stop` zatrzymuje kontener. Ponowne użycie istniejącego zatrzymanego kontenera: `docker start pnw-wslg-render`. Logowanie/Steam Guard wykonuje użytkownik. Stanowisko z tej próby ma już potrzebne klienty i prefix; skrypt nie jest bezobsługowym instalatorem kompletnego renderera.

Instalacja użytej dystrybucji została faktycznie wykonana:

```powershell
wsl --install Ubuntu-24.04 --name PNW-Render --location C:\PNW\data\wsl\PNW-Render --no-launch --web-download
```

Włączono integrację Docker Desktop tylko dla `PNW-Render`. Kopia wcześniejszych ustawień jest w `data/private/docker-settings-before-wslg.json`. Nie zmieniano domyślnej dystrybucji ani instalacji Steam/CS2 na Windowsie.

W Docker Desktop trzeba udostępniać WSLg przez usługę montowania konkretnej dystrybucji, np. `\\wsl.localhost\PNW-Render\mnt\wslg`, oraz `/dev/dxg` i biblioteki WSL. Sam bind `/mnt/wslg` z klienta Docker może wskazywać katalog w innej dystrybucji i nie działać. Własnego Xorg Selkies `:20` w tej próbie nie uruchamiano; użyto ekranu WSLg `:0`.

## Eksperymentalny sterownik Vulkan

`docker/headless/build-dzn-wsl.sh` instaluje narzędzia kompilacji we własnym Ubuntu i buduje wyłącznie Dozen ze źródeł Mesa 26.0.8 oraz DirectX-Headers v1.618.1. Nie instaluje natywnego sterownika Linux NVIDIA do WSL.

Dodano trzy nazwy rozszerzeń zapytań o możliwości zewnętrznej pamięci/semaforów/fence, promowanych do Vulkan 1.1. Odpowiednie funkcje są już implementowane przez Dozen/wspólny runtime Mesa. Dzięki temu Wine przeszedł tworzenie instancji Vulkan. Zmiana nie dodaje obsługi teselacji, viewportów ani innych brakujących funkcji sprzętowych API. To lokalna poprawka eksperymentalna, nie potwierdzenie zgodności ze specyfikacją: raport sterownika nadal ma `conformanceVersion=0.0.0.0` i ostrzeżenie o niekonformantnej implementacji.

Próby Wine/OpenGL obejmowały wymuszenie GLX (`UseEGL=N`) i wyłączenie CSMT we własnym prefixie. Poprawiło to przejście inicjalizacji, ale nie usunęło awarii tekstur. DXVK dodano tylko do linuksowej kopii gry, bez podmieniania bibliotek archiwalnego klienta Windows.

## Raporty i dalszy zakres

Pełny lokalny wynik: `C:/PNW/data/wslg-render/result.json`; logi `preflight*.json`, `dzn-vulkan-full.log`, `game-glx-debug.log`, `game-dxvk-aliases.log`, `game-native-vulkan.log`. Nie powstał nowy MP4 z kontenera i żaden podgląd pulpitu/okna nie został włączony do datasetu.

Na natywnym Linuksie z pełnym sterownikiem graficznym NVIDIA nie będzie warstwy WSL/Dozen. Trzeba tam osobno sprawdzić Vulkan, NVENC/NVDEC, historyczny CS2, Wine/Proton oraz HLAE i sterowanie kamerą. Nie mamy jeszcze wykonanego testu na docelowym serwerze.

Windows: w chwili rozpoczęcia próby było 60 ukończonych MP4: 40 próbek oraz 20 długich POV z dwóch meczów w 720p30 (około 3 h 55 min samych długich wyjść). Kolejka wcześniej przerwała się na drugim odczycie metadanych usuwanej klatki. Usunięto zbędny drugi `lstat` i dodano ograniczone ponowienie przejściowej odmowy dostępu. Trwałe błędy uprawnień nadal zatrzymują osłonę zamiast zaniżać rozmiar. Po testach wznowiono kolejkę około 15:10, zachowując wszystkie gotowe wyniki i checkpointy. Postęp: `Render-Demos.ps1 -Action GrantStatus` i `data/grant-comparison/REPORT.md`.

Źródła: [WSLg i kontenery](https://github.com/microsoft/wslg/blob/main/samples/container/Containers.md), [Mesa D3D12](https://docs.mesa3d.org/drivers/d3d12.html), [DXVK 1.10.3](https://github.com/doitsujin/dxvk/releases/tag/v1.10.3), [Wine](https://github.com/wine-mirror/wine/tree/wine-11.21), [HLAE i Linux](https://github.com/advancedfx/advancedfx/wiki/FAQ#does-hlae-work-on-linux).
