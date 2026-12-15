# Prace o wykrywaniu cheatów innych niż aimbot: AI, potwierdzone wyniki, dostępne dane

Przejrzeliśmy kilkadziesiąt prac i projektów. Warunki są trzy: praca dotyczy cheatów innych niż sam aimbot, metoda oparta na AI lub CV ma opublikowane wyniki, a dane da się dziś pobrać. Spełniają je tylko trzy pozycje. Dostępność danych sprawdziliśmy bezpośrednio w repozytoriach 11–12 grudnia 2026.

Dla radar hacka, spinbota, anti-flash i anti-smoke nie ma żadnej pracy, która spełnia te warunki. Nikt nie opublikował danych z takimi etykietami. Najbliżej są dwie pierwsze prace poniżej: HAWK ma gotowe cechy związane z oślepieniem i zabijaniem przez przeszkody, a CS2CD zawiera wszystkie sygnały potrzebne do zbudowania takich detektorów.

---

## 1. HAWK: wykrywanie wallhacka i aimbota tak, jak robi to człowiek

**Praca:** [Identify As A Human Does: A Pathfinder of Next-Generation Anti-Cheat Framework for FPS Games](https://arxiv.org/abs/2409.14830) (IEEE TIFS) · **Dane i kod:** [figshare](https://doi.org/10.6084/m9.figshare.25940818) · **Przykłady wideo:** [strona projektu](https://hawk-anticheat.github.io/)

Autorzy wyszli od tego, jak cheatera rozpoznaje doświadczony recenzent w systemie Overwatch. Taki ekspert nie patrzy na jedną liczbę. Ogląda, jak gracz się porusza, jak używa granatów, jak reaguje na flashe, ile zadaje obrażeń i jak zabija. HAWK odtwarza ten sposób patrzenia: dzieli mecz na kilka „widoków” i dla każdego trenuje osobną sieć LSTM na sekwencjach zdarzeń z dema. Obok działa klasyczny model na statystykach meczu. Na końcu warstwa fuzji łączy wszystkie oceny w jeden werdykt dla gracza.

Dla nas najważniejsze jest to, że HAWK trenuje **osobne modele dla wallhacka i dla aimbota**. Część jego cech wprost dotyczy cheatów „informacyjnych”. Jedna liczy zabójstwa przez ściany i dym, inna odsetek zabójstw zadanych w czasie oślepienia, a jeszcze inna skuteczność rzucanych flashy. To pierwszy krok w stronę wykrywania anti-flash i anti-smoke, choć autorzy oznaczali tylko wallhacka i aimbota. Testy przeprowadzono na prawdziwych meczach CS:GO z chińskiej platformy 5EPlay, z kilkoma tysiącami cheaterów każdego typu. System osiągał do 84% wykrywalności i 80% trafności. Złapał też graczy, którzy wcześniej uniknęli oficjalnej kontroli.

Paczka na figshare (około 200 MB, licencja GPL-3.0) zawiera kod, gotowe cechy dla każdego gracza i wytrenowane modele osobno dla wallhacka i aimbota. Surowych dem w niej nie ma, więc nie da się policzyć nowych cech od zera ani wyrenderować wideo. To jedyny publiczny zbiór, w którym wallhack jest oznaczony osobno.

---

## 2. AntiCheatPT i zbiór CS2CD: transformer na danych z CS2

**Praca:** [AntiCheatPT: A Transformer-Based Approach to Cheat Detection in Competitive Computer Games](https://arxiv.org/abs/2508.06348) (IEEE CoG 2025) · **Dane:** [CS2CD na Hugging Face](https://huggingface.co/datasets/CS2CD/CS2CD.Counter-Strike_2_Cheat_Detection) · **Kod:** [GitHub](https://github.com/Pinkvinus/CS2_cheat_detection) · **Wytrenowany model:** [Hugging Face](https://huggingface.co/CS2CD/AntiCheatPT_256)

Autorzy z ITU w Kopenhadze zebrali dema CS2 z publicznych meczów i sprawdzili, którzy gracze dostali później bana VAC. Mecze z takimi graczami przejrzeli ręcznie i oznaczyli cheaterów. Tak powstał CS2CD: kilkaset meczów, każdy rozpisany tick po ticku, z listą cheaterów. Na tych danych wytrenowali mały transformer. Model dostaje cztery sekundy gry wokół każdego zabójstwa i ocenia, czy zabójca oszukiwał. Na zbiorze testowym osiągnął AUC 0,93. Przy rzadkich fałszywych alarmach wyłapuje mniej więcej dwóch na trzech cheaterów.

Sam model nie rozróżnia typów cheatów, bo etykieta mówi tylko „cheater”. Wartość tej pracy leży jednak w danych. Sprawdziliśmy, co faktycznie jest w plikach. Dla każdego gracza w każdym ticku zapisane są:
- informacja, czy przeciwnicy go widzą i przez kogo jest zauważony;
- jak bardzo jest oślepiony flashem;
- surowe ruchy myszy;
- kąty patrzenia;
- pozycja na mapie.

Osobno są zapisane wybuchy smoke'ów i flashy z pozycją, kroki i strzały innych graczy (czyli to, co gracz mógł usłyszeć). Każde zabójstwo ma flagi „przez dym”, „zabójca był oślepiony” i „przez ścianę”.

To czyni CS2CD najlepszym miejscem do zbudowania detektorów radaru, wallhacka, anti-flash, anti-smoke i spinbota na prawdziwych cheaterach CS2. Typu cheatu trzeba się jednak domyślać z zachowania. Wystarczy policzyć, jak często gracz celuje we wrogów, o których nie mógł wiedzieć, i jak dobrze strzela, kiedy powinien być oślepiony. Zbiór jest na licencji CC BY 4.0. Waży około 50 GB, ale pliki Parquet pozwalają pobierać tylko potrzebne kolumny.

---

## 3. ESP-Simulator: jak uczyć detektor ESP, kiedy nikt nie ma etykiet

**Praca:** [Adversarial Reinforcement Learning Framework for ESP Cheater Simulation](https://arxiv.org/abs/2509.24274) (KRAFTON i KAIST, 2025) · **Kod:** [GitHub](https://github.com/yunik1004/esp-simulator)

Autorzy z KRAFTON (twórcy PUBG) wyszli od problemu, który dotyczy też nas. Cheatów typu ESP, czyli wallhacka i radaru, prawie nie widać bezpośrednio w zachowaniu, więc nikt nie ma dobrze oznaczonych danych. Do tego cheaterzy używają ich ostrożnie, żeby nie dać się złapać. Zamiast czekać na dane, autorzy je symulują. Uczciwy gracz i cheater to dwa agenty uczone metodą reinforcement learning. Różnią się tylko tym, ile widzą: cheater zna pozycje przeciwników, uczciwy gracz nie. Detektor dostaje ich trajektorie i uczy się je rozróżniać.

Najciekawsza część to gra między cheaterem a detektorem. Cheater dostaje karę za wykrycie, więc uczy się włączać cheat tylko wtedy, gdy ryzyko jest małe. Detektor uczy się na tych coraz sprytniejszych zachowaniach. Autorzy pokazują, że taki agent naprawdę wypracowuje realistyczną, „ostrożną” strategię oszukiwania. Detektor trenowany przeciw niemu jest bardziej odporny niż trenowany tylko na prostym cheaterze.

Ograniczenie jest wyraźne: eksperymenty prowadzono w prostych środowiskach (siatka i blackjack), nie w grze FPS. Danych nie trzeba pobierać, bo kod je generuje, ale wyniki dotyczą symulacji. Ta praca przyda się jako metoda: pokazuje, jak testować detektor wallhacka czy radaru na cheaterze, który się ukrywa. Gotowym detektorem dla CS2 nie jest.
