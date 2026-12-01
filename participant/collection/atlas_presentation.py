"""Public-camera proof of a supported hem presented at both wrist lines."""
FACTOR = 'bilateral_wrist_presentation'
CRITERION = ('Trace the same continuous yellow lower hem between the two supported pads and separately locate '
             'each anatomical wrist line via its hand and forearm. At the settled frame, both portions of this '
             'hem must lie across their respective wrist lines at wrist height. An overhead projection, a hem '
             'still at the fingers, or an obscured side is insufficient. This checks presentation only. '
             'Actual passage into either cuff is judged independently.')


def retry_available(previous, verified_gates):
    return (previous is not None and previous.get('attempt') == 1 and
            previous['verdict'] in ('lost', 'uncertain') and 'one_wrist' not in verified_gates)


def next_action(previous, recovery, verified_gates):
    if recovery and retry_available(previous, verified_gates):
        correction = ('Preserve the supporting fold and change the sightline to reveal the obscured wrist.'
                      if previous['verdict'] == 'uncertain' else
                      'Keep the stronger support, unload the missed edge and realign it at wrist height.')
        return (correction + ' Confirm both folds before a single bounded repeat presentation. '
                'Mark the actual repeat motion in the presentation annotation.')
    if recovery and previous['verdict'] != 'retained' and 'one_wrist' not in verified_gates:
        return ('Return to the sequential sleeve approach. Verify the remaining grips, recover a slipped fold, '
                'and trace the intended cuff and fingertips before testing entry.')
    return 'Test the actual cuff passage independently.'


def attach_schema(schema, cameras):
    views = {'type':'array','items':{'type':'string','enum':list(cameras)}}
    side = {'side':{'type':'string','enum':['left_wrist','right_wrist']}, 'views':views,
            'hem_at_wrist_line_after_settle':{'type':'boolean'}, 'visual_trace':{'type':'string'}}
    fields = {'verdict':{'type':'string','enum':['retained','lost','uncertain']},
              'views':views, 'evidence':{'type':'string'}, 'both_folds_supported':{'type':'boolean'},
              'same_continuous_lower_hem':{'type':'boolean'},
              'presentation_proofs':{'type':'array','items':{'type':'object','additionalProperties':False,
                                    'required':list(side),'properties':side}}}
    additional={'type':'object','additionalProperties':False,'required':list(fields),'properties':fields}
    return dict(schema,required=[*schema['required'],'bilateral_presentation'],
                properties=dict(schema['properties'],bilateral_presentation=additional))


def grounded(record, cameras):
    verdict = record['verdict']
    named = set(record['views'])
    if verdict not in ('retained','uncertain','lost') or not named <= set(cameras) or not record['evidence'].strip():
        raise ValueError('invalid bilateral presentation review')
    demonstrated = {p['side'] for p in record['presentation_proofs'] if
                    p['hem_at_wrist_line_after_settle'] is True and p['visual_trace'].strip()
                    and len(set(p['views'])) >= 2 and set(p['views']) <= named}
    if verdict=='retained' and (record['both_folds_supported'] is not True or
            record['same_continuous_lower_hem'] is not True or demonstrated != {'left_wrist','right_wrist'}):
        verdict='uncertain'
    return dict(record,verdict=verdict)
