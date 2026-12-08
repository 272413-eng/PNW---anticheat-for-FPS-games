# Wersje CS2 dla czterech dem XGuardian — 2026-11-02

Nagłówek każdego DEM zawiera `patch_version`. To potwierdzona informacja o wersji nagrania, nie numer manifestu Steam. Przejrzane README XGuardian i dodatek artykułu opisują parsery oraz środowisko obliczeniowe; nie znaleziono w nich kompletnej instrukcji instalacji historycznego klienta CS2 do renderowania tych czterech dem. Dane z nagłówków zestawiono z archiwalnymi plikami gry `steam.inf` w GameTracking-CS2.

| Patch w DEM | Patch gry | ClientVersion | Steam Build ID | Wersja datowana w steam.inf | Liczba dem |
|---|---|---|---|---|---|
| 13976 | 1.39.7.6 | 2000206 | 12873276 | 4 grudnia 2023 | 1 |
| 13978 | 1.39.7.8 | 2000209 | 12895370 | 6 grudnia 2023 | 1 |
| 13983 | 1.39.8.3 | 2000227 | 13024819 | 21 grudnia 2023 | 2 |

Źródła pierwszej ręki: archiwalne pliki gry:

- https://github.com/SteamTracking/GameTracking-CS2/blob/affac44f1f3afb4d80564e8247d94f57e2f47f31/game/csgo/steam.inf
- https://github.com/SteamTracking/GameTracking-CS2/blob/91f468eb0a32fafd2ab85e25aa0bbdc9321a39b7/game/csgo/steam.inf
- https://github.com/SteamTracking/GameTracking-CS2/blob/2f4c78437c970425f27a9c20704c5c9313be5770/game/csgo/steam.inf

Pełne mapowanie plików i odnośników: `configs/cs2-historical-versions.json`. Zrzuty steam.inf: `data/discovery/cs2-history/`. Steam Build ID odczytano z linków do patchnotes w komunikatach odpowiadających commitów GameTracking. Nie należy używać tego numeru jako Manifest ID.

## Pobranie przez Steam

[Dokumentacja CS Demo Manager](https://cs-demo-manager.com/docs/guides/playback#downloading-old-cs2-versions) opisuje oficjalny mechanizm Steam `download_depot`. Dla klienta Windows potrzeba zgodnej pary paczek (depotów):

- App ID: 730.
- Dane wspólne: depot 2347770.
- Pliki Windows: depot 2347771.

Do każdego z dwóch depotów trzeba znaleźć oddzielny historyczny Manifest ID dla danego wydania. Pobranie odbywa się przez zalogowanego klienta Steam i podlega jego normalnym uprawnieniom. Pliki trafiają do `steamapps/content/app_730/`; po połączeniu danych wspólnych i Windows można wskazać rendererowi osobne `cs2.exe`, obok aktualnej instalacji.

Dla 1.39.8.3 potwierdzono i pobrano manifest 5428448140601367231 (depot 2347770) oraz 7753965633440568911 (depot 2347771). Pozostałe dwie wersje nadal mają wartości null. Nie potwierdzono jeszcze, że Steam nadal udostępnia konkretne historyczne manifesty z grudnia 2023. Zgodność odtwarzania będzie sprawdzona dopiero po pobraniu i uruchomieniu klienta. Dopasowanie numeru patcha jest dobrym pierwszym kryterium, ale nie zastępuje testu z mapą i danym plikiem.

Sprawdzona lista publicznych gałęzi zawiera starsze wydania od 1.40.8.8 (2025) oraz CS:GO legacy; nie zawiera tych trzech wydań 1.39.x z 2023. Snapshot: `data/discovery/steam-app730.json`. `csgo_legacy` i `demo_viewer` CS:GO nie są klientami CS2 1.39.x.

Najpierw warto sprawdzić 1.39.8.3: odpowiada dwóm demom pilota. Pozostałe dwa można również przetestować na tej wersji, ale zgodności nie zakładamy. Jeśli nie zadziałają, potrzebne będą właściwe wydania 1.39.7.6 i 1.39.7.8. Przed pobraniem należy odczytać rozmiary manifestów i oszacować miejsce dla osobnej instalacji gry, map oraz renderu.

Stan faktyczny: aktualny CS2 odrzucił pierwsze demo po poprawnym pobraniu mapy Dust2; archiwalna gra nie została jeszcze pobrana ani sprawdzona. `data/reports/render-preflight.json` zachowuje wynik próby.

## Udana próba 3 listopada 2026

Jedno demo Dust2 1.39.8.3 wyrenderowano natywnie do 10-sekundowego MP4 (1280×720, 16 FPS). Sprawdzony zestaw: archiwalny klient, HLAE 2.153.1 i wtyczka CS Demo Manager 3.1.0. [Pełny wynik i skrypt powtórzenia](single-demo-feasibility.md). Powyższy opis wcześniejszej próby niezgodnego klienta zachowano jako historię.
