"""A fresh Ultra view of a recurring constraint, isolated from the actuator session."""
from . import common as c, stall_audit, arm_transfer

BRIEF=dict(type='string',minLength=1,maxLength=220)
SCHEMA=c.fields(recommend=c.enum(['preserve','different_test','change_origin']),
                observation=BRIEF,distinguish=BRIEF,protect=BRIEF)
PROMPT="""Independently audit a recurring constraint. Do not issue motor commands, select a
checkpoint or certify support. Images are from this episode only in chronological order, NOW last.
Compare the actual cloth response to both predictions, including the latest pending effect.
Preserve if genuine progress, new visibility, productive settling or protection warrants it.
For different_test identify a physical discriminator here. Recommend change_origin if the
obstacle persists and earlier geometry would change it. Visibility loss, interrupted motion
and delayed settling alone cannot refute a mechanism. After wrist passage distinguish tool travel
from forearm loading, yellow versus blue retreat, each cuff exit and a catch on one or both fists.
When transfer_attempt remains unresolved across a return to wrists, compare the original
elbow prediction with the blue panels on BOTH forearms now. A recovered view or wrist
does not finish that objective. If the previously suggested test ran, state what actually
changed. Do not suggest another inspection of the same hidden bend without a new line of
sight or mechanical discriminator. Compare useful arm-axis feed under renewed bilateral
proof with changed load sharing or a pre-catch origin. Preserve gains independently.
Compare forearm_progress.change to the last motion. Protect cumulative_change since the
anchor separately. An earlier gain cannot justify repeating a stalled test. Inspect stripes and the same panel
boundary over the whole interval. Wrist-nearest blue is resampled, not a tracked point.
Separate lasting rim travel, panel transfer and independent load. If grips and contacting
folds are unchanged after distinct directions, prefer change_origin unless protection,
fresh progress or a genuinely different contact or load test is available here.
Do not license release or blind resumption. No time or count quota. Brief complete facts.
Avoid placeholders. If uncertain, say which evidence is missing and what to protect.
STALL_OBSERVATIONS
"""
GUIDE=('Address independent_stall_review. In audit_response give the observed effect or '
       'specific different physical condition justifying the choice. If change_origin is advised '
       'and no contrary evidence or distinct test exists, branch upstream or reset. '
       'Keep actual gains, never infer wrist support from this recommendation.')


def _placeholder(value):
    return (not isinstance(value,str) or
            value.strip(' \t\n\r.!?…').casefold() in ('','broken','n/a','null','undefined','error'))

def consider(actor,packet,schema,shots):
    if getattr(actor,'wrist_mode',None)!='adaptive' or not packet.get('can_branch'):
        return schema
    request=stall_audit.build(packet,actor.history,getattr(actor,'last_stall_review',None))
    if not request:return schema
    step=packet['step']
    root=actor.folder/'stall-auditor'/str(step)
    # Keep reference examples, peer observations and any restored parent frames out.
    ticks={request[k]['at'] for k in ('prior_test','observed')}
    ticks.add(packet['strategy_review'].get('last_gain_at'))
    ticks.add((request.get('reconsider') or {}).get('at'))
    progress=packet.get('forearm_progress') or {}
    ticks.add(progress.get('anchor_at'))
    for test in (request.get('contact_review') or {}).get('tests',[]):
        ticks.add(test.get('observed'))
    transfer=stall_audit.transfer_watch.outstanding(packet)
    if transfer:
        ticks.update(transfer.get(k) for k in ('issued','observed'))
    ticks.add(step)
    views={t:actor.folder/f'now-{t}.png' for t in ticks if isinstance(t,int) and t<=step}
    views={t:f for t,f in views.items() if f.is_file()}
    if step not in views:return schema
    inputs=dict(request=request,step=step,image_steps=sorted(views),route=packet.get('route'),
                previous_goal=packet['strategy_review'].get('prior_test'),
                watch=packet.get('progress_watch'),transfer=packet.get('wrist_transition'),
                motion=packet.get('last_motion'),grips=packet.get('closed'))
    if progress:
        inputs['forearm_progress']=progress
        inputs['forearm_preview']=(packet.get('bilateral_check') or {}).get('forearm_preview')
    if (request.get('state') or {}).get('phase'):
        bilateral=packet.get('bilateral_check') or {}
        motion=bilateral.get('motion') or {}
        inputs['transfer']=dict(phase=request['state']['phase'],current_stage=packet.get('stage'),
            left=motion.get('left'),right=motion.get('right'),
            release=bilateral.get('last_release'),retention=packet.get('retention'))
        if transfer:
            inputs['transfer_attempt']={k:transfer.get(k) for k in
                ('issued','goal','test','expected','observed','stopped','target_W_mm','actual_W_mm',
                 'remaining_W_mm','stationary_from','reason','result','response')}
    guide=GUIDE
    if packet.get('post_wrap_only'):
        inputs['post_wrap_only']=packet['post_wrap_only']
        guide=guide.replace('branch upstream or reset','branch within the eligible post-entry origins')
        if packet.get('elbow_transfer'):
            inputs['elbow_transfer']=packet['elbow_transfer']
            inputs['test']='Separate changes of upper and lower bands, jaw motion along the sloped arms, and retained panel travel after settling. Check whether both tools actually followed the command. No restart before both wrists.'
    prompt=PROMPT+c.compact(inputs)
    answer=c.ask(root,'ultra',prompt,SCHEMA,[views[t] for t in sorted(views)],'consult')
    receipt=c.read(root/'accepted.json')
    incomplete=[k for k in ('observation','distinguish','protect') if _placeholder(answer.get(k))]
    if incomplete:
        # Preserve receipt and cost, never present this advice or let it suppress
        # a subsequent valid review. Primary decision and all guards stay active.
        c.add(actor.folder/'stall-incomplete.jsonl',dict(at=step,fields=incomplete,sha=receipt['sha']))
        packet['stall_review_unavailable']='Incomplete independent reading. Compare visible effects and upstream options anew.'
        return schema
    entry=dict(at=step,request=request,answer=answer,sha=receipt['sha'])
    actor.last_stall_review=entry
    c.add(actor.folder/'stall-audit.jsonl',entry)
    packet['independent_stall_review']=dict(at=step,advice=answer,sha=receipt['sha'],instructions=guide)
    return c.fields(**schema['properties'],audit_response=BRIEF)

def verify(job,decisions):
    reviews={x['at']:x for x in c.lines(job/'stall-audit.jsonl')}
    for d in decisions:
        step=d['at']
        if step not in reviews and 'audit_response' not in d:continue
        op=job/'operator'/d['folder']
        main=op/c.read(op/'accepted.json')['attempt']
        from . import efficiency
        _,payload=efficiency._decode((main/'prompt.txt').read_text())
        r=reviews[step]
        memo=payload['independent_stall_review']
        root=job/'stall-auditor'/str(step)
        selected=c.read(root/'accepted.json')
        folder=root/selected['attempt']
        rec=c.read(folder/'receipt.json')
        if not (d.get('audit_response','').strip() and rec['status']=='verified'
                and rec['model']==c.astra.MODEL and rec['effort']==selected['effort']=='ultra'
                and not rec['agent_spawns'] and rec['prompt_sha256']==c.sha(folder/'prompt.txt')
                and selected['sha']==memo['sha']==r['sha']==c.sha(folder/'response.json')
                and memo['advice']==r['answer']==c.read(folder/'response.json')
                and r['request']['at']==memo['at']==step
                and rec['session_id']!=c.read(main/'receipt.json')['session_id']):
            raise ValueError('Unverified independent stagnation review')


def check(packet,d):
    if packet.get('stage') in ('check','align','enter','wrists','arms','grasp','sleeves','head','finish'):
        jam=arm_transfer.roll_error(packet,d)
        if jam:return jam
    item=packet.get('independent_stall_review') or {}
    if item and 'audit_response' in d and _placeholder(d.get('audit_response')):
        return 'Replace the placeholder in audit_response with the actual physical evidence or the unresolved constraint.'
    if not item or d.get('close_run'):return
    answer=item.get('advice') or {}
    if answer.get('recommend') not in ('different_test','change_origin'):return
    if d.get('effect') in ('recovered','waiting') or d.get('goal_delta') in ('advanced','settling'):return
    if d.get('effect')=='progress' and not stall_audit.transfer_watch.outstanding(packet):return
    from .branch_review import _words
    premise=_words(d.get('changed_premise') or d.get('new_mechanism'))
    if not premise or premise==_words(d.get('physical_test')):
        return ('The independent review calls for a different contact or origin. Give changed_premise with '
                'fresh evidence or a distinguishing new mechanism, or close and choose an upstream state.')
