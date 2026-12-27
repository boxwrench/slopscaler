import unittest

import cv2
import numpy as np

from slopscaler.camera import Camera, flow, punch_in
from slopscaler.depth import analyze
from slopscaler.objects import summarize_objects
from slopscaler.tracking import Tracker, fuse

cv2.setNumThreads(1)


class TrackingTest(unittest.TestCase):
    def test_close_up_person_box_keeps_face_and_box_together(self):
        face = {"data": {"box": [.34, .32, .73, .87]}}
        landmark = {"face": face, "pose": None}
        box = {"box": [.03, .04, .98, .99], "score": .93}
        result = fuse([landmark], [box])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["box_source"], "detector")
        self.assertIs(result[0]["face"], face)

    def test_crossing_and_reacquisition(self):
        tracker = Tracker()
        for i, centers in enumerate(((.23, .77), (.32, .68), (.40, .59), (.51, None), (.61, .39), (.72, .28))):
            rgb = np.full((180, 240, 3), 95, dtype=np.uint8)
            detections = []
            for x, color in zip(centers, ((230, 50, 15), (25, 100, 235))):
                if x is None:
                    continue
                left, right = x - .055, x + .055
                rgb[64:80, int(240 * left):int(240 * right)] = color
                detections.append({"box": [left, .12, right, .85], "box_source": "detector",
                                   "pose": None, "face": None, "score": .9})
            result = tracker.update(detections[::-1] if i % 2 else detections, rgb, i * .1, False)
            self.assertEqual(set(result), {1} if centers[1] is None else {1, 2})
            for j, x in enumerate(centers, 1):
                if x is not None:
                    self.assertAlmostEqual(result[j]["box"][0], x - .055)


class CameraTest(unittest.TestCase):
    def test_background_scale_center_and_cut_reset(self):
        rng = np.random.default_rng(7)
        gray = rng.integers(0, 256, (250, 320), dtype=np.uint8)
        gray = cv2.GaussianBlur(gray, (5, 5), 0)
        mask = np.full_like(gray, 255)
        mask[55:200, 90:230] = 0
        center = (160., 125.)
        warp = cv2.getRotationMatrix2D(center, -2, 1.05)
        warp[:, 2] += [6, -4]
        target = cv2.warpAffine(gray, warp, (320, 250))
        target[mask == 0] = 0
        first, second = (gray, mask, 1), (target, mask, 1)
        step = flow(first, second)
        self.assertIsNotNone(step)
        camera = Camera()
        camera.update(first, None, False, 0)
        measured = camera.update(second, step, False, .1)
        self.assertAlmostEqual(measured["pan_x"], 6, delta=.5)
        self.assertAlmostEqual(measured["pan_y"], -4, delta=.5)
        self.assertAlmostEqual(measured["zoom"], 1.05, delta=.005)
        self.assertAlmostEqual(measured["roll"], 2, delta=.25)
        self.assertFalse(punch_in(step))
        self.assertTrue(punch_in((np.diag([1.2, 1.2, 1.]), 30)))
        self.assertEqual(camera.update(second, step, True, .2)["zoom"], 1)


class EvidenceTest(unittest.TestCase):
    def test_depth_visibility_and_floor_candidate(self):
        inverse = np.broadcast_to(np.linspace(0, 1, 160)[:, None], (160, 200))
        joints = [[0, 0, 0] for _ in range(33)]
        for i, center in {11: (.44, .30), 12: (.56, .30), 23: (.45, .60), 24: (.55, .60),
                          15: (.64, .70), 19: (.67, .71), 28: (.55, .82)}.items():
            joints[i] = [*center, .95]
        tracked = {"p1": {"pose": {"joints": joints}, "box": [.36, .20, .65, .86], "box_source": "pose"}}
        result = analyze(inverse, tracked, np.full((160, 200), 255, dtype=np.uint8), 0, 0.)
        self.assertEqual(result["people"]["p1"]["hands"]["left"]["relation"], "in_front")
        self.assertNotIn("right", result["people"]["p1"]["hands"])
        self.assertEqual(result["near_to_far"], ["p1"])
        self.assertAlmostEqual(result["ground_candidate"]["down_image"], 1., delta=.02)

    def test_persistent_objects_use_display_time_and_location(self):
        left = {"box": [0, 0, .2, .2], "label": "chair", "score": .8}
        right = {"box": [.6, .6, .9, .9], "label": "chair", "score": .8}
        frames = [{"t": 0, "dt": .1, "objects": [left, right]},
                  {"t": .1, "dt": .4, "objects": [left]},
                  {"t": .5, "dt": .4, "objects": [right]}]
        objects = summarize_objects(frames, 0, len(frames))
        self.assertEqual(len(objects), 1)
        self.assertEqual(objects[0]["box"], left["box"])
        self.assertAlmostEqual(objects[0]["coverage"], .5556)


if __name__ == "__main__":
    unittest.main()
