"""Build named, self-contained input packages without bundling Steam or game files."""
import argparse
import copy
import io
import json
from pathlib import Path
import zipfile

from .acquire import atomic_json,sha256
from .render_jobs import ROOT,now
from .render_team import TEAM_NAMES,create_plan,distribute


def prepare_plan(plan):
    from demoparser2 import DemoParser
    plan=copy.deepcopy(plan);checked={};deferred=list(plan.get('deferred',[]));eligible=[]
    for worker in plan['workers']:
        worker['name']=TEAM_NAMES[worker['worker_id']]
        for job in worker['jobs']:
            digest=job['sha256']
            if digest not in checked:
                path=Path(job['source_path'])
                if path.stat().st_size!=job['bytes'] or sha256(path)!=digest:raise ValueError('Source DEM checksum mismatch')
                parser=DemoParser(str(path))
                starts=parser.parse_event('round_announce_match_start')
                if starts.empty:raise ValueError(f'No match start: {path.name}')
                players=parser.parse_player_info()
                humans=players[players.steamid.notna() & players.steamid.ne(0) & players.team_number.isin([2,3])]
                count=int(humans.steamid.nunique())
                if count!=10:
                    checked[digest]=None
                    deferred.append(dict(sha256=digest,filename=path.name,status='needs_players',metadata_roster_unique=count))
                    print('Deferred roster',digest[:12],count,flush=True)
                    continue
                checked[digest]=dict(match_start_tick=int(starts['tick'].min()),metadata_roster_unique=count)
                print('Checked DEM',digest[:12],flush=True)
                job.update(checked[digest]);job['full_capture_minimum_tick']=job['match_start_tick']+64
                eligible.append(job)
    plan=distribute(eligible,len(plan['benchmark_sha256']))
    plan['deferred']=deferred
    for worker in plan['workers']:
        worker['name']=TEAM_NAMES[worker['worker_id']]
        worker['expected_full_mp4_files']=10*len(worker['jobs'])
    plan.update(release_kind='named-workers-v1',prepared_at=now(),
        source_note='Existing bounded XGuardian pilot; no new source download. Per-POV cheating labels remain unverified.')
    return plan


def package_sources(root=ROOT):
    root=Path(root)
    for folder in ('pnw','scripts'):
        for path in sorted((root/folder).rglob('*')):
            if path.is_file() and '__pycache__' not in path.parts and path.suffix in ('.py','.ps1'):
                yield path.relative_to(root).as_posix(),path
    for name in ('render-pipeline.json','cs2-historical-versions.json','render-profiles.json','manifest.schema.json'):
        yield 'configs/'+name,root/'configs'/name
    for path in sorted((root/'configs/render-assets').glob('*.png')):
        yield path.relative_to(root).as_posix(),path
    yield 'requirements.lock.txt',root/'requirements.lock.txt'
    yield 'Start-Worker.ps1',root/'scripts/Start-Worker.ps1'
    yield 'README.md',root/'docs/render-team.md'
    yield 'docs/render-pipeline.md',root/'docs/render-pipeline.md'
    yield 'docs/render-cleanup.md',root/'docs/render-cleanup.md'
    for path in sorted((root/'vendor/hlae-2.153.1').rglob('*')):
        if path.is_file() and path.suffix.lower() not in ('.zip','.log','.tmp') and path.name!='download-receipt.json':
            yield path.relative_to(root).as_posix(),path
    for name in ('DepotDownloader.exe','LICENSE'):
        path=root/'vendor/DepotDownloader'/name
        yield path.relative_to(root).as_posix(),path


def build_release(plan,out,root=ROOT):
    out=Path(out).resolve();out.mkdir(parents=True,exist_ok=True)
    common=list(package_sources(root));metadata={};packages=[]
    for rel,path in common:
        metadata[rel]=dict(path=rel,bytes=path.stat().st_size,sha256=sha256(path))
    for assignment in plan['workers']:
        worker=copy.deepcopy(assignment);name=worker['name'];inputs={}
        for job in worker['jobs']:
            source=Path(job.pop('source_path'))
            rel='inputs/'+job['sha256']+'/'+job['original_filename']
            job['input_rel']=rel;inputs[rel]=source
        payloads={
            'worker.json':(json.dumps(worker,ensure_ascii=False,indent=2)+'\n').encode('utf-8'),
            'ASSIGNMENT.md':(f"# Przydział: {name}\n\n"
                f"Id: {worker['worker_id']}. Pełne DEM: {worker['unique_demos']}. Zadania mecz/profil: {len(worker['jobs'])}. "
                f"Oczekiwane końcowe MP4: {worker['expected_full_mp4_files']} (po pomyślnym ukończeniu).\n\n"
                f"Profile: {', '.join(sorted({j['variant'] for j in worker['jobs']}))}. "
                f"Konserwatywna prognoza MP4: {worker['estimated_output_bytes']/1e9:.2f} GB. "
                f"Prognoza z rezerwą klienta i pracy: {worker['estimated_required_bytes']/1e9:.2f} GB; limit katalogu 400 GB.\n\n"
                f"Start: `.\\Start-Worker.ps1 -Name {name} -SteamUser TWOJ_LOGIN`\n\n"
                "Gra i logowanie Steam nie są częścią ZIP. DEM są już w inputs/. Szczegóły w README.md.\n").encode('utf-8'),
        }
        import hashlib
        inventory=[metadata[rel] for rel,_ in common]
        for rel,source in inputs.items():
            digest=sha256(source)
            if digest!=rel.split('/')[1]:raise ValueError('Input changed while packaging')
            inventory.append(dict(path=rel,bytes=source.stat().st_size,sha256=digest))
        inventory.extend(dict(path=rel,bytes=len(data),sha256=hashlib.sha256(data).hexdigest()) for rel,data in payloads.items())
        payloads['PACKAGE-CONTENTS.json']=(json.dumps(dict(schema_version=1,name=name,files=inventory),ensure_ascii=False,indent=2)+'\n').encode('utf-8')
        dest=out/f'PNW-{name}.zip';temporary=dest.with_suffix('.zip.partial')
        print('Packaging',name,flush=True)
        with zipfile.ZipFile(temporary,'w',zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as archive:
            for rel,path in common:archive.write(path,rel)
            for rel,path in inputs.items():archive.write(path,rel)
            for rel,data in payloads.items():archive.writestr(rel,data)
        temporary.replace(dest)
        packages.append(dict(name=name,worker_id=worker['worker_id'],file=dest.name,bytes=dest.stat().st_size,
            sha256=sha256(dest),demos=worker['unique_demos'],jobs=len(worker['jobs']),
            expected_full_mp4=worker['expected_full_mp4_files'],estimated_output_bytes=worker['estimated_output_bytes']))
        print('Packaged',name,dest.stat().st_size,flush=True)
    public_plan=copy.deepcopy(plan)
    for worker in public_plan['workers']:
        for job in worker['jobs']:job.pop('source_path',None)
    atomic_json(out/'team-plan.json',public_plan)
    atomic_json(out/'release.json',dict(schema_version=1,created_at=now(),packages=packages))
    instructions=["# Co wysłać zespołowi\n", "Wyślij każdej osobie wyłącznie jej ZIP. Nie musi otrzymywać pozostałych paczek ani całego C:/PNW. README.md i ASSIGNMENT.md są w środku.\n",
        "| Osoba | ZIP | Rozmiar GB | DEM | Zadania | Oczekiwane pełne MP4 |\n|---|---|---:|---:|---:|---:|"]
    for item in packages:
        instructions.append(f"| {item['name']} | {item['file']} | {item['bytes']/1e9:.3f} | {item['demos']} | {item['jobs']} | {item['expected_full_mp4']} |")
    instructions.extend(["\nSzymon zachowuje swój ZIP; Kacper, Julia i Mateusz dostają odpowiednio nazwane ZIP-y. Dema bazowe nie powtarzają się między osobami. Porównanie czterech profili pięciu meczów jest u Szymona. Liczby MP4 są celem, nie stanem gotowych filmów.\n",
        "Po rozpakowaniu na C (np. C:/PNW-Worker) dana osoba uruchamia w PowerShell ` .\\Start-Worker.ps1 -Name kacper -SteamUser TWOJ_LOGIN `, odpowiednio zmieniając imię. Zobacz README w paczce: wymagania Windows/NVIDIA/Steam, autoryzacja Steam Guard, status, wynik i wznowienie.\n",
        "ZIP-y zawierają źródłowe DEM i narzędzia, ale nie grę, sesje Steam, hasła ani gotowe nagrania. Nie wysyłaj folderów data/private, prefixu WSL, clients, runtime ani .venv.\n",
        "SHA256 w release.json i SHA256SUMS.txt pozwalają sprawdzić transfer. Wyniki walidacji archiwów są w validation.json, po wykonaniu walidatora."
    ])
    (out/'README-WYSYLKA.md').write_text('\n'.join(instructions)+'\n',encoding='utf-8')
    (out/'SHA256SUMS.txt').write_text(''.join(f"{p['sha256']}  {p['file']}\n" for p in packages),encoding='utf-8')
    return packages


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output',required=True);ap.add_argument('--benchmark-count',type=int,default=5)
    ap.add_argument('--prepare-only',action='store_true');ap.add_argument('--prepared-plan')
    args=ap.parse_args();out=Path(args.output);out.mkdir(parents=True,exist_ok=True)
    plan=json.loads(Path(args.prepared_plan).read_text(encoding='utf-8')) if args.prepared_plan else prepare_plan(create_plan(args.benchmark_count))
    # Private staging plan includes local source paths; do not distribute it.
    atomic_json(ROOT/'data/reports/named-team-prepared-plan.json',plan)
    if not args.prepare_only:build_release(plan,out)


if __name__=='__main__':main()
