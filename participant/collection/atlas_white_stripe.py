"""Track the yellow hem relative to an identifiable white anatomical forearm stripe."""
from participant.collection.atlas import CAMERAS


SIDES=('left_wrist','right_wrist')
flag={'type':'boolean'}
visibility={'type':'string','enum':['visible','partly_covered','yellow_hem_covers','unobservable']}
gap={'type':'string','enum':['narrower','unchanged','wider','unknown']}
FIELDS={
    'ordinal':{'type':'integer','minimum':0},'before':visibility,'immediate':visibility,'settled':visibility,
    'gap_after_motion':gap,'gap_after_settle':gap,'same_yellow_hem_and_stripe':flag,'body_registered':flag,
    'other_occlusion_excluded':flag,'same_anchor_gap_retained':flag,'reference_covered_in_all_panels':flag,
    'reference_ordinal':{'type':'integer','minimum':0},
    'views':{'type':'array','items':{'type':'string','enum':list(CAMERAS)}},
}
SCHEMA={'type':'object','additionalProperties':False,'properties':FIELDS,'required':list(FIELDS)}
REVIEW=(' For white_stripe on each wearer side, number WHITE anatomical forearm stripes from the wrist '
        'toward the elbow, starting at 1. Use 0 when the ordinal cannot be identified. Register the limb '
        'using the same wrist and elbow axes, neighboring stripes and pose in two current cameras; count '
        'from the same anatomical origin even if distal stripes disappear under cloth. Track the SAME '
        'physical YELLOW hem, and the gap along the forearm to the same stripe divided conceptually by '
        'visible wrist-to-elbow length, never image pixels. Classify the gap after motion AND after settling '
        'relative to BEFORE, without inventing a numeric distance. If a jaw, rotation, foreshortening, '
        'camera crop or changing fold may obscure it, report unobservable. yellow_hem_covers means the hem '
        'passed the named stripe and garment fabric itself hides it. A mere image-space overlap is insufficient. '
        'Set same_anchor_gap_retained only when an explicitly supplied earlier narrowing reference identifies '
        'the same working stripe and its before-to-current gap stays smaller through the current boundaries. '
        'Set reference_covered_in_all_panels only for an explicitly requested previously earned ordinal: '
        'independently re-identify that original exposed stripe from its labeled reference, track this same '
        'yellow hem, rule out other occluders, and verify that actual fabric covers it in ALL current '
        'evaluation panels. Return reference_ordinal for that reidentified stripe, otherwise 0. '
        'Reference photos identify landmarks only. Describe the stripe, hem and two named '
        'camera observations in the forearm evidence; this is garment coverage, independently of cuff entry.')


def registered(evidence,panel_views):
    item=evidence.get('white_stripe') or {}
    views=set(item.get('views',()))
    return (len(views)>=2 and views<=set(panel_views) and views<=set(evidence.get('views',()))
            and evidence.get('edge_kind')=='hem' and evidence.get('edge_traced_on_limb') is True
            and evidence.get('retained_after_settle') is True and bool(evidence.get('evidence','').strip())
            and all(item.get(k) is True for k in ('same_yellow_hem_and_stripe','body_registered','other_occlusion_excluded')))


def retained(landmarks,review):
    """Each requested prior ordinal was explicitly identified from its own earlier exposed frame."""
    for side in landmarks:
        evidence=(review.get('forearm_evidence') or {}).get(side) or {}
        if not (registered(evidence,review.get('views',()))
                and evidence['white_stripe'].get('reference_ordinal')==landmarks[side]['ordinal']
                and evidence['white_stripe'].get('reference_covered_in_all_panels') is True):
            return False
    return True


def assess(evidence,panel_views,prior=None):
    w=evidence.get('white_stripe') or {}
    ordinal=w.get('ordinal',0)
    state='unconfirmed'
    cumulative=False
    if (type(ordinal) is int and ordinal>0 and registered(evidence,panel_views)
            and w.get('before') in ('visible','partly_covered') and w.get('immediate')!='unobservable'
            and w.get('settled')!='unobservable'):
        visible=('visible','partly_covered')
        onset=w.get('immediate')=='yellow_hem_covers' or w.get('gap_after_motion')=='narrower'
        narrower=onset and w.get('gap_after_settle')=='narrower'
        cumulative=bool(prior and prior['ordinal']==ordinal and w.get('same_anchor_gap_retained') is True
                        and w.get('gap_after_motion') in ('unchanged','narrower')
                        and w.get('gap_after_settle') in ('unchanged','narrower'))
        if onset and w.get('settled')=='yellow_hem_covers':
            state='covered'
        elif w.get('settled') in visible and (narrower or cumulative):
            state='narrowing'
        elif w.get('immediate') in visible and w.get('settled') in visible and w.get('gap_after_settle')=='unchanged':
            state='unchanged'
    new_narrowing=(state=='narrowing' and cumulative and w.get('gap_after_motion')=='narrower'
                   and w.get('gap_after_settle')=='narrower')
    return dict(state=state,ordinal=ordinal,views=w.get('views',[]),cumulative=cumulative,new_narrowing=new_narrowing)
