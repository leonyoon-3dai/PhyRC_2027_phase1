"""Pinned official friction settings and verification of the simulator's bindings."""

import hashlib
from pathlib import Path
import re


CHECKPOINT_2 = 'checkpoint-2'
CHECKPOINT_3 = 'checkpoint-3'
_PROFILES = {
    CHECKPOINT_2: ('9afd513e926a82f1866a4b870135e33faba1358e', 0.35),
    CHECKPOINT_3: ('2d949c3addc9c224342bf4b9cafbf164d4dcc4cb', 0.5),
}
_CHECKPOINT_3_MATERIAL_SHA256 = {
    'ZeroSceneFriction.py': 'f148929898679b8984fcffe4a6cd7a6686d848e6c673d451f550e907b6056258',
    'HumanClothFriction.py': 'cbbdb0db381ed0b02277947c999a296d99852268ee1c9cd9422fc8d5d984a3fd',
    'GripperClothFriction.py': 'bbe76370b77ae9ac71f5792ed4d2899a03fc929c2397b9ac0c79e588d9a1d786',
    'TableClothFriction.py': '7629060b6106d5c42e1c40b3a03c22d9f9ed93559bc66d5c7c2404e28f051a91',
}


def _settings(profile):
    try:
        return _PROFILES[profile]
    except KeyError as exc:
        raise ValueError(f'Unknown official physics profile: {profile}') from exc


def friction_environment(profile):
    """Set all three contact coefficients for a dedicated simulation process."""
    _, human = _settings(profile)
    return {
        'STRETCH4_HUMAN_CONTACT_FRICTION': f'{human:g}',
        'STRETCH4_GRIPPER_CONTACT_FRICTION': '0.5',
        'STRETCH4_TABLE_CONTACT_FRICTION': '0.5',
    }


def verify_checkpoint3_material_sources(simulator_root):
    """Check the four friction modules in the simulator tree against the official commit."""
    material_dir = Path(simulator_root) / 'Env_Config/Garment'
    for name, expected in _CHECKPOINT_3_MATERIAL_SHA256.items():
        source = material_dir / name
        if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != expected:
            raise RuntimeError(f'Checkpoint-3 friction source differs from the official commit: {source}')


def verify_friction_log(log_path, profile):
    """Require live positive bindings with the official coefficients and combine modes."""
    revision, human = _settings(profile)
    log = Path(log_path).read_text(encoding='utf-8', errors='replace')
    contacts = (
        ('shirt_manikin', 'Cloth/human', 'static=dynamic', 'min', 'human', human),
        ('gripper_cloth', 'Gripper/cloth', 'coefficient', 'max', 'finger', 0.5),
        ('table_cloth', 'Table/cloth', 'coefficient', 'max', 'table', 0.5),
    )
    verified = {}
    for name, label, field, combine, collider, expected in contacts:
        pattern = (rf'^\[{label} friction\] {field}=(\d+(?:\.\d+)?), combine=(\w+), '
                   rf'(\d+) (?:effective )?{collider} collider bindings verified\s*$')
        rows = re.findall(pattern, log, flags=re.MULTILINE)
        if not rows or any(float(value) != expected or mode != combine or int(count) <= 0
                           for value, mode, count in rows):
            raise RuntimeError(f'{profile} {label} friction bindings were not verified')
        verified[name] = {'coefficient': expected, 'combine': combine, 'bindings': int(rows[-1][2])}
    return {'profile': profile, 'official_upstream_commit': revision,
            'shirt_manikin_friction': human, 'cloth_self_friction': human,
            'verified_bindings': verified}
