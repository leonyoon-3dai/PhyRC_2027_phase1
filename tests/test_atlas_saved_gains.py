from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from participant.ops import atlas_branch


class SavedGainsTest(unittest.TestCase):
    def test_later_slip_keeps_earlier_reproducible_gain_and_actual_terminal(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)
            latest={'wrist_levels': {'left_wrist':0, 'right_wrist':0}, 'evidence':'later slip'}
            gains=[dict(checkpoint=dict(observation_step=i),pose={},review=dict(step=i),frame_sha256=str(i))
                   for i in (3,6)]
            report=dict(last_review=latest,acknowledged_steps=12,saved_gains=gains)
            def independent(folder,r,source,descriptor,lane):
                step=r['acquired_checkpoint']['observation_step']
                self.assertEqual(r['last_review']['step'],step)
                (folder/'end-validation').mkdir()
                (folder/'end-validation.json').write_text(str(step))
                r['end_validation']=dict(qualified=step==3)
                if step==3:
                    r.update(verified_end_source='end-source.json',verified_end_source_sha256='ok')
            with patch.object(atlas_branch,'verify_end',side_effect=independent):
                atlas_branch.verify_saved_gains(folder,report,{},folder/'source.json','left')
            self.assertEqual(report['verified_gain_step'],3)
            self.assertEqual(report['acknowledged_steps'],12)
            self.assertEqual(report['last_review'],latest)
            self.assertEqual(report['gain_restore_attempts'],[dict(step=6,qualified=False),dict(step=3,qualified=True)])
            self.assertTrue((folder/'milestone-reviews/000006/end-validation.json').is_file())
            self.assertEqual((folder/'end-validation.json').read_text(),'3')
