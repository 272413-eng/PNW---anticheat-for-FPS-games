"""Conservative metadata-only import of XGuardian isCheater annotations."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from collections import Counter
from .acquire import sha256, atomic_json
from .core import normalize_label, write_jsonl


def map_flag(value):
    # Upstream creates isCheater by membership in cheaterlist, not by manual review of every negative.
    if value=='1':return 'cheating'
    if value=='0':return 'uncertain'
    raise ValueError('Unexpected isCheater flag; no implicit coercion')


def import_labels(path, output='data/processed/annotations/xguardian.jsonl'):
    path=Path(path);digest=sha256(path)
    receipt=json.loads(path.with_suffix(path.suffix+'.receipt.json').read_text(encoding='utf-8'))
    if receipt['sha256'] != digest:
        raise ValueError('CSV differs from extracted-member receipt')
    rows=[];seen=set()
    with path.open(encoding='utf-8',newline='') as f:
        reader=csv.DictReader(f)
        if not {'steamid','match_id','isCheater'}<=set(reader.fieldnames):
            raise ValueError('Missing identity/label columns')
        for lineno,r in enumerate(reader,2):
            identity=(r['match_id'],r['steamid'])
            if identity in seen:raise ValueError('Duplicate player/match annotation')
            if not all(identity):raise ValueError('Missing source identity')
            seen.add(identity)
            ref=f'{path.as_posix()}#line={lineno}'
            label=map_flag(r['isCheater'])
            a=dict(label=label,scope='player_match',evidence_type='source_annotation',evidence_ref=ref,
                cheat_types=['unknown'] if label=='cheating' else [],version='xguardian-isCheater-v1')
            mapped=normalize_label(a)
            mapped['original_annotation']=dict(r)  # includes separate model-prediction columns; these never define the label.
            rows.append(dict(record_type='player_match_annotation',schema_version='0.1.0',
                annotation_id=hashlib.sha256(f'{digest}:{lineno}'.encode()).hexdigest(),
                source='xguardian_artifact_results',source_revision='zenodo:17845614:v1',
                source_url=receipt['archive_url'],source_member=receipt['member'],raw_path=path.as_posix(),raw_sha256=digest,
                match_id=r['match_id'],source_player_ref=r['steamid'],
                player_id_pseudo=hashlib.sha256(('xguardian_lossy_id:'+r['steamid']).encode()).hexdigest(),
                player_identity_scope='xguardian_lossy_scientific_notation_not_joinable_to_steamid',
                source_label_field='isCheater',source_label=r['isCheater'],mapping_version='xguardian-isCheater-v1',
                video_path=None,clip_id=None,video_join_status='blocked_lossy_identity_and_no_corresponding_demo',
                usage_status='metadata_local_research_GPL3plus_record_review_required',
                license_ref='https://zenodo.org/records/17845614',**mapped))
    from jsonschema import Draft202012Validator
    schema=json.loads(Path('configs/xguardian-annotation.schema.json').read_text(encoding='utf-8'))
    validator=Draft202012Validator(schema)
    for row in rows:
        validator.validate(row)
    write_jsonl(output,rows)
    report=dict(records=len(rows),labels=dict(Counter(r['label'] for r in rows)),
        source_labels=dict(Counter(r['source_label'] for r in rows)),source_matches=len({r['match_id'] for r in rows}),
        no_video_joins=True,schema_validated=True,source_path=path.as_posix(),raw_sha256=digest,
        identity_precision_warning='Source IDs are scientific-notation floats with lost digits. Do not round or join to exact Steam IDs.',
        mapping={'1':'cheating; source player/match annotation; imported_unverified; type unknown',
                 '0':'uncertain; absence from upstream cheaterlist does not establish legit'})
    atomic_json('data/reports/xguardian-labels.json',report)
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',required=True)
    a=p.parse_args();print(json.dumps(import_labels(a.input)))
