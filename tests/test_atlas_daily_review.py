from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from participant.ops import atlas_experiment as experiment, atlas_recipes as recipes
from participant.ops.atlas_daily_review import END, START, refresh, table_row


class DailyReviewTests(unittest.TestCase):
    def test_paired_replay_reports_source_progress_separately_from_new_transitions(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            rid = 'atlas-demo0033-a02'
            folder = out/'atlas-continuations'/rid
            folder.mkdir(parents=True)
            (folder/'prefix-progress.json').write_text(json.dumps(dict(step=24)))
            (folder/'report.json').write_text(json.dumps(dict(acknowledged_steps=0, target='one_wrist',
                model='gpt-6.2-astra', effort='ultra', decision_count=0)))
            row = dict(run_id=rid, demo=33, branch_round=1, lane='left', start_mode='checkpoint',
                       started_at='2026-12-01T04:19:25+00:00', status='running', source_kind='seed_prefix',
                       source_run='atlas-demo0026-a01', source_gate='carried_to_hands', source_checkpoint_step=239)
            text = table_row(out, row)
            self.assertIn('G3-001-L', text)
            self.assertIn('원본 동작 재생 · 부모 239전이 · 재생 24/239', text)
            self.assertIn(' | 0 | ', text)
            self.assertIn('공식 채점 제외', text)

    def test_frozen_bilateral_wrist_pair_reports_its_assigned_motion(self):
        data = {'completed': []}
        study = experiment.experiment_state(data)
        baseline = recipes.catalog(study)[recipes.BASE]
        candidate = recipes.insert_recipe(study,baseline,recipes.BILATERAL_WRIST)
        study['blocks']['0'] = dict(skill_cards=[], skill_prompt='', design=dict(
            hypothesis_id=recipes.BILATERAL_WRIST, entry_gate='carried_to_hands', target_gate='one_wrist',
            baseline_recipe=baseline['id'], candidate_recipe=candidate['id']))
        with TemporaryDirectory() as tmp:
            for lane, number, recipe, label in (
                ('left',1,baseline,'기준 · 한 손씩 소매에 진입해 손목 정착'),
                ('right',2,candidate,'후보 · 양 손목에 노란 밑단 정렬 후 한 손씩 소매 진입'),
            ):
                row = dict(lane=lane,demo=number,goal='elbows',run_id=f'atlas-demo{number:04d}-a01',
                           started_at='2026-12-01T02:00:00+00:00',status='starting')
                experiment.assign(data,row,None)
                self.assertEqual(row['experiment']['recipe_id'],recipe['id'])
                self.assertEqual(row['recipe_prompt'],recipes.recipe_prompt(recipe,'elbows'))
                self.assertEqual(row['recipe_summary'],label)
                row['recipe_summary'] = '기준 · 첫 소매 전 양 손목에 노란 밑단 정렬'
                output = table_row(Path(tmp),row)
                self.assertIn(label + ' · 목표 양 팔꿈치',output)
                self.assertNotIn(row['recipe_summary'],output)

    def test_korean_launch_date_and_independent_closeout_receipts(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'output/atlas-clean-server').mkdir(parents=True)
            page = root/'docs/active/20261201-atlas-review.ko.md'
            page.parent.mkdir(parents=True)
            page.write_text(f'서문\n{START}\n{END}\n수기 메모\n')

            def save(path, obj):
                dest = root/'output'/path
                dest.parent.mkdir(exist_ok=True, parents=True)
                dest.write_text(json.dumps(obj))

            rid = 'atlas-demo0024-a02'
            row = dict(run_id=rid, lane='right', started_at='2026-11-30T15:01:00+00:00',
                       status='closed', updated_at='2026-11-30T15:02:00+00:00', method=7,
                       reason='full_score', qc=True, reset_verified=True, evaluation_valid=True,
                       step=4, score=50)
            outside = dict(row, run_id='atlas-demo0024-a01', started_at='2026-11-30T14:59:59+00:00')
            queued = dict(row, run_id='atlas-demo0025-a01', started_at=None, status='queued')
            save('atlas/campaign.json', dict(lanes=[queued], completed=[outside,row]))
            save(f'operator-traces/{rid}/attempt.json',
                 dict(run_id=rid, simulation_steps=4, model='gpt-6.2-astra', reasoning_effort='ultra', actor_calls_attempted=2,
                      atlas_verified_landmarks={'first_supported_grasp':3},
                      actor_prompt='PRIVATE', atlas_diagnostic={'gate':'both_wrists','verdict':'uncertain'}))
            save(f'collections/{rid}/run_metadata.json', {'collection_start':dict(verified_after_reset=True,
                 profile='fresh-nearest-table-cp2', start_step=0, table_index=2, shirt_manikin_friction=0.35,
                 episode_seed=42)})
            day = date(2026,12,1)
            refresh(root,day)
            text = page.read_text()
            self.assertIn('전수 QC 미확인', text)
            self.assertNotIn('50/50',text)
            self.assertNotIn(outside['run_id'],text)
            self.assertNotIn(queued['run_id'],text)
            self.assertNotIn('PRIVATE',text)
            self.assertIn('gpt-6.2-astra · ultra · 요청 2회',text)
            self.assertIn('첫 파지 (3)',text)
            self.assertIn('양 손목 불확실',text)
            self.assertIn('00:01:00 / 00:02:00',text)
            self.assertTrue(text.startswith('서문\n'))
            self.assertTrue(text.endswith('\n수기 메모\n'))
            save(f'collections/{rid}/validation.json', dict(quality_passed=True, validated_transitions=4,
                 total_transitions=4, episodes=[{'evaluation':dict(valid=True,raw_points=50,dressing_success=True)}]))
            save(f'collections/{rid}/evaluation_summary.json', {'report':dict(valid=True,result=dict(raw_points=50,
                 breakdown={'pickup':5,'first_sleeve':5,'opposite_shoulder':5,'second_sleeve':5,
                            'left_upper_arm':5,'right_upper_arm':5,'neck':10,'front_orientation':10}))})
            refresh(root,day)
            self.assertIn('QC 통과 · 50/50 · 착의 성공',page.read_text())
            self.assertIn('둘째 소매 5, 왼 위팔 5, 오른 위팔 5, 목 10, 정면 10',page.read_text())
            original = page.stat().st_mtime_ns
            refresh(root,day)
            self.assertEqual(page.stat().st_mtime_ns,original)
