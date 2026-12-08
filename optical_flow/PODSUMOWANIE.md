# Optical flow a ruch kamery w CS2

Badanie Szymona Woźniaka. Wartości referencyjne yaw i pitch pochodzą z DEM tych samych meczów. Ekstraktor estymuje ruch z kolejnych klatek wideo. [Kod i instrukcja uruchomienia](README.md)

W pierwszej próbie porównano pięć klipów z pięciu różnych DEM z odpowiadającymi im yaw i pitch. Średni błąd zmiany między sąsiednimi klatkami wyniósł około **0,43° yaw i 0,23° pitch**. Po sumowaniu małych błędów rozbieżność kąta rosła. W poszczególnych filmach średni błąd odtworzonego yaw wynosił od 0,86° do 113,66°. To skłoniło nas do osobnego sprawdzenia lokalnych cech ruchu. [Kod pierwszego porównania](scripts/benchmark_optical_flow.py)

W drugim badaniu około 178,5 s materiału z pięciu meczów posłużyło do **80 porównań**. Każdy klip oceniono przy dwóch rozdzielczościach analizy (640×360 i 1280×720), dwóch częstotliwościach (30 i 60 FPS), dwóch estymatorach przepływu (Lucas–Kanade i RAFT) i dwóch modelach geometrii (obrót oraz model hybrydowy). Wariant 30 FPS wykorzystał co drugą klatkę tego samego materiału 60 FPS.

| Cecha, Lucas–Kanade, model obrotu, 640×360 i 60 FPS | Okna oceny | Korelacja Pearsona z DEM |
|---|---:|---:|
| Droga obrotu kamery | 120 | 0,894 |
| Szczyt prędkości w skali 100 ms | 120 | 0,938 |
| Szczyt przyspieszenia w skali 100 ms | 120 | 0,930 |
| Jerk RMS w skali 100 ms | 120 | 0,930 |
| Zmiana kierunku w skali 100 ms | 64 | 0,510 |

Okna oceny mają po jednej sekundzie. Kolumna liczebności wskazuje, dla ilu okien obie strony porównania miały zdefiniowaną cechę. Zmiana kierunku miała słabszą zgodność i mniej użytecznych obserwacji. Pięć niezależnych meczów ogranicza możliwość uogólnienia wyniku. [Tabela wszystkich wariantów z MAE i RMSE](results/optical-flow-summary.csv)

![Porównanie zgodności wybranych cech w badanych wariantach optical flow](results/feature-reliability.png)

Rozsądnym ustawieniem wyjściowym do następnego eksperymentu jest zapis **60 FPS** i analiza w **640×360**. W tej próbce większa rozdzielczość analizy nie dała wyraźnej przewagi w cechach liczonych w skali 100 ms. RAFT lepiej zachowywał część szybkich ruchów przy 30 FPS. Przy porównywaniu metod istotne pozostają model kamery, cięcia sceny, ruch postaci i dopasowanie czasu. Synchronizację kalibrowano na danych DEM, bez niezależnej telemetrii ticka dla każdej wyrenderowanej klatki.
