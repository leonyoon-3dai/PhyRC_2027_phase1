"""Bind a reviewed approach trial to the 95 cold-restored public observation."""

import json

import numpy as np

from participant.collection.checkpoint import sha256
from participant.ops import atlas_restore_practice as practice


RUN = 'atlas-demo0095-a01'
SOURCE = 'atlas-demo0091-a01'
SCHEMA = 'phyrc.atlas.verified-approach.v1'
EVIDENCE = 'atlas-branches/continuity/evidence-0095-a01'
PANELS = ('000000.jpg', '000002.jpg', '000004.jpg')
RESET = 'after_settle.npz'


def load(folder, report, obs, candidate, steps):
    if folder.name != RUN or report.get('acknowledged_steps') != 0 or steps != 2:
        raise ValueError('Verified approach is limited to 95 at its initial two-transition pulse')
    directory = practice.OUT / EVIDENCE
    try:
        manifest = practice.read(directory / 'manifest.json')
        if (manifest['schema'] != SCHEMA or manifest['run_id'] != RUN or manifest['source_run'] != SOURCE
                or manifest['source_slot_sha256'] != report['source_slot_sha256']
                or report['checkpoint_step'] != 4 or manifest['active_steps'] != steps or manifest['settle_steps'] != 2
                or set(manifest['files']) != set((*PANELS, RESET))
                or any((directory / name).resolve() != directory / name
                       or sha256(directory / name) != digest for name, digest in manifest['files'].items())):
            raise ValueError('Verified approach source or camera evidence differs')
        tested = np.asarray(manifest['tested_command'], dtype=np.float32)
        if (tested.shape != (2, 9) or not np.allclose(tested, candidate, rtol=0, atol=.00005)
                or np.any(tested[0, 2:]) or np.any(tested[1])
                or not -10 < float(manifest['radial_change_mm']) < -.15
                or not str(manifest['review_evidence']).strip()):
            raise ValueError('Verified approach does not match the bounded forward pulse')
        with np.load(directory / RESET, allow_pickle=False) as reference:
            pose_change = practice.pose_change(reference, obs)
            rgb_delta = np.abs(reference['rgb'].astype(np.int16)-np.asarray(obs['rgb'],dtype=np.int16))
    except (KeyError, TypeError, OSError, json.JSONDecodeError) as exc:
        raise ValueError('Verified approach is missing its signed source or visual evidence') from exc

    position_mm = 1000 * max(pose_change['base_pose_world_translation_m']
                             + pose_change['grasp_pose_base_translation_m'])
    rotation_deg = max(pose_change['base_pose_world_rotation_deg']
                       + pose_change['grasp_pose_base_rotation_deg'])
    camera_delta = rgb_delta.mean(axis=(1, 2, 3))
    if (not pose_change['grip_intent_matches'] or position_mm > .75 or rotation_deg > .08
            or float(camera_delta.max()) > 3):
        raise ValueError('Current views and restored pose differ from the tested approach')
    proof = dict(step=0, command=tested.tolist(), source_slot_sha256=manifest['source_slot_sha256'],
                 evidence_manifest_sha256=sha256(directory / 'manifest.json'),
                 trial_radial_change_mm=manifest['radial_change_mm'], max_pose_delta_mm=round(position_mm, 4),
                 max_rotation_delta_deg=round(rotation_deg, 4), camera_mean_rgb_delta=camera_delta.round(3).tolist(),
                 review_evidence=manifest['review_evidence'], images=list(PANELS))
    return tested, proof, [directory / name for name in PANELS]
