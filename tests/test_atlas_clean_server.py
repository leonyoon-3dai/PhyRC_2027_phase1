import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from participant.ops import atlas_clean_server as clean


class CleanServerTests(unittest.TestCase):
    def test_owned_hold_survives_resume_setup_and_releases_to_continuous_window(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            atlas = root/'output/atlas'
            state_path = root/'output/atlas-clean-server/state.json'
            hold = atlas/'defer-launch'
            state = {'id':'test-restore','phase':'restored','revision':'d'*40,'runtime_ready':True}
            clean.save(atlas/'campaign.json',{'collection_window':{'status':'drained'}})
            clean.save(atlas/'drain.json',{'requested_at':'test'})
            clean.save(root/'output/atlas-live/state.json',{'lanes':[{'lane':'left'}],'drained':True})
            clean.save(root/'.codex/auth.json',{})
            clean.save(hold,{'reason':'clean_restore_waiting_for_owner','restore_id':state['id']})
            calls = []
            def invoke(command, **kwargs):
                calls.append([str(x) for x in command])
                self.assertTrue(hold.exists())
                if command[-1] == '--resume':
                    (atlas/'drain.json').unlink()
            with patch.multiple(clean, ROOT=root,OUT=root/'output',ATLAS=atlas,STATE=state_path,HOLD=hold), patch.object(
                    clean,'verify'), patch.object(clean,'prepare'), patch.object(clean,'have_service',return_value=False), patch.object(
                    clean,'verify_backup_account'), patch.object(clean,'run',side_effect=invoke), patch.object(
                    clean.subprocess,'run',return_value=SimpleNamespace(returncode=0)), patch.object(
                    Path,'home',return_value=root), patch('scripts.atlas_backup.private_info',return_value=SimpleNamespace(sha='d'*40)):
                clean.resume(state)
            self.assertFalse(hold.exists())
            self.assertEqual(json.loads(state_path.read_text())['phase'],'running')
            self.assertEqual(json.loads((atlas/'window-request.json').read_text())['mode'],'until_feedback')
            self.assertEqual(len(calls),4)

    def test_restore_cannot_claim_an_existing_campaign_or_replace_an_operator_hold(self):
        with TemporaryDirectory() as tmp:
            atlas=Path(tmp)/'atlas'
            hold=atlas/'defer-launch'
            clean.save(atlas/'campaign.json',{'completed':[]})
            with patch.multiple(clean, ATLAS=atlas,HOLD=hold,STATE=Path(tmp)/'state.json'):
                with self.assertRaises(SystemExit):
                    clean.claim()
                clean.save(hold,{'reason':'owner'})
                with self.assertRaises(SystemExit):
                    clean.guard({'id':'clean'},create=True)
                self.assertEqual(clean.read(hold),{'reason':'owner'})
