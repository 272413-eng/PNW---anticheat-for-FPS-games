# Źródła danych do projektu wykrywania oszustw w CS2

| Źródło | Format danych | Etykiety oszustw | Zastosowanie / ograniczenia |
|---|---|---|---|
| [CS2CD](https://huggingface.co/datasets/CS2CD/CS2CD.Counter-Strike_2_Cheat_Detection) | Tabele tickowe CSV + eventy JSON; 795 meczów, ok. 53 GB | Tak; klasa „bez cheaterów” nie w pełni zweryfikowana | Analiza ruchu i celowania. Opublikowana wersja nie zawiera gotowych filmów ani surowych `.dem` |
| [CS2CD Context Windows](https://huggingface.co/datasets/CS2CD/Context_window_256) | Sekwencje tabelaryczne: 4 sekundy / 256 ticków wokół zabójstwa | Tak, odziedziczone z CS2CD | Najszybszy start dla LSTM/Transformera; uważać na augmentacje przy podziale danych |
| [CS2 Demo Archive](https://huggingface.co/datasets/Vasy7777/cs2-demo-archive) | Wideo MP4 + tabele Parquet + eventy; 19 meczów, 720p/16 FPS | Brak etykiet cheating/non-cheating | Prototyp Computer Vision i synchronizacja obrazu z eventami; 16 FPS ogranicza analizę szybkich ruchów |
| [XGuardian](https://zenodo.org/records/17845614) / [surowe dane](https://zenodo.org/records/17838584) | Dane przetworzone + surowe archiwum w 13 częściach; dokumentacja opisuje `.dem` | Projekt przewiduje etykiety cheaterów; powiązanie z demami do sprawdzenia | Obiecujące źródło dem do renderowania wideo; zawartość archiwum jeszcze niezweryfikowana lokalnie |
| [BotScreen](https://github.com/softsec-kaist/botscreen) | Przetworzone sekwencje zachowań CS:GO; bez surowych nagrań/dem | Tak | Porównanie metod wykrywania aimbota; starsza gra |
| [FACEIT](https://docs.faceit.com/api/data/) | API: mecze, statystyki, bany; osobno pliki `.dem` dostępne zwykle do 30 dni | Ban nie jest etykietą konkretnego klipu | Rozbudowa własnego datasetu; dostęp do automatycznego pobierania dem wymaga sprawdzenia |

## Rekomendacja

- **Model na tabelach:** CS2CD Context Windows.
- **Prototyp analizy obrazu:** MP4 z CS2 Demo Archive.
- **Docelowe wideo z etykietami:** zweryfikować dema i etykiety XGuardian, następnie renderować widoki graczy.
- **Narzędzie do konwersji:** [CS2 Demo to Dataset](https://github.com/vast7777/cs2-demo-to-dataset) — `.dem` → MP4 + tabele + eventy.
