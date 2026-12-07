"""Check that the current manual runtime cannot silently use old friction."""

from pathlib import Path
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from participant.collection.physics_profile import CHECKPOINT_2, CHECKPOINT_3, friction_environment, verify_friction_log
from participant.ops import atlas_restore_practice as practice


def log_text(human):
    return (
        f'[Cloth/human friction] static=dynamic={human}, combine=min, 1 effective human collider bindings verified\n'
        '[Gripper/cloth friction] coefficient=0.5, combine=max, 8 effective finger collider bindings verified\n'
        '[Table/cloth friction] coefficient=0.5, combine=max, 4 table collider bindings verified\n'
    )


class PhysicsProfileTest(unittest.TestCase):
    def test_friction_evidence_is_bound_to_the_requested_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'simulator.log'
            path.write_text(log_text('0.35'))
            self.assertEqual(verify_friction_log(path, CHECKPOINT_2)['shirt_manikin_friction'], 0.35)
            with self.assertRaises(RuntimeError):
                verify_friction_log(path, CHECKPOINT_3)
            path.write_text(log_text('0.5'))
            result = verify_friction_log(path, CHECKPOINT_3)
        self.assertEqual(result['official_upstream_commit'], '2d949c3addc9c224342bf4b9cafbf164d4dcc4cb')
        self.assertEqual(result['cloth_self_friction'], 0.5)
        self.assertEqual(result['verified_bindings']['gripper_cloth'], {'coefficient': 0.5, 'combine': 'max', 'bindings': 8})

    def test_friction_rejects_bad_or_missing_bindings(self):
        expected = log_text('0.5')
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'simulator.log'
            for evidence in (expected.replace('combine=min', 'combine=max'),
                             expected.replace('8 effective finger', '0 effective finger'),
                             expected.splitlines()[0], log_text('0.35') + expected):
                path.write_text(evidence)
                with self.assertRaises(RuntimeError):
                    verify_friction_log(path, CHECKPOINT_3)

    def test_distinct_study_lanes_set_explicit_friction_and_copy_current_source(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, clear=False):
            root = Path(temp)
            material = Path('PhyRC_Sim/Env_Config/Garment/ZeroSceneFriction.py')
            official = practice.ROOT / 'src' / material
            for path in (root / 'cache', root / '.runtime/RCareWorld-2.0',
                         (root / '.runtime' / material).parent, (root / 'src' / material).parent):
                path.mkdir(parents=True)
            (root / '.runtime' / material).write_text('historical source')
            shutil.copy2(official, root / 'src' / material)
            for name in ('HumanClothFriction.py', 'GripperClothFriction.py', 'TableClothFriction.py'):
                shutil.copy2(official.parent / name, (root / '.runtime' / material).parent / name)
            with patch.object(practice, 'ROOT', root):
                practice.prepare('GPU-001', lane_name='legacy')
                self.assertEqual(os.environ['STRETCH4_HUMAN_CONTACT_FRICTION'], '0.35')
                legacy = root / '.runtime/study-lanes/legacy' / material
                self.assertEqual(legacy.read_text(), 'historical source')
                practice.prepare('GPU-001', lane_name='manual-current', physics_profile=CHECKPOINT_3)
                self.assertEqual({key: os.environ[key] for key in friction_environment(CHECKPOINT_3)},
                                 friction_environment(CHECKPOINT_3))
                current = root / '.runtime/study-lanes/manual-current' / material
                self.assertEqual(current.read_bytes(), official.read_bytes())
                self.assertEqual(legacy.read_text(), 'historical source')
                current.with_name('HumanClothFriction.py').write_text('stale source')
                with self.assertRaises(RuntimeError):
                    practice.prepare('GPU-001', lane_name='manual-current', physics_profile=CHECKPOINT_3)
