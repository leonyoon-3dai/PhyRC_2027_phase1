"""An isolated B058 test, outside the success and normal restoration catalogs.

B057's open-tool routing was witnessed. Its formal restoration was NOT approved.
Test only the later reclosed B057 state, with a new live two-grip restoration
probe. None of the original trial's findings become training or release credit.
"""
from . import common as c, post_wrap, axis_audit, experience

EVIDENCE={
    'verified.json':'56ace0c2e2cafaca9c2c79cf7b34bf922ca490cff6c7ebe7ad8622afa5278477',
    'closed.json':'bb73675ea19234d0710883c40646d3327cc58c0028d98c9cc87c4e1605be71dc',
    'single-support/0000015-forearms/audit.json':'bc88fb6b491070da7183942263dfd3130d9e8cd94af21a3f9e23f9f75c3ef03c',
    'probe.json':'3e57e47ac87bdf78fb24b507bf50b3b3c99cc3d89aa3488d76649266f1212ea3',
    'upper-hem.jsonl':'e72f596948ef8693753a0a21d5929284d66bb8906f22cabfbf1668a118bdc16c',
    'restore-comparison.jsonl':'fb59ceefe32655b00a496512699da1552c66b7029d134ac08aef91ba2ec4d840',
}

def matches(job,src,lessons,test):
    from . import ab_launch as ab
    if not (ab.PACKAGE==c.HOME/'code-v36' and c.LANE=='B'
            and job==ab.dirs('B')/'runs'/'000058' and not job.is_symlink()
            and len(lessons)==1 and isinstance(lessons[0],dict)
            and lessons[0].get('paired_diagnostic') is True
            and post_wrap.paired_assignment(job,'B',src,lessons[0],test)):return False
    j=job.parent/'000057'
    if j.is_symlink() or any((j/k).exists() for k in ('restored.json','error.json','dispute.json','quarantine.json')):
        return False
    if any((j/k).is_symlink() or c.sha(j/k)!=v for k,v in EVIDENCE.items()):return False
    m=c.read(j/'launch.json')
    if not post_wrap._stopped(j,m) or experience.dispute_step(j,m) is not None:return False
    case=experience.case(j,'B')
    if case['kind']!='restore_only' or case.get('eligible_after') is not None:return False
    audit=c.read(j/'single-support/0000015-forearms/audit.json')
    if not (audit['restore'] and audit['working_support'] and not audit['confirmed']
            and audit['report']['tool']=='R1' and all(audit['report'][k] is True for k in
                    ('open_clear','settled','anchor_secure','no_slip','prior_wraps'))):return False
    slot,d=axis_audit._index(j,None,'B')[131]
    clean={k:v for k,v in src.items() if k not in ('trace','root_trace','calibration_trace')}
    if slot!=clean or not post_wrap.observed(d) or d.get('wrap_test')!='capture':return False
    h=c.lines(j/'upper-hem.jsonl')[-1]
    g={r['current']['at']:r['current'] for r in c.lines(j/'restore-comparison.jsonl')}
    return bool(h['previous_at']==131 and h['at']==152
        and g[131]['finger_gap'][1]<g[101]['finger_gap'][1] and g[152]['finger_gap'][1]<g[101]['finger_gap'][1]
        and h['R1']['rise_mm']>0 and h['R1']['blue_rise_mm']>0)

def require(job,src,lessons,test):
    if not matches(job,src,lessons,test):
        raise ValueError('Unverified local diagnostic. No restoration or support credit.')
