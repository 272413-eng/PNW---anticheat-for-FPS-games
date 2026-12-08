"""Build a grant-facing report and explicit extrapolations from saved measurements."""
import csv
import argparse
import json
from pathlib import Path
import statistics
from .acquire import atomic_json,sha256
from .core import read_jsonl


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--input',default='data/benchmarks/grant-pilot')
    args=parser.parse_args();root=Path(args.input)
    summary=json.loads((root/'summary.json').read_text())
    env=json.loads((root/'environment.json').read_text())
    records=read_jsonl(root/'measurements.jsonl')
    assert len(records)==27 and all(r['returncode']==0 for r in records)
    stages={}
    for row in summary:stages.setdefault(row['stage'],[]).append(row)
    demos=stages['demo_pipeline'];extract=stages['cached_extract'][0]
    encode=next(r for r in stages['transcode'] if r['case']=='hf_full_62s')
    qc=next(r for r in stages['video_qc'] if r['case']=='hf_full_62s')
    demo_hours=sum(r['media_seconds'] for r in demos)/3600
    parser_seconds_per_hour=sum(r['median_wall_seconds'] for r in demos)/demo_hours
    worker_seconds_per_video_hour=encode['wall_seconds_per_media_hour']+qc['wall_seconds_per_media_hour']
    storage_per_video_hour=encode['output_gb_per_media_hour']
    source=read_jsonl('data/full_demo_pilot/manifest.jsonl')
    raw_gb_per_hour=sum(r['demo_bytes'] for r in source)/1e9/demo_hours
    scenarios=[]
    for hours in [100,1000]:
        for pov in [1,10]:
            scenarios.append(dict(demo_hours=hours,full_length_povs=pov,video_hours=hours*pov,
                dem_parse_wall_hours=hours*parser_seconds_per_hour/3600,
                transcode_and_qc_wall_hours=hours*pov*worker_seconds_per_video_hour/3600,
                estimated_mp4_gb=hours*pov*storage_per_video_hour,
                estimated_demo_gb=hours*raw_gb_per_hour,
                render_wall_hours=None,render_peak_ram_gib=None,render_peak_vram_gib=None,
                basis='linear extrapolation from four DEMs and one 62-second video; not a measured full pipeline'))
    with Path('data/reports/resource-budget-scenarios.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(scenarios[0]));writer.writeheader();writer.writerows(scenarios)
    atomic_json('data/reports/resource-budget-scenarios.json',scenarios)
    lines=['# Pomiary zasobów do wniosku grantowego — pilotaż 2026-11-02','',
        '**Status: pomiary etapów pozyskiwania, parsowania i przekodowania istniejących filmów. Koszt renderowania czterech DEM w CS2 pozostaje niezmierzony.**',
        '', 'Próba rzeczywistego odtworzenia pierwszego DEM w uruchomionej grze zakończyła się komunikatem '
        '„Plik dema nie jest kompatybilny z tą wersją gry”. CS2 jest zainstalowany na D:\\Steam; '
        'zatwierdzona przez użytkownika mapa Dust2 (267 882 027 B) pobrała się poprawnie. '
        'Render nie wystartował. Wynik diagnostyki: data/reports/render-preflight.json. '
        'Wykonanie pomiarów pełnego DEM → MP4 wymaga najpierw zgodnego starszego builda gry i map.',
        '', '## Sprzęt i metoda','',
        'Intel Core i7-14700KF (20 rdzeni, 28 wątków logicznych), Windows 11 Education, '
        f'{env["ram_bytes"]/2**30:.2f} GiB pamięci dostępnej dla systemu. GPU obecny: RTX 5070 Ti; '
        'pomiar kodowania używał CPU/libx264, bez NVENC. Nie zmierzono RAM/VRAM renderera gry.',
        '', 'Trzy powtórzenia każdego przypadku, osobny proces Pythona i świeży katalog wyników. '
        'Łącznie 27 udanych operacji. Nie czyszczono cache systemu plików. '
        'Rozpakowanie korzystało z lokalnego cache 448 MiB prefiksu archiwum, z wymuszonym zerowym transferem sieciowym podczas pomiaru. '
        'Czas obejmuje uruchomienie procesu i importy; szczegółowe czasy wewnętrznych etapów są w surowych pomiarach.',
        '', 'Pamięć monitorowano dla procesu zadania i jego potomków, także FFmpeg. '
        'Próbkowanie żądane co 10 ms; rzeczywisty odstęp może być większy. RSS to suma stron rezydujących, '
        'która może podwójnie liczyć strony współdzielone. Private/commit to prywatne zobowiązanie pamięci, '
        'a nie ilość RAM całego komputera. CPU/IO są ostatnimi zaobserwowanymi licznikami; krótkie procesy potomne mogą być niedoszacowane. '
        'Liczniki IO nie stanowią pomiaru fizycznych odczytów z SSD.',
        '', '## Wyniki zmierzone','',
        '| Operacja | Długość materiału | Mediana czasu | Min–max | Szczyt RSS | Szczyt private/commit |',
        '|---|---:|---:|---:|---:|---:|']
    names={'cached_extract':'Rozpakowanie 4 całych DEM z cache','demo_pipeline':'DEM: checksumy + struktura + 5 typów eventów + Parquet',
        'transcode':'Pełne istniejące wideo → H.264','video_qc':'Pełne dekodowanie i walidacja MP4'}
    for r in summary:
        lines.append(f'| {names[r["stage"]]} ({r["case"]}) | {r["media_seconds"]:.2f} s | {r["median_wall_seconds"]:.3f} s | '
            f'{r["min_wall_seconds"]:.3f}–{r["max_wall_seconds"]:.3f} s | {r["max_peak_rss_mib"]:.1f} MiB | {r["max_peak_private_mib"]:.1f} MiB |')
    lines += ['',f'Cztery DEM obejmują {demo_hours:.4f} h nagrań. Suma median ich oddzielnych przebiegów wynosi '
        f'{sum(r["median_wall_seconds"] for r in demos):.3f} s. To odczyt pięciu typów eventów, '
        'bez ekstrakcji wszystkich cech każdego gracza co tick i bez generowania obrazu. '
        'Pierwszy przebieg największego DEM trwał 3,260 s — zachowano go w zakresie min–max; nie usuwano wolniejszego pomiaru.',
        '', '## Przekodowanie wideo i miejsce na dysku','',
        'Przetworzono całe dostępne źródłowe nagrania: 62,00 s H.265/720p/16 FPS oraz 9,7001 s H.264/720p/~30 FPS. '
        'Żadne z tych wejść nie powstało z czterech DEM XGuardian. Wynik: H.264, yuv420p, 1280×720, CFR 16 FPS, '
        'CRF 18, preset medium, bez audio. Enkoder miał ustawione 8 wątków, dekoder 4; pozostałe wątki bibliotek/filtrów '
        'nie są globalnie ograniczone do 8. Pełne polecenia FFmpeg są w measurement.json.',
        '', f'Dla próbki 62 s: kodowanie {encode["median_wall_seconds"]:.2f} s, osobna walidacja '
        f'{qc["median_wall_seconds"]:.2f} s, wynik {encode["median_output_bytes"]/1e6:.2f} MB. '
        f'Liniowy przelicznik: około {worker_seconds_per_video_hour/60:.2f} min kodowania i walidacji na godzinę GOTOWEGO wideo '
        f'oraz {storage_per_video_hour:.2f} GB MP4 na godzinę. Nie jest to czas DEM → MP4.',
        '', 'Cztery źródłowe DEM: 573,21 MB; oryginalne ZIP-y: 464,47 MB; cache prefiksu: 469,76 MB. '
        'Razem około 1,51 GB bez środowiska, benchmarków i renderu. Tabele pięciu typów eventów zajmują łącznie około 0,37 MB. '
        'Pełne tabele ticków nie są objęte tym wynikiem.',
        '', 'Jeżeli render zapisuje nieskompresowane klatki 1280×720/16 FPS, sama arytmetyka daje 159,25 GB/h '
        'dla RGB24 lub 212,34 GB/h dla RGBA32, bez narzutów. Dla całego pilota i 10 pełnych perspektyw byłoby to '
        'około 3,58–4,77 TB, gdyby zachować wszystkie klatki naraz. To obliczenie formatu, nie zmierzony rozmiar renderu. '
        'Strumieniowe kodowanie lub przetwarzanie rundami ogranicza miejsce tymczasowe; wymaga sprawdzenia implementacji.',
        '', '## Scenariusze planistyczne — ekstrapolacja, nie pomiar','',
        'Pełne pokrycie czasowe; video_hours = demo_hours × liczba perspektyw. Bez powielania zdarzeń parsera dla każdej perspektywy. '
        'Czasy dotyczą pojedynczego kolejnego zadania na badanym komputerze i nie zawierają renderu gry ani pobierania z sieci.',
        '', '| Godziny DEM | Pełne POV | Godziny wideo | Parsowanie DEM | Kodowanie + QC | MP4 |',
        '|---:|---:|---:|---:|---:|---:|']
    for r in scenarios:
        lines.append(f'| {r["demo_hours"]} | {r["full_length_povs"]} | {r["video_hours"]} | '
            f'{r["dem_parse_wall_hours"]:.2f} h | {r["transcode_and_qc_wall_hours"]:.1f} h | {r["estimated_mp4_gb"]:.0f} GB |')
    lines += ['', 'Do planu zasobów można przyjąć roboczo 4 GiB RAM na jeden proces parsowania/konwersji plus pamięć systemu '
        'i zapas operacyjny. Jest to założenie planistyczne powyżej zmierzonego commit około 1,14 GiB, '
        'nie przetestowane minimalne wymaganie i nie budżet CS2. Nie testowano równoległych zadań ani GPU-enkodowania. '
        'W kosztorysie nie wolno pomijać niezmierzonego renderu, konfiguracji zgodnych wersji gry/map, ręcznej kontroli '
        'etykiet, kopii zapasowych i przechowywania plików tymczasowych. Wyższy FPS/rozdzielczość wymaga osobnego benchmarku.',
        '', '## Fragment do wykorzystania we wniosku','',
        f'W pilotażu pozyskano cztery kompletne nagrania demonstracyjne CS2 o łącznej długości {demo_hours:.2f} godziny. '
        'Na stacji z procesorem Intel Core i7-14700KF i 32 GB RAM przeprowadzono trzy powtórzenia pomiarów. '
        'Kontrola integralności i ekstrakcja pięciu typów zdarzeń z pojedynczego pełnego nagrania trwały medianowo '
        '1,16–1,46 s. Osobny eksperyment na pełnym 62-sekundowym materiale wideo wykazał medianę 11,41 s '
        'przekodowania do H.264/720p/16 FPS i 7,71 s pełnej walidacji. Szczytowe prywatne zobowiązanie pamięci '
        'badanych etapów wyniosło około 1,14 GiB. Wyniki stanowią wstępne pomiary składowych procesu; '
        'nie obejmują generowania obrazu z plików DEM przez silnik gry, którego koszt wymaga osobnego eksperymentu.',
        '', '## Odtworzenie i materiał dowodowy','',
        '```powershell', '.venv\\Scripts\\python -m pnw.benchmark --output data/benchmarks/grant-pilot-next', '.venv\\Scripts\\python -m pnw.benchmark_report --input data/benchmarks/grant-pilot-next', '```',
        '', 'Każdy przebieg wymaga nowego pustego katalogu --output; istniejące wyniki nie są nadpisywane. '
        'Po pierwszym powtórzeniu użyj kolejnej nazwy katalogu, aby uniknąć cache-hit zamiast rzeczywistej ekstrakcji.',
        '', 'Benchmark tworzy osobne kopie wyników w data/benchmarks/grant-pilot i nie zastępuje manifestów pilota. '
        'Zachowane są pełne MP4 benchmarku, kopie rozpakowanych DEM, próbki pamięci, logi procesów, konfiguracje i hashe. '
        'Rozpakowanie w benchmarku wymaga uprzednio pobranego cache prefiksu XGuardian. Jednorazowe przygotowanie '
        '32-bajtowego zakresu nagłówka zapisano osobno jako setup, poza pomiarem zerowego transferu.',
        '', '- Dane surowe: data/benchmarks/grant-pilot/measurements.jsonl (27 rekordów).',
        '- Podsumowanie do arkusza: data/benchmarks/grant-pilot/summary.csv.',
        '- Sprzęt, wersje, metoda: data/benchmarks/grant-pilot/environment.json.',
        '- Scenariusze: data/reports/resource-budget-scenarios.csv oraz .json.',
        f'- SHA-256 pomiarów: `{sha256(root/"measurements.jsonl")}`.',
        '', 'Ograniczenia: tylko cztery DEM i dwa krótkie, ale pełne źródłowe wideo; jedna stacja, trzy powtórzenia; '
        'brak estymacji przedziałów ufności, zimnego cache dysku, czasu sieciowego, kosztów chmury i całego renderu. '
        'Wartości czasu i miejsca nie powinny być przedstawiane jako uniwersalne wymagania produkcyjne.']
    Path('docs/grant-resource-report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print('Generated docs/grant-resource-report.md and resource-budget-scenarios.csv')


if __name__=='__main__':main()
