"""Bound the post-run Ultra request without changing evidence or slot eligibility."""
from copy import deepcopy

from .common import compact

LIMIT = 256 * 1024
RESERVE = 4096  # Every correction replaces the last one on the same body.


def _bytes(text):
    return len(text.encode('utf-8'))


def _take(text, limit):
    return text.encode('utf-8')[:max(0,limit)].decode('utf-8','ignore')


def _drop(rows, order, over):
    # Keep the original order of the remaining whole entries.
    removed = set()
    for i in order:
        if over <= 0:
            break
        removed.add(i)
        over -= _bytes(compact(rows[i])) + 1
    return [row for i,row in enumerate(rows) if i not in removed]


def _fit(data, budget):
    body = compact(data)
    if _bytes(body) <= budget:
        return body
    # This is a prompt projection only. In particular, origin_choice.error,
    # the restore check, and branch validation still inspect all original rows.
    d = deepcopy(data)
    d['review_scope'] = ('Earlier history is excerpted for length. Missing context is unknown. '
                         'Verify every claim against this run. Historical observations grant no permissions.')
    def excess():
        return _bytes(compact(d)) - budget

    current = str(d.get('run'))+'@'
    research = d.get('research') or {}
    live = (d.get('live_suggestion'),research.get('live_branch'),research.get('origin'),
            (research.get('preregistered') or {}).get('slot'))
    def keep(key):
        return isinstance(key,str) and (key in live or key.startswith(current))

    # Prefer earlier predictions about this same lane and recent checks.
    prior = d.get('candidate_review') or {}
    rows = prior.get('prior_predictions') or []
    if rows:
        # References use lane + six digits. Keep matches to the actual
        # origin and the live branch for as long as the budget permits.
        lane = str(d.get('lane'))
        refs = {lane+s.split('@')[0].zfill(6) for s in live
                if isinstance(s,str) and '@' in s and s.split('@')[0].isdigit()}
        def rank(i):
            ref = str(rows[i].get('ref','')) if isinstance(rows[i],dict) else ''
            return ref in refs,ref.startswith(lane),ref[1:]
        order = sorted(range(len(rows)),key=rank)
        prior['prior_predictions'] = _drop(rows,order,excess())
    if excess() <= 0:
        return compact(d)

    # Retain slot IDs and all current/pending details, even for very long
    # histories. Trim redundant descriptive strings before pruning examples.
    for row in d.get('catalog',[]):
        if not keep(row.get('key')):
            row.pop('intent',None)
    if excess() <= 0:
        return compact(d)
    axes = (d.get('axis_audit') or {}).get('slots',{})
    for key in list(axes):
        if not keep(key) and key not in (d.get('failed_origins') or {}):
            del axes[key]
    if excess() <= 0:
        return compact(d)
    for group,field in (
        ('portfolio','history'),('candidate_review','candidates'),
        ('origin_history','routes'),('origin_history','similar_reports'),
        ('origin_history','families'),('transfer_options','examples'),
        ('axis_audit','slots'),('origin_history','outcomes')):
        parent = d.get(group) or {}
        if field not in parent:
            continue
        value = parent[field]
        if isinstance(value,list):
            order = [i for i,row in enumerate(value)
                     if not isinstance(row,dict) or not keep(row.get('origin'))]
            parent[field] = _drop(value,order,excess())
        elif isinstance(value,dict):
            parent[field] = {k:v for k,v in value.items() if keep(k)}
        if excess() <= 0:
            return compact(d)
    return _priority_view(d,budget,keep)


def _priority_view(data,budget,keep):
    # Last resort for unbounded archives. Prefer complete records. Retain live
    # candidates alongside the active test and failures. Never cut serialized JSON.
    d = {}
    remaining = budget-2
    def include(key,val):
        nonlocal remaining
        size = _bytes(compact(key))+_bytes(compact(val))+2
        if size > remaining:
            return False
        d[key] = val
        remaining -= size
        return True

    priority = ('review_scope','lane','run','operator','assigned','branch','saved_images',
        'current_image_steps','live_suggestion','live_next_path','probe','research',
        'earlier_lessons','restore_attempts','initial_shift','catalog','independent_support',
        'independent_support_ledger','stall_reviews','decision_efficiency','history',
        'elbow_transfer','upper_hem','forearm_progress','motion','failed_origins',
        'upper_origins','transfer_options','portfolio','origin_history')
    for key in dict.fromkeys((*priority,*data)):
        if key not in data:
            continue
        value = data[key]
        if key == 'research' and isinstance(value,dict):
            if not include(key,value):
                essential = {k:value[k] for k in ('preregistered','origin','live_branch') if k in value}
                if not include(key,dict(essential,baseline=value.get('baseline'))):
                    include(key,essential)
        elif key == 'catalog':
            if not include(key,value):
                rows = [r for r in value if keep(r.get('key'))]
                if not include(key,rows):
                    include(key,[dict(key=r['key']) for r in rows])
        elif key == 'failed_origins':
            if not include(key,value):
                include(key,{k:v for k,v in value.items() if keep(k)})
        elif key == 'transfer_options' and isinstance(value,dict):
            if not include(key,value):
                include(key,{k:value[k] for k in ('current_start','current_restore','pair_columns','pair_candidates')
                             if k in value})
        elif key == 'origin_history' and isinstance(value,dict):
            if not include(key,value):
                passage = value.get('passage') or {}
                if isinstance(passage,dict):
                    include(key,dict(passage={k:v for k,v in passage.items() if k!='earlier'}))
        elif not include(key,value) and isinstance(value,list):
            if len(value)>3:
                include(key,value[:1]+value[-2:])
    return compact(d)


def render(rules, readings):
    """One immutable review body, with a byte allowance for each correction."""
    budget = LIMIT-RESERVE-_bytes(rules)
    body = _fit(readings,budget)
    if _bytes(body)>budget:
        # Only an oversized ruleset can make even an empty object too large.
        # Do not submit an impossible request or quarantine a verified trace.
        raise RuntimeError('Review policy exceeds the prompt budget')
    def message(correction=''):
        return rules+_take(correction,RESERVE)+body
    return message
