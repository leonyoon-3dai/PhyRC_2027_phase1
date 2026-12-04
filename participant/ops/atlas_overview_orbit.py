"""Estimate a ground-plane orbit from the designated overview and robot localization."""

import numpy as np

from participant.collection.boundary import CONTRACT


OVERVIEW = next(camera for camera in CONTRACT['cameras'] if camera['id'] == 'overview')
OVERVIEW_INDEX = CONTRACT['competition_access']['allowed_cameras'].index('overview')
SIZE = 256
FLOOR_TOLERANCE_M = .008


def _poses(obs):
    poses = np.asarray(obs['base_pose_world'], dtype=float)
    if poses.shape != (2, 7) or not np.isfinite(poses).all():
        raise ValueError('Orbit geometry requires two finite public base poses')
    return poses


def _overview_samples(obs, focal):
    depth = np.asarray(obs['depth'], dtype=float)
    valid = np.asarray(obs['depth_valid'], dtype=bool)
    expected = (len(CONTRACT['competition_access']['allowed_cameras']), SIZE, SIZE, 1)
    if depth.shape != expected or valid.shape != expected:
        raise ValueError('Orbit geometry requires the public 256px overview depth and validity mask')
    u, v = np.meshgrid(np.arange(12, SIZE-12, 4), np.arange(204, SIZE-4, 4))
    z = depth[OVERVIEW_INDEX, v, u, 0]
    near, far = OVERVIEW['clip_m']
    keep = valid[OVERVIEW_INDEX, v, u, 0] & np.isfinite(z) & (z > near) & (z < far)
    u, v, z = u[keep], v[keep], z[keep]
    if len(z) < 120:
        raise ValueError('Too few valid lower-overview depths to estimate the floor')
    pixels = np.column_stack((u, v))
    rays = np.column_stack(((pixels-SIZE/2)/focal, np.ones(len(z))))
    return pixels, rays*z[:, None]


def _floor_orientation(normal, through):
    if normal @ through > 0:
        normal = -normal
    # The designated camera faces downward with near-ground pixels low in frame.
    if abs(normal[0]) > .15 or normal[1] >= -.5 or normal[2] >= -.1:
        return None
    return normal


def _floor_plane(pixels, points):
    rng = np.random.default_rng(0)
    best = np.zeros(len(points), dtype=bool)
    for _ in range(96):
        a, b, c = points[rng.choice(len(points), 3, replace=False)]
        normal = np.cross(b-a, c-a)
        length = np.linalg.norm(normal)
        if length < 1e-5:
            continue
        normal = _floor_orientation(normal/length, a)
        if normal is None:
            continue
        mask = abs((points-a) @ normal) <= FLOOR_TOLERANCE_M
        if mask.sum() > best.sum():
            best = mask
    count = int(best.sum())
    if count < max(120, .55*len(points)) or np.any(np.ptp(pixels[best], axis=0) < (110, 24)):
        raise ValueError('No single well-observed floor spans the lower overview')
    floor = points[best]
    mean = floor.mean(axis=0)
    normal = _floor_orientation(np.linalg.svd(floor-mean, full_matrices=False)[2][-1], mean)
    if normal is None:
        raise ValueError('The fitted floor disagrees with the downward-facing overview')
    offset = float(-normal @ mean)
    residual = float(np.sqrt(np.mean(((floor-mean) @ normal)**2)))
    if not .3 < offset < 5 or residual > FLOOR_TOLERANCE_M:
        raise ValueError('The fitted overview floor height or residual is implausible')
    return normal, offset, count, residual


def orbit_geometry(obs, base_pixels, wearer_pixel, *, rear_pixel=None):
    """Map visually marked floor points to world XY without a dynamic camera matrix.

    Pixels are ``[u, v]`` in the unscaled public overview. Mark the two chassis
    footprint centers in robot order and the wearer's ground projection.
    """
    focal = (SIZE/2) / np.tan(np.deg2rad(OVERVIEW['horizontal_fov_deg'])/2)
    base_pixels = np.asarray(base_pixels, dtype=float)
    wearer_pixel = np.asarray(wearer_pixel, dtype=float)
    if base_pixels.shape != (2, 2) or wearer_pixel.shape != (2,):
        raise ValueError('Mark two chassis footprints and one wearer ground center as overview pixel pairs')
    marks = np.vstack((base_pixels, wearer_pixel))
    if rear_pixel is not None:
        rear_pixel = np.asarray(rear_pixel, dtype=float)
        if rear_pixel.shape != (2,):
            raise ValueError('Mark the space behind the chair as one overview pixel pair')
        marks = np.vstack((marks,rear_pixel))
    if not np.isfinite(marks).all() or np.any((marks < 0) | (marks >= SIZE)):
        raise ValueError('Orbit marks must be inside the unscaled public overview')

    pixels, points = _overview_samples(obs, focal)
    normal, offset, count, residual = _floor_plane(pixels, points)
    rays = np.column_stack(((marks-SIZE/2)/focal, np.ones(len(marks))))
    angles = rays @ normal
    if np.any(angles >= -.08):
        raise ValueError('A marked point has no usable intersection with the floor')
    ground = rays * (-offset/angles)[:, None]
    right = np.array([1., 0., 0.]) - normal*normal[0]
    right /= np.linalg.norm(right)
    optical_xy = ground @ np.column_stack((right, np.cross(normal, right)))

    world_xy = _poses(obs)[:, :2]
    in_camera = optical_xy[1]-optical_xy[0]
    in_world = world_xy[1]-world_xy[0]
    camera_spacing = np.linalg.norm(in_camera)
    world_spacing = np.linalg.norm(in_world)
    if min(camera_spacing, world_spacing) < .2:
        raise ValueError('The marked chassis centers do not establish two distinct floor anchors')
    scale = float(world_spacing/camera_spacing)
    if not .82 <= scale <= 1.18:
        raise ValueError('The marked chassis spacing disagrees with public robot localization')
    yaw = np.arctan2(in_world[1], in_world[0])-np.arctan2(in_camera[1], in_camera[0])
    c, s = np.cos(yaw), np.sin(yaw)
    to_world = scale*np.array(((c, -s), (s, c)))
    center = world_xy[0] + to_world @ (optical_xy[2]-optical_xy[0])
    radii = np.linalg.norm(world_xy-center, axis=1)
    if np.any((radii < .12) | (radii > 2.5)):
        raise ValueError('The estimated wearer ground center is implausible relative to the robots')
    geometry = dict(center_world_xy=center.tolist(), overview_base_pixels=base_pixels.tolist(),
                    overview_wearer_pixel=wearer_pixel.tolist(), floor_inliers=count, floor_samples=len(points),
                    floor_residual_m=residual, base_alignment_scale=scale)
    if rear_pixel is not None:
        rear_ground = to_world @ (optical_xy[3]-optical_xy[2])
        if not .10 <= np.linalg.norm(rear_ground) <= 1.2:
            raise ValueError('The marked chair-back direction has implausible ground distance')
        geometry.update(rear_world_xy=(center+rear_ground).tolist(),overview_rear_pixel=rear_pixel.tolist())
    return geometry


def evaluate_orbit_motion(geometry, obs, robot, action):
    """Return the signed direction cosines of one permitted local base command."""
    rows = np.asarray(action, dtype=float)
    if (type(robot) is not int or robot not in (0, 1) or rows.shape != (2, 9)
            or not np.isfinite(rows).all() or np.any(rows[1-robot]) or np.any(rows[robot, 2:])
            or np.count_nonzero(rows[robot, :2]) != 1 or np.max(abs(rows)) > 1):
        raise ValueError('An orbit pulse requires exactly one working-base translation axis')
    projected = project_base_motion(geometry, obs, robot, rows[robot, :2])
    if projected['clockwise_projection'] <= .05 or projected['radial_projection'] < -1e-6:
        raise ValueError('The commanded direction is not clockwise with non-inward clearance')
    return projected


def project_base_motion(geometry, obs, robot, velocity):
    """Project a local planar velocity against the wearer radial and clockwise directions."""
    velocity = np.asarray(velocity, dtype=float)
    if type(robot) is not int or robot not in (0, 1) or velocity.shape != (2,) or not np.isfinite(velocity).all():
        raise ValueError('Planar motion needs two finite public velocity components')
    pose = _poses(obs)[robot]
    center = np.asarray(geometry['center_world_xy'], dtype=float)
    if center.shape != (2,) or not np.isfinite(center).all():
        raise ValueError('Orbit motion requires a finite public wearer-center estimate')
    radial = pose[:2]-center
    radius = float(np.linalg.norm(radial))
    norm = np.linalg.norm(pose[3:])
    if radius < .12 or norm < .001:
        raise ValueError('The current orbit radius or public robot orientation is unresolved')
    radial /= radius
    clockwise = np.array([radial[1], -radial[0]])
    w, x, y, z = pose[3:]/norm
    axes = np.array(((1-2*(y*y+z*z), 2*(x*y-w*z)), (2*(x*y+w*z), 1-2*(x*x+z*z))))
    motion = axes @ velocity
    length = np.linalg.norm(motion)
    if length <= 1e-7:
        raise ValueError('The requested orbit command has no measurable horizontal direction')
    direction = motion/length
    angular_projection = float(direction @ clockwise)
    radial_projection = float(direction @ radial)
    return dict(clockwise_projection=angular_projection, radial_projection=radial_projection,
                radius_m=radius, motion_world_xy=motion.tolist())


def matching_projected_plan(computed, archived):
    """Compare recorded plan geometry across hosts at floating-point precision."""
    if not isinstance(archived, dict) or computed.keys() != archived.keys():
        return False
    adjusted = dict(computed)
    for key in ('clockwise_projection', 'radial_projection', 'radius_m', 'steering_rad', 'bias_rad'):
        value = archived.get(key)
        if key in computed and type(value) in (float, int) and np.isclose(value, computed[key], rtol=0., atol=1e-12):
            adjusted[key] = value
    for key in ('tangent_world_xy', 'backward_world_xy', 'forward_world_xy'):
        value = archived.get(key)
        projected = computed.get(key)
        if (isinstance(value, list) and isinstance(projected, list) and len(value) == len(projected) == 2
                and all(type(item) in (float, int) for item in value)
                and np.allclose(value, projected, rtol=0., atol=1e-12)):
            adjusted[key] = value
    return adjusted == archived
