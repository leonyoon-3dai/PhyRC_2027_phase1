"""Operator map geometry using synthetic public observations only."""

from math import cos, radians, sin
import unittest

from participant.episode_studio.coordinates import OPERATOR_FRAME, robot_coordinates


IDENTITY_POSE = (0, 0, 0, 1, 0, 0, 0)


class TestEpisodeStudioCoordinates(unittest.TestCase):
    def test_nominal_wearer_facing_and_cardinal_headings(self):
        self.assertTrue(OPERATOR_FRAME['approximate'])
        self.assertEqual(OPERATOR_FRAME['origin_world_xy_m'], [0.0, 0.45])
        for yaw, heading in ((0, 270), (90, 180), (180, 90), (270, 0)):
            with self.subTest(world_yaw=yaw):
                half = radians(yaw / 2)
                base = (0, 0.45, 0, cos(half), 0, 0, sin(half))
                coordinates = robot_coordinates(base, IDENTITY_POSE)
                self.assertEqual(coordinates['east_m'], 0)
                self.assertEqual(coordinates['north_m'], 0)
                self.assertAlmostEqual(coordinates['heading_deg'], heading)
                self.assertAlmostEqual(coordinates['wrist_heading_deg'], heading)
                self.assertAlmostEqual(coordinates['wrist_elevation_deg'], 0)

    def test_composes_wrist_translation_and_full_rotation(self):
        base_half = radians(45)
        wrist_half = radians(15)
        base = (1, 2, 3, cos(base_half), 0, 0, sin(base_half))
        grasp = (0.3, 0.5, 0.7, cos(wrist_half), 0, sin(wrist_half), 0)
        coordinates = robot_coordinates(base, grasp)
        expected = {
            'east_m': -1.0,
            'north_m': -1.55,
            'heading_deg': 180.0,
            'wrist_east_m': -0.5,
            'wrist_north_m': -1.85,
            'wrist_height_m': 3.7,
            'wrist_heading_deg': 180.0,
            'wrist_elevation_deg': -30.0,
        }
        self.assertEqual(coordinates.keys(), expected.keys())
        for key, value in expected.items():
            self.assertAlmostEqual(coordinates[key], value)

    def test_vertical_axes_and_noncommuting_rotations(self):
        half = radians(45)
        tilted_base = (0, 0, 0, cos(half), 0, sin(half), 0)
        grasp = (0, 0, 0, cos(half), 0, 0, sin(half))
        horizontal_wrist = robot_coordinates(tilted_base, grasp)
        self.assertIsNone(horizontal_wrist['heading_deg'])
        self.assertAlmostEqual(horizontal_wrist['wrist_heading_deg'], 180)
        self.assertAlmostEqual(horizontal_wrist['wrist_elevation_deg'], 0)

        vertical_wrist = robot_coordinates(IDENTITY_POSE, tilted_base)
        self.assertIsNone(vertical_wrist['wrist_heading_deg'])
        self.assertAlmostEqual(vertical_wrist['wrist_elevation_deg'], -90)

    def test_normalizes_quaternions_and_rejects_invalid_observations(self):
        scaled_identity = (0, 0, 0, -2, 0, 0, 0)
        self.assertEqual(robot_coordinates(scaled_identity, scaled_identity),
                         robot_coordinates(IDENTITY_POSE, IDENTITY_POSE))
        for pose in ((0, 0, 0), (0, 0, 0, 0, 0, 0, 0), (float('nan'), 0, 0, 1, 0, 0, 0)):
            with self.subTest(pose=pose):
                with self.assertRaises(ValueError):
                    robot_coordinates(pose, IDENTITY_POSE)
                with self.assertRaises(ValueError):
                    robot_coordinates(IDENTITY_POSE, pose)
