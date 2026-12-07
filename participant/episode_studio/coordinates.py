"""Operator map from the nominal scene frame and public robot measurements."""

from math import atan2, degrees, hypot

import numpy as np


# The authored seated manikin faces world -Y. A fresh reset may move and turn it.
OPERATOR_FRAME = {
    'kind': 'nominal_seated_manikin',
    'approximate': True,
    'origin_world_xy_m': [0.0, 0.45],
    'north_world_xy': [0.0, -1.0],
    'east_world_xy': [-1.0, 0.0],
    'heading_reference': 'north_clockwise',
}


def _pose(values, name):
    pose = np.asarray(values, dtype=float)
    if pose.shape != (7,) or not np.isfinite(pose).all():
        raise ValueError(f'{name} requires finite xyz and wxyz values')
    quaternion = pose[3:]
    scale = np.max(np.abs(quaternion))
    if scale < 1e-12:
        raise ValueError(f'{name} requires a nonzero quaternion')
    unit = quaternion / scale
    w, x, y, z = unit / np.linalg.norm(unit)
    rotation = np.array([
        [1 - 2 * (y*y + z*z), 2 * (x*y - z*w), 2 * (x*z + y*w)],
        [2 * (x*y + z*w), 1 - 2 * (x*x + z*z), 2 * (y*z - x*w)],
        [2 * (x*z - y*w), 2 * (y*z + x*w), 1 - 2 * (x*x + y*y)],
    ])
    return pose[:3], rotation


def _heading(axis, east, north):
    easting, northing = float(axis[:2] @ east), float(axis[:2] @ north)
    if hypot(easting, northing) < 1e-6:
        return None
    bearing = degrees(atan2(easting, northing)) % 360.0
    return bearing if bearing < 360.0 else 0.0


def robot_coordinates(base_pose, grasp_pose_base):
    """Map the measured base and grasp center to an operator's nominal front-up view."""
    base, base_rotation = _pose(base_pose, 'base_pose_world')
    grasp, grasp_rotation = _pose(grasp_pose_base, 'grasp_pose_base')
    wrist = base + base_rotation @ grasp
    if not np.isfinite(wrist).all():
        raise ValueError('Composed grasp center must be finite')

    origin = OPERATOR_FRAME['origin_world_xy_m']
    east = OPERATOR_FRAME['east_world_xy']
    north = OPERATOR_FRAME['north_world_xy']
    base_xy, wrist_xy = base[:2] - origin, wrist[:2] - origin
    # Base and grasp-center framing both use their respective local +X axes.
    wrist_axis = base_rotation @ grasp_rotation[:, 0]
    return {
        'east_m': float(base_xy @ east),
        'north_m': float(base_xy @ north),
        'heading_deg': _heading(base_rotation[:, 0], east, north),
        'wrist_east_m': float(wrist_xy @ east),
        'wrist_north_m': float(wrist_xy @ north),
        'wrist_height_m': float(wrist[2]),
        'wrist_heading_deg': _heading(wrist_axis, east, north),
        'wrist_elevation_deg': degrees(atan2(wrist_axis[2], hypot(*wrist_axis[:2]))),
    }
