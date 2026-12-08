"""Profile small XGuardian result tables without downloading the raw collection.

Uses the already cached ZIP index. Hard cap: 1 MB of new compressed transfer;
the raw collection STOP.request is neither removed nor read by this command.
"""
import collections
import csv
from datetime import datetime,timezone
import json
from pathlib import Path
import re
import sqlite3
import zipfile
from pnw.acquire import atomic_json
from pnw.remotezip import RangeReader,selected_extract


def main():
    record=json.loads(Path('data/discovery/xguardian_artifacts.json').read_text(encoding='utf-8'))
    asset=next(x for x in record['files'] if x['key'].endswith('.zip'))
    reader=RangeReader(asset['links']['self'],asset['size'],budget=1_000_000)
    prefix='home2/data1/J.Zhang/XGuardian/XGuardian/'
    results=prefix+'Experiments/5.4.1_Different_Elimination_Window_Sizes/diff_window_comp/results/128_64/'
    members=[results+x+'.csv' for x in ['train','val','test']]
    out=Path('data/raw/xguardian-profile')
    receipts=selected_extract(reader,members,out,max_bytes=1_000_000,max_files=3)
    by_match=collections.defaultdict(lambda:dict(rows=0,positive=0,negative=0,splits=set(),dates=set()))
    splits=[];all_rows=0;lossy=0;labels=collections.Counter()
    for receipt in receipts:
        split=Path(receipt['member']).stem;counts=collections.Counter();matches=set();dates=[]
        with Path(receipt['path']).open(encoding='utf-8-sig',newline='') as f:
            for row in csv.DictReader(f):
                label=row['isCheater'];match=row['match_id'];counts[label]+=1;matches.add(match)
                if label not in ('True','False','1','0','1.0','0.0'):raise ValueError('Unexpected source label')
                positive=label in ('True','1','1.0')
                entry=by_match[match];entry['rows']+=1;entry['positive']+=int(positive);entry['negative']+=int(not positive);entry['splits'].add(split)
                stamp=re.search(r'(20\d{12})',match)
                if stamp:
                    try:date=datetime.strptime(stamp[1],'%Y%m%d%H%M%S').isoformat()
                    except ValueError:pass
                    else:dates.append(date);entry['dates'].add(date)
                labels['source_cheating' if positive else 'source_non_cheating']+=1
                # Preserve the original text; never round float-formatted Steam IDs into integers.
                lossy+=int('e' in row['steamid'].lower() or '.' in row['steamid']);all_rows+=1
        splits.append(dict(split=split,player_match_rows=sum(counts.values()),source_label_counts=dict(counts),
            distinct_match_ids=len(matches),filename_timestamp_min=min(dates) if dates else None,
            filename_timestamp_max=max(dates) if dates else None,source=receipt))
    with zipfile.ZipFile(reader) as z:
        groups=collections.defaultdict(lambda:dict(files=0,expanded_bytes=0,compressed_bytes=0))
        for info in z.infolist():
            if info.is_dir():continue
            group=info.filename.removeprefix(prefix).split('/')[0]
            g=groups[group];g['files']+=1;g['expanded_bytes']+=info.file_size;g['compressed_bytes']+=info.compress_size
        processed=[dict(member=i.filename,expanded_bytes=i.file_size,compressed_bytes=i.compress_size)
            for i in z.infolist() if i.filename.startswith(prefix+'Design/dataset/') and not i.is_dir()]
    report=Path('data/reports');report.mkdir(parents=True,exist_ok=True)
    matches_path=report/'xguardian-match-catalog.csv'
    with matches_path.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['match_id','player_match_rows','source_positive_rows','source_negative_rows','splits','filename_timestamps','patch_version','raw_archive_offset','label_join_to_demo_allowed'])
        writer.writeheader()
        for match,g in sorted(by_match.items()):
            writer.writerow(dict(match_id=match,player_match_rows=g['rows'],source_positive_rows=g['positive'],
                source_negative_rows=g['negative'],splits=';'.join(sorted(g['splits'])),filename_timestamps=';'.join(sorted(g['dates'])),
                patch_version='',raw_archive_offset='',label_join_to_demo_allowed=False))
    local=[];db_path=Path('XGuardian/inventory.sqlite')
    if db_path.exists():
        with sqlite3.connect(db_path) as db:
            for (text,) in db.execute('SELECT record FROM demos'):
                demo=json.loads(text);match=demo['original_filename'].split('_de_',1)[0]
                entry=by_match.get(match)
                local.append(dict(original_filename=demo['original_filename'],patch_version=demo['patch_version'],
                    bytes=demo['demo_bytes'],match_id=match,match_found_in_tables=entry is not None,
                    source_positive_rows=entry['positive'] if entry else None,source_negative_rows=entry['negative'] if entry else None,
                    player_label_join_allowed=False))
    profile=dict(created_at=datetime.now(timezone.utc).isoformat(),artifact_record=17845614,
        input_kind='Experiment results tables; isCheater is the source label, model predictions are not used',
        new_transfer_bytes=reader.transferred,budget_bytes=reader.budget,player_match_rows=all_rows,
        source_label_counts=dict(labels),distinct_match_ids=len(by_match),
        matches_with_source_positive=sum(g['positive']>0 for g in by_match.values()),
        matches_with_only_source_negative=sum(g['positive']==0 for g in by_match.values()),
        matches_present_in_multiple_splits=sum(len(g['splits'])>1 for g in by_match.values()),
        float_formatted_steamid_rows=lossy,player_label_join_to_demo_allowed=False,
        splits=splits,artifact_groups=dict(groups),processed_dataset_members=processed,local_demos=local,
        limits=['Counts describe retained player-match rows in one experiment, not all players in each demo.',
                'Non-cheating source labels require review before use as verified legit.',
                'Timestamps come from match IDs; no global DEM patch or raw offset index was found.',
                'Float-formatted Steam IDs block automatic player label joins to DEMs.',
                'Original complete artifact checksum is not verified by range extraction.'])
    atomic_json(report/'xguardian-data-profile.json',profile)
    print(json.dumps({k:profile[k] for k in ['new_transfer_bytes','player_match_rows','source_label_counts','distinct_match_ids','matches_with_source_positive','matches_with_only_source_negative','matches_present_in_multiple_splits','float_formatted_steamid_rows','local_demos']},indent=2))


if __name__=='__main__':main()
