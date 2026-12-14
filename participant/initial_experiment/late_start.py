"""Private supervisor measurements and independent RGB review for the two dressing starts."""
import hashlib
import json
from pathlib import Path
import time

import numpy as np

# The official garment builder authors a seven-vertex front V. After its collar
# cut/compaction, these are its two endpoints and centre apex on each CP3 mesh.
# CP3 can refine each triangle into four at construction. It appends midpoint
# vertices without reindexing original landmarks and expands the material subsets.
# Each hash is the entire ordered little-endian int32 triangle array.
NECK = {
    'e2b98206d8b3867251d7d3fa5e8db6ada73ac667e757e45dd7b9dbd87820b991': (5058, 1158, 1145),
    'adb456de170101decabe6878b87226c6d6101e7041d65f3ca7e9c77268fabfe7': (3963, 1158, 1145),
    '14bd2a20e30e8aedfa64e19a0dec20378e0d6cea1b8c50607ff583f74f89fba9': (5058, 1158, 1145),
    'a17e6aef10bdeecde6f4890fd8c1ba407bf810bf0cf08f2e4b2563938bd837da': (3963, 1158, 1145),
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def store(path, value):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')
    temp.replace(path)


class LateMeasurements:
    def __init__(self, env):
        from Policy.evaluation_live import IsaacMeasurements
        self.live = IsaacMeasurements(env.backend, env.cloths, env.rigs, env.M)
        topology = hashlib.sha256(np.asarray(self.live.geometry.faces, dtype='<i4').tobytes()).hexdigest()
        if topology not in NECK:
            raise ValueError(f'Unknown official shirt topology at late-stage start: {topology}')
        self.neck = list(NECK[topology])
        if not set(self.neck) <= set(self.live.geometry.collar) & set(self.live.geometry.front_ids):
            raise ValueError('The three authored collar landmarks are absent')

    def sample(self, env, boundary, stage):
        from Policy.evaluation_live import grasp_health
        from Policy.state import array
        world = array(env.cloths[0].get_world_positions())[0]
        end_l, apex, end_r = world[self.neck]
        health = grasp_health(env.cloths, env.rigs, env.stage)
        healthy = [bool(x['attached'] and x.get('anchor_count',0)>0 and x['anchor_p95_error_m'] <= .035) for x in health]
        result = {'step': boundary, 'hold': healthy,
                  'v_apex_below_endpoints_m': [float(end_l[2]-apex[2]), float(end_r[2]-apex[2])]}
        if stage == 6:
            result['wrist_in_sleeve'] = self.live.measure()['wrist_in_sleeve']
        return result


def physical_checks(stage, rows):
    if stage == 5:
        recent = rows[-21:]
        return {'v_apex_below_both_endpoints_for_one_second':
                len(recent)==21 and all(b['step']==a['step']+1 for a,b in zip(recent,recent[1:]))
                and all(min(r['v_apex_below_endpoints_m'])>0 for r in recent),
                'single_jaw_support_during_prefix': any(sum(r['hold'])==1 for r in rows)}
    if stage == 6:
        return {'both_wrists_in_sleeves_at_entry': bool(rows and all(
            rows[-1].get('wrist_in_sleeve',{}).get(side) is True for side in ('left','right')))}
    raise ValueError('Invalid late stage')


def review_actual(folder, stage, seed, bound, prefix_sha, checks, records, rows):
    payload={'stage':stage,'seed':seed,'boundary':bound,'prefix_sha256':prefix_sha,
             'checks':checks,'checked_before_first_policy_action':True,'at_boundary':rows[-1]}
    if not all(checks.values()):
        return {**payload,'eligible':False}
    req = {'stage':stage,'seed':seed,'prefix_sha256':prefix_sha,'frames':records}
    store(folder/'request.json',req)
    stop = time.monotonic()+240
    while time.monotonic()<stop and not (folder/'response.json').is_file():
        time.sleep(.25)
    if not (folder/'response.json').is_file():
        return {**payload,'eligible':None,'review_unavailable':True}
    review = json.loads((folder/'response.json').read_bytes())
    passed = review.get('request_sha256')==sha(folder/'request.json') and review.get('decision',{}).get('verdict')=='eligible'
    return {**payload,'eligible':passed,'fresh_multiview_review':review}


def reviewer(run, stage, seed, prefix_sha):
    from participant.collection.codex_actor import Actor, DEFAULT_MODEL, DEFAULT_EFFORT
    import tempfile
    packet = run/'result/late-entry'
    request = packet/'request.json'
    while not request.exists():
        if (run/'result/start-check.json').exists():
            return
        time.sleep(1)
    q=json.loads(request.read_bytes())
    if (q['stage'], q['seed'], q['prefix_sha256'])!=(stage,seed,prefix_sha):
        raise ValueError('Mismatch in actual start review')
    records=q['frames']
    images=[]
    for row in records:
        path=packet/f"step-{int(row['boundary']):04}.png"
        if sha(path)!=row['sha256']:
            raise ValueError('Changed start-review RGB evidence')
        images.append(path)
    if not 2<=len(images)<=16:
        raise ValueError('Missing chronological start views')
    prompt=('Judge the exact final pre-action posture using only the time-ordered public cameras, '
            'overview, R0/R1 wrist, R0/R1 head. Boundaries: '+str([r['boundary'] for r in records])+'. '
            +('Confirm that a one-gripper turn occurred, the V apex finishes below both ends, and both human wrists are accessible for entry in separate sleeves.'
              if stage==5 else 'Confirm both human wrists actually passed into different sleeves and remain loaded at the final boundary. Look for each cuff and its corresponding hand.')
            +' Mark ambiguous for occlusion or unresolvable topology; never infer from cloth overlap alone. Give specific camera and side evidence and two or more sampled boundary numbers.')
    schema={'type':'object','additionalProperties':False,'properties':{
        'verdict':{'type':'string','enum':['eligible','ineligible','ambiguous']},
        'evidence':{'type':'string'},'boundaries':{'type':'array','items':{'type':'integer'}}},
        'required':['verdict','evidence','boundaries']}
    with tempfile.TemporaryDirectory() as local:
        with Actor(Path(local),model=DEFAULT_MODEL,effort=DEFAULT_EFFORT) as audit:
            answer=audit.invoke(prompt,images,schema)
    verdict=answer['decision']
    if len(set(verdict['boundaries']))<2 or not set(verdict['boundaries'])<=set(r['boundary'] for r in records):
        raise ValueError('The visual review lacks two verifiable observations')
    store(packet/'response.json',{'request_sha256':sha(request),'decision':verdict,'model':answer['model'],
                                 'effort':answer['effort'],'cli_version':answer['cli_version'],
                                 'cli_usage_model':answer['cli_usage_model'],'response_model':answer['response_model'],
                                 'prompt_sha256':answer['prompt_sha256']})


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run',type=Path)
    parser.add_argument('stage',type=int,choices=(5,6))
    parser.add_argument('seed',type=int)
    parser.add_argument('prefix_sha256')
    args=parser.parse_args()
    reviewer(args.run,args.stage,args.seed,args.prefix_sha256)


if __name__=='__main__':
    main()
