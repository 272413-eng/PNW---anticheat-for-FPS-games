import hashlib
import json
from pathlib import Path

LABELS = {'cheating', 'legit', 'uncertain', 'unlabeled'}
CHEATS = {'aim_assist', 'wallhack_esp', 'triggerbot', 'other', 'unknown'}


def normalize_label(annotation=None):
    a = annotation or {}
    original = dict(a)
    label = a.get('label', 'unlabeled')
    scope = a.get('scope')
    evidence = a.get('evidence_type', 'none')
    if label not in LABELS or scope not in {None, 'account', 'player_match', 'interval', 'clip'}:
        raise ValueError('Unknown label/scope; supply an explicit source mapping')
    if label != 'unlabeled' and (not a.get('evidence_ref') or evidence == 'none' or scope is None):
        raise ValueError('A label requires evidence and scope')
    # Account ban is evidence about an account, not evidence of cheating in this clip.
    if evidence == 'platform_ban' or scope == 'account':
        label = 'uncertain'
    types = a.get('cheat_types', [])
    if not set(types) <= CHEATS:
        raise ValueError('Unknown cheat type')
    if label == 'unlabeled' and types:
        raise ValueError('Unlabeled cannot assert cheat types')
    return dict(label=label, cheat_types=types, label_scope=scope,
                evidence_type=evidence, evidence_ref=a.get('evidence_ref'),
                verification_status='imported_unverified' if a else 'not_applicable',
                original_annotation=original, annotated_at=a.get('annotated_at'),
                annotation_version=a.get('version'))


def ticks(start, end, origin, rate):
    if start < 0 or end <= start:
        raise ValueError('Invalid half-open interval')
    if origin is None or rate is None:
        return None, None
    if rate <= 0:
        raise ValueError('Invalid tick rate')
    bounds = origin + start * rate, origin + end * rate
    if any(abs(x - round(x)) > 1e-6 for x in bounds):
        raise ValueError('Clip bounds must lie on source ticks')
    return tuple(round(x) for x in bounds)


def validate_annotation_target(item):
    a = item.get('annotation') or {}
    if a.get('label', 'unlabeled') == 'unlabeled':
        return
    if not item.get('player_id') or a.get('player_id') != item['player_id']:
        raise ValueError('Annotation must identify this player; match-level labels cannot propagate')
    if a.get('scope') == 'account':
        return
    if a.get('match_id') != item.get('match_id') or not item.get('match_id'):
        raise ValueError('Annotation must identify this match')
    if a.get('scope') in ('interval', 'clip'):
        if a.get('start_seconds', float('inf')) > item['start_seconds'] or a.get('end_seconds', -1) < item['end_seconds']:
            raise ValueError('Annotation does not cover entire clip')


def assign_groups(rows):
    """Connected components, including transitive player/match/session links."""
    parent = list(range(len(rows)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    seen = {}
    for i, row in enumerate(rows):
        tokens = [('raw', row['raw_sha256']), ('video', row['video_sha256'])]
        for field in ('match_id', 'session_id'):
            if row.get(field):
                tokens.append((field, row['source'], row[field]))
        if row.get('player_id_pseudo'):
            tokens.append(('player', row.get('player_identity_scope'), row['player_id_pseudo']))
        for token in tokens:
            if token in seen:
                parent[find(i)] = find(seen[token])
            seen[token] = i
    components = {}
    for i, row in enumerate(rows):
        components.setdefault(find(i), []).append(row)
    for members in components.values():
        gid = hashlib.sha256('|'.join(sorted(r['clip_id'] for r in members)).encode()).hexdigest()[:20]
        for row in members:
            row.update(group_id=gid, split='pilot')  # No train/test claim for tiny unreviewed pilot.
    return rows


def read_jsonl(path):
    return [json.loads(s) for s in Path(path).read_text(encoding='utf-8').splitlines() if s.strip()]


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
    tmp.replace(path)
