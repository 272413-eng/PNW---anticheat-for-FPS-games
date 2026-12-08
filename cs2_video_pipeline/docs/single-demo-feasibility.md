# Próba DEM → MP4: CS2 1.39.8.3

> Zapis pilotażu laboratoryjnego. Ścieżki i stany z datowanych pomiarów odnoszą się do ówczesnego stanowiska. Instalację po sklonowaniu, publiczny eksport CS:DM i wymagania historycznego adaptera opisuje [instrukcja modułu](../README.md).

Wynik na 3 listopada 2026: próba zakończona powodzeniem. Oba historyczne depoty pobrano i zweryfikowano, a jedno demo odtworzono i wyrenderowano przez silnik do MP4. Nagrywanie ekranu nie jest częścią działającego rozwiązania.

Film: `C:/PNW/data/render-pilot/xguardian-13983-dust2-native.mp4` — 10 sekund, 1280×720, 16 FPS, 160 klatek, H.264 i AAC, 12 292 764 B. Pełne dekodowanie i inspekcja klatek z początku, środka i końca zakończyły się powodzeniem. Raport: `data/render-pilot/native-video-validation.json`.

### Sprawdzony wariant 60 FPS

`data/render-pilot/xguardian-13983-dust2-native-60fps-fast.mp4`: 10 sekund, 1280×720, 60 FPS, 600 natywnie wyrenderowanych klatek, 15 510 515 B. Pełne dekodowanie potwierdziło 600 klatek; wszystkie 600 zmniejszonych obrazów różni się od siebie. Sprawdzono obraz w środku klipu. Nie zwiększano FPS przez powielanie lub interpolowanie 16-klatkowego filmu.

Pierwsza próba 60 FPS trwała około 21 s samego renderowania. Ustawienie `engine_no_focus_sleep 0` oraz `snd_mute_losefocus 0` w akcjach dema usunęło ograniczenie przy pracy w tle: kolejna próba trwała około 5 s renderu i 2,406 s kodowania. Pełny przebieg od startu HLAE do końca kodowania trwał 25,781 s; rozruch i wczytanie stanowią istotną część krótkiego pilota. Wyniki są pomiarami tego fragmentu, nie całego zbioru.

Powtórzenie 60 FPS: `.venv/Scripts/python.exe scripts/render_xguardian_native.py --fps 60 --output data/render-pilot/nowa-proba-60fps.mp4`. Skrypt odmawia nadpisania istniejącego wyniku. Parametr `--fps` pozwala dobrać liczbę klatek; empirycznie sprawdzono 16 i 60 FPS. Raport wariantu 60 FPS ma rozszerzenie `.validation.json` obok filmu, a `.engine.log` zachowuje dowód natywnego startmovie.

Sprawdzony zestaw: CS2 1.39.8.3 + HLAE 2.153.1 (AfxHookSource2 0.8.0) + wtyczka CS Demo Manager 3.1.0 z 31 grudnia 2023. Wtyczka z obecnej paczki oznaczona 14030 zamykała ten klient przy starcie; użyto faktycznego wydania historycznego.

Zapis 160 klatek TGA z ticków 17064–17704 rozpoczął się o 02:36:33, a zakończył o 02:36:35 według logu silnika. To około 2 sekund samego renderowania 10 sekund materiału (około 5× czasu rzeczywistego; dokładność logu 1 s). Kodowanie MP4 trwało 1,031 s. Rozruch gry, wczytanie i przeskok dema nie są zawarte w tym czasie; nie jest to benchmark całego zbioru.

Powtórzenie przy działającym Steam: `.venv/Scripts/python.exe scripts/render_xguardian_native.py`. Skrypt wykorzystuje pobrane narzędzia, ustawia akcje według ticków, uruchamia silnik, eksportuje TGA i koduje MP4. Nie nagrywa pulpitu ani okna. Wydanie wtyczki 3.1.0 oczekuje płaskiej tablicy JSON obok DEM, inaczej niż obecna wersja CS Demo Managera.

| Pakiet | Depot | Manifest | Transfer | Dane na dysku |
|---|---|---|---:|---:|
| Wspólne zasoby | 2347770 | 5428448140601367231 | 28 389 770 304 B | 34 210 791 697 B |
| Windows | 2347771 | 7753965633440568911 | 348 445 552 B | 646 515 088 B |

Manifesty odczytano z zalogowanej strony SteamDB dla 21 grudnia 2023, 23:25:24 UTC. Log Steam potwierdził odpowiedzi HTTP 200 dla obu manifestów. Próba anonimowa przez DepotDownloader 3.4.0 zwróciła 401; nie oznaczała blokady dostępu na koncie.

Steam Build ID: 13024819. Patch gry: 1.39.8.3. ClientVersion: 2000227. Pole build_num silnika w DEM: 9842. Numery te mają różne znaczenia i nie są zamienne.

Próbka: `C:/PNW/data/full_demo_pilot/demos/g161-n-20240103233204733122351_de_dust2/g161-n-20240103233204733122351_de_dust2.dem` (172 915 264 B; 39:38,20). SHA-256: `13d185da420ae1f1eaa17f8247a2e926da39c98675c43f11863f43a12f57eebc`.

Pobieranie rozpoczęto w osobnych folderach `D:/Steam/steamapps/content/app_730/depot_2347770` i `depot_2347771`. Fragmenty skopiowano do `C:/PNW/data/cs2-archive/1.39.8.3`, gdzie oficjalny DepotDownloader zweryfikował je i uzupełnił pliki. Zalogowany Steam był potrzebny do uzyskania historycznych manifestów; narzędzie wykorzystało ich lokalne kopie. Aktualna instalacja w `steamapps/common` nie została nadpisana.

## Warunki zaliczenia

1. Steam zgłasza ukończenie obu depotów. Utworzenie plików lub przyjęcie manifestu nie oznacza zakończenia pobierania.
2. Połączenie pakietów w osobnej kopii klienta i sprawdzenie steam.inf.
3. Start archiwalnego klienta do odtwarzania dema; log i kontrola obrazu potwierdzają rozgrywkę na Dust2.
4. Krótki eksport MP4 oraz sprawdzenie dekodowania, ruchu i zgodności obrazu z demem.

Do próby obrazu wybrano okolice ticka 17000. Pierwszy właściwy start rundy zapisano na ticku 15437; wcześniejszy okres zawiera rozgrzewkę. Plan eksportu: krótki film 1280×720 przy 30 klatkach/s, bez X-ray. Silnik archiwalnego klienta zawiera polecenia startmovie i endmovie; obecność poleceń nie jest jeszcze udanym testem eksportu.

Próba dotyczy jednej wersji i jednego dema. Nie ustala liczby wymaganych wersji dla całego XGuardian. Cztery lokalne dema pilota mają trzy wartości patch_version; zgodność starszych dem na nowszej wersji wymaga oddzielnych prób. Film techniczny nie otrzymuje etykiety oszustwa na podstawie nazwy katalogu źródłowego.

Źródła: [SteamDB Windows](https://steamdb.info/depot/2347771/manifests/), [SteamDB zasoby wspólne](https://steamdb.info/depot/2347770/manifests/), [wydanie](https://steamdb.info/patchnotes/13024819/), [archiwalny steam.inf](https://raw.githubusercontent.com/SteamTracking/GameTracking-CS2/2f4c78437c970425f27a9c20704c5c9313be5770/game/csgo/steam.inf), [CS Demo Manager](https://cs-demo-manager.com/docs/guides/playback).
