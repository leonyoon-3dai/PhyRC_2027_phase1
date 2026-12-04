import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from participant.ops import atlas_clean_server as clean


class CleanServerTests(unittest.TestCase):
    def test_project_hf_does_not_skip_user_cli_install(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            meta = root / 'output/atlas-clean-server'
            uv = meta / 'tools/bin/uv'
            tool_bin = root / '.local/bin'
            for executable in (uv, root / '.venv/bin/hf'):
                executable.parent.mkdir(parents=True)
                executable.touch()
                executable.chmod(0o700)
            shell_env = {'PATH': '/usr/bin'}
            with patch.multiple(clean, ROOT=root, META=meta), patch.object(
                Path, 'home', return_value=root
            ), patch.dict(os.environ, shell_env, clear=True), patch.object(
                clean, 'run', return_value=SimpleNamespace(stdout=f'{tool_bin}\n')
            ) as run:
                clean.bootstrap_tools()
            self.assertEqual([call.args[0][1:] for call in run.call_args_list], [
                ['tool', 'dir', '--bin'], ['tool', 'install', 'hf==2.5.0'], ['tool', 'update-shell'],
            ])
            self.assertEqual(run.call_args.kwargs['env'], shell_env)

    def test_staged_pair_keeps_its_window_and_uses_only_its_two_lanes(self):
        from participant.ops.atlas_groups import PAIRED_PROTOCOL
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            atlas = root/'output/atlas'
            manifest = root/'output/atlas-clean-server/snapshot.json'
            clean.save(manifest, {'files': {}})
            state = dict(id='paired-restore',phase='starting')
            campaign = dict(group_protocol=PAIRED_PROTOCOL,collection_window=dict(id='original',status='armed'),
                            lanes=[dict(lane=side,status='queued',branch_round=1) for side in ('left','right')])
            clean.save(atlas/'campaign.json',campaign)
            clean.save(atlas/'drain.json',{})
            clean.save(atlas/'defer-launch',dict(reason='clean_restore_waiting_for_owner',restore_id=state['id']))
            cmds = []
            def invoke(command):
                self.assertTrue((atlas/'defer-launch').exists())
                cmds.append([str(s) for s in command])
                if command[-1] == '--resume':
                    (atlas/'drain.json').unlink()
                if Path(command[-1]).name == 'start_dressing_atlas.sh':
                    self.assertFalse((atlas/'drain.json').exists())
                    clean.save(root/'output/atlas-live/state.json',dict(lanes=campaign['lanes']))
            with patch.multiple(clean,ROOT=root,OUT=root/'output',ATLAS=atlas,HOLD=atlas/'defer-launch',
                                STATE=root/'output/atlas-clean-server/state.json',MANIFEST=manifest), patch.object(
                                clean,'run',side_effect=invoke), patch.object(clean.subprocess,'run',
                                return_value=SimpleNamespace(returncode=0)):
                clean.resume(state)
            self.assertEqual([Path(cmd[-1]).name for cmd in cmds],
                             ['phyrc-atlas-restore-practice.timer','--resume','start_dressing_atlas.sh','start_atlas_backup.sh'])
            self.assertEqual(clean.read(atlas/'campaign.json')['collection_window'],campaign['collection_window'])
            self.assertFalse((atlas/'window-request.json').exists())

    def test_owned_hold_survives_resume_setup_and_releases_to_continuous_window(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            atlas = root/'output/atlas'
            manifest = root/'output/atlas-clean-server/snapshot.json'
            clean.save(manifest, {'files': {}})
            state_path = root/'output/atlas-clean-server/state.json'
            hold = atlas/'defer-launch'
            state = {'id':'test-restore','phase':'restored','revision':'d'*40,'runtime_ready':True}
            clean.save(atlas/'campaign.json',{'collection_window':{'status':'drained'},
                                               'lanes':[{'lane':'left','status':'waiting_peer'}]})
            clean.save(atlas/'drain.json',{'requested_at':'test'})
            clean.save(root/'output/atlas-live/state.json',{'lanes':[{'lane':'left'}],'drained':False})
            clean.save(root/'.codex/auth.json',{})
            clean.save(hold,{'reason':'clean_restore_waiting_for_owner','restore_id':state['id']})
            calls = []
            def invoke(command, **kwargs):
                calls.append([str(x) for x in command])
                self.assertTrue(hold.exists())
                if command[-1] == '--resume':
                    (atlas/'drain.json').unlink()
            with patch.multiple(clean, ROOT=root,OUT=root/'output',ATLAS=atlas,STATE=state_path,HOLD=hold,MANIFEST=manifest), patch.object(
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
