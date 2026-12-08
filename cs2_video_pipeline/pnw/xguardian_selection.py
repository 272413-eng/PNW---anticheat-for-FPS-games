"""Size-limited complete DEM sample, with auditable match-level cheating evidence."""
import csv
import json
from pathlib import Path
import re
from .acquire import atomic_json,sha256


class SampleComplete(Exception):pass


def match_id(name):
    # Exact original match token; never infer it from a timestamp alone.
    return re.sub(r'_de_[A-Za-z0-9_]+\.dem$', '', Path(name).name,flags=re.I)


def load_evidence(paths):
    evidence={}
    for value in paths:
        path=Path(value).resolve();receipt=json.loads(path.with_suffix(path.suffix+'.receipt.json').read_text(encoding='utf-8'))
        digest=sha256(path)
        if digest!=receipt['sha256']:raise ValueError(f'Annotation checksum mismatch: {path}')
        with path.open(encoding='utf-8-sig',newline='') as src:
            for line,row in enumerate(csv.DictReader(src),2):
                if row['isCheater'] not in ('0','1'):raise ValueError('Unknown source isCheater value')
                if row['isCheater']=='1':
                    evidence.setdefault(row['match_id'],[]).append(dict(
                        evidence_type='source_annotation',label_scope='player_match',source_label='1',
                        source_label_field='isCheater',source_player_ref=row['steamid'],
                        exact_player_identity_verified=False,verification_status='imported_unverified',
                        csv_path=str(path),csv_sha256=digest,line=line,source_member=receipt['member'],
                        source_url=receipt['archive_url']))
    if not evidence:raise ValueError('No source-positive matches in verified annotation inputs')
    return evidence


class Selection:
    def __init__(self,root,evidence,maximum=10_000_000_000,minimum=9_800_000_000,positive_reserve=1_000_000_000):
        if not 0<minimum<=maximum or not 0<=positive_reserve<maximum:raise ValueError('Invalid DEM sample bounds')
        self.root=Path(root);self.evidence=evidence;self.maximum=maximum;self.minimum=minimum
        self.positive_reserve=positive_reserve;self.skipped=0

    def summary(self,db,persist=True):
        records=[json.loads(r[0]) for r in db.execute('SELECT record FROM demos')]
        unique={r['demo_sha256']:r for r in records}
        positives=[r for r in unique.values() if self.evidence.get(match_id(r['original_filename']))
                   and r['header'].get('game')=='CS2' and not r.get('framing_error')
                   and (r['provenance'].get('zip_crc_verified') or r['provenance'].get('container')=='tar')]
        size=sum(r['demo_bytes'] for r in unique.values())
        result=dict(demo_bytes=size,maximum_demo_bytes=self.maximum,minimum_demo_bytes=self.minimum,
            unique_demos=len(unique),positive_matches=len({match_id(r['original_filename']) for r in positives}),
            positive_demo_sha256=[r['demo_sha256'] for r in positives],skipped_this_run=self.skipped,
            sample_ready=self.minimum<=size<=self.maximum and bool(positives),
            evidence_scope='Source-labeled cheating player exists in this exact match; not all players are cheating.',
            identity_limitation='Source float-formatted Steam IDs are not automatically joined to exact DEM identities.',
            source_positive_matches=[dict(match_id=match_id(r['original_filename']),demo_path=r['demo_path'],
                demo_sha256=r['demo_sha256'],evidence=self.evidence[match_id(r['original_filename'])]) for r in positives])
        if persist:atomic_json(self.root/'sample.json',result)
        return result

    def check(self,db):
        result=self.summary(db)
        if result['demo_bytes']>self.maximum:raise ValueError('Existing sample already exceeds configured DEM limit')
        if result['sample_ready']:raise SampleComplete('Complete DEM target reached, including a source-positive match')
        return result

    def should_store(self,db,size,provenance):
        state=self.check(db);positive=bool(self.evidence.get(match_id(provenance['demo_member'])))
        ceiling=self.maximum if state['positive_matches'] or positive else self.maximum-self.positive_reserve
        if state['demo_bytes']+size>ceiling:
            self.skipped+=1;return False
        return True

    def after_store(self,db,key):
        row=db.execute('SELECT record FROM demos WHERE source_key=?',(key,)).fetchone()
        if row:
            record=json.loads(row[0]);identity=match_id(record['original_filename'])
            record.update(match_id=identity,source_match_cheating_evidence=self.evidence.get(identity,[]))
            # DEM-wide label remains unlabeled; this evidence is scoped to individual source players.
            db.execute('UPDATE demos SET record=? WHERE source_key=?',(json.dumps(record,ensure_ascii=False),key));db.commit()
        self.check(db)
