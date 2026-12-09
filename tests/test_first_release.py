"""Offline integration with actual DatasetWriter and scorer. No Isaac or Hub calls."""
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from participant.first_submission import release, stage, train
from src.PhyRC_Sim.Policy.evaluation import RATE_RULE, evaluate_submissions
from test_first_stage import FakeHub, plan


def score_fixture(receipt):
    # A synthetic pickup earns five raw points but has zero speed without contact.
    b = dict(left=False, right=False)
    sample = dict(first_contact_time_s=None, rate_rule=RATE_RULE, gripper_holding=[True, False],
                  gripper_lifted=[True, False], garment_lifted_clear=True, dressing_complete=False,
                  wrist_in_sleeve=b, garment_beyond_shoulder=b, arm_coverage=dict(left=0., right=0.),
                  upper_arm_coverage=dict(left=0., right=0.), upper_arm_sleeve_covered=b,
                  hand_out_of_sleeve=b, neck_out=False, neck_passed=False, front_facing=False)
    rows = [dict(sample, time_s=i / 20) for i in range(62)]
    scores = evaluate_submissions(dict(schema_version='phase1-measurements-v7', submissions=[
        dict(submission_id='policy', episodes=[dict(seed=42, samples=rows)])]))
    scores['run_metadata'] = dict(mode='policy', profile='actor_rgbd', zero_policy=False,
                                  policy_sha256=receipt['policy_sha256'],
                                  checkpoint_sha256=receipt['checkpoint_sha256'])
    return scores


def test_pack_and_local_gate(tmp_path, plan, monkeypatch):
    root, out = tmp_path / 'data', tmp_path / 'out'
    stage.stage(root, api=FakeHub(tmp_path, plan))
    train.main(['--root', str(root), '--out', str(out), '--device', 'cpu', '--epochs', '1'])
    receipt = release.pack(root, out)
    print('CPU fixture probe', receipt['probe'])
    assert receipt['probe']['calls'] == 100
    candidate = out / 'candidate/candidate.zip'
    with ZipFile(candidate) as z:
        assert z.namelist() == ['policy.py', 'checkpoint.pt']
    assert not list(out.rglob('submission.zip'))
    scores = score_fixture(receipt)
    scores['run_metadata']['checkpoint_sha256'] = '0' * 64
    with pytest.raises(ValueError, match='another policy'):
        release.summarize(scores, receipt, [42])
    with pytest.raises(ValueError, match='all local seeds'):
        release.summarize(score_fixture(receipt), receipt, [42, 43])
    # Mock the external container only, keeping packaging, result paths, parser
    # and the actual official score computation. No real score is claimed.
    official = tmp_path / 'official'
    monkeypatch.setattr(release, 'git', lambda _, cmd, *args:
                        plan['profile']['official_upstream_commit'] if cmd == 'rev-parse' else '')
    monkeypatch.setenv('STRETCH4_RANDOMIZE', '0')
    monkeypatch.setenv('PHYRC_IMAGE', 'wrong-image')

    def run(command, *, cwd, env, **kwargs):
        assert cwd == official and 'STRETCH4_RANDOMIZE' not in env and 'PHYRC_IMAGE' not in env
        for flag in ('--checkpoint', '--policy'):
            assert (cwd / Path(command[command.index(flag)+1]).relative_to('/project')).is_file()
        target = cwd / command[-1].lstrip('/') / 'summary_fixture'
        target.mkdir(parents=True)
        (target / 'scores.json').write_text(json.dumps(score_fixture(receipt)))

    monkeypatch.setattr(release.subprocess, 'run', run)
    release.evaluate(out, official, [42], 1)
    assert not list(out.rglob('submission.zip'))
    result = release.evaluate(out, official, [42], 900)
    assert result['mean_raw_points'] == 5 and result['points_per_s'] == 0
    assert result['success_count'] == 0
    assert '5.00/50' in next(out.glob('bc_900s_*/review.md')).read_text()
    assert next(out.rglob('submission.zip')).read_bytes() == candidate.read_bytes()
    candidate.write_bytes(b'changed')
    with pytest.raises(ValueError, match='changed'):
        release.evaluate(out, official, [42], 900)
    (out / 'model.pt').write_bytes(b'different weights')
    with pytest.raises(ValueError, match='checkpoint differs'):
        release.verify_training(root, out)


def test_pack_rejects_unapproved_data(tmp_path):
    (tmp_path / 'index.json').write_text('{"schema": "fixture"}')
    with pytest.raises(ValueError, match='profile'):
        release.verify_training(tmp_path, tmp_path)
