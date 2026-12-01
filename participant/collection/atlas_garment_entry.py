"""Assess garment entry independently from passage through an anatomically identified sleeve."""
from participant.collection.atlas import CAMERAS

SIDES = ('left_wrist', 'right_wrist')
EMPTY = {side: 0 for side in SIDES}
STATES = ('uncertain', 'outside', 'covered_only', 'fingertips_inside', 'wrist_inside')
OPENINGS = ('unknown', 'hem', 'sleeve', 'neck', 'identified_other')
FIELDS = {
    'state': {'type': 'string', 'enum': list(STATES)},
    'opening': {'type': 'string', 'enum': list(OPENINGS)},
    'opening_traced': {'type':'boolean'},
    'crossing_observed': {'type':'boolean'},
    'inside_outside_depth_resolved': {'type':'boolean'},
    'edge_stays_on_same_limb': {'type':'boolean'},
    'withdrawal_observed': {'type':'boolean'},
    'wrist_beyond_edge': {'type':'boolean'},
    'stable_after_settle': {'type':'boolean'},
    'views': {'type':'array','items':{'type':'string','enum':list(CAMERAS)}},
    'evidence': {'type':'string'},
}
SCHEMA = {'type':'object','additionalProperties':False,'properties':FIELDS,'required':list(FIELDS)}
REVIEW = (' Independently record garment_entry for each anatomical hand. Follow the striped forearm through the '
          'wrist to the fingertips before movement, immediately after, and at settle. Look for the same continuous '
          'garment edge and which side of that edge the hand occupies from complementary head and wrist views. '
          'Different cameras may supply different parts of the same trace. In a comparison of stationary states, '
          'an earlier crossing with the same edge retained on the same limb and no visible withdrawal supports '
          'continued insertion when the wrist later disappears. Clearly resolved inside/outside geometry from '
          'two views can establish existing insertion even if the '
          'crossing itself occurred earlier. Describe specifically which view shows the edge, which shows depth, '
          'and whether the fingers or also the anatomical wrist are past it. If only hidden by cloth in projection, '
          'use covered_only. If the hand crossed a real opening of unknown type, use opening=unknown and explain '
          'the visible opening. Entry through a shirt hem is real garment entry but earns no cuff or official credit. '
          'If the hand is already out of the correct distal cuff, a visible exit with the forearm enclosed and the '
          'cuff around the wrist can establish seated sleeve without seeing both lips at once. Never infer a cuff '
          'from a body hem or from a gripper hiding the fingers.')
GUIDE = (' Preserve a hand already inside the garment while tracing whether the entry is a sleeve or body hem. '
         'When the cuff lips are partly occluded, use complementary forearm and hand views to check which side of '
         'the edge each lies on. If one true cuff already encircles a wrist, keep that side supported and work the '
         'other. Record any real retained partial insertion, including through the hem, with its opening type.')


def assess(evidence, panel_views):
    """Return the observed relation and its physically supported insertion level."""
    if not isinstance(evidence, dict):
        return 'uncertain', 0
    state = evidence.get('state')
    views = set(evidence.get('views') or [])
    if not (len(views) >= 2 and views <= panel_views and str(evidence.get('evidence') or '').strip()):
        return 'uncertain', 0
    if state in ('outside', 'covered_only', 'uncertain'):
        return state, 0
    tracked_crossing = evidence.get('crossing_observed') and evidence.get('edge_stays_on_same_limb')
    supported = (evidence.get('opening_traced') and evidence.get('stable_after_settle')
                 and not evidence.get('withdrawal_observed')
                 and (tracked_crossing or evidence.get('inside_outside_depth_resolved'))
                 and evidence.get('opening') in OPENINGS)
    if not supported or state not in ('fingertips_inside', 'wrist_inside'):
        return 'uncertain', 0
    if state == 'wrist_inside' and evidence.get('wrist_beyond_edge'):
        return state, 2
    return 'fingertips_inside', 1
