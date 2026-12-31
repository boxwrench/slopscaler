import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from slopscaler import acting, feedback, movie

LIFT = {"A": [{"t": 0., "box": [.1, .3, .2, .9], "pose": "run", "faces": "right", "legs": True}, {"t": .8, "box": [.4, .3, .5, .9], "pose": "run", "faces": "right", "legs": True},
              {"t": 1.6, "box": [.3, .1, .8, .4], "pose": "lifted", "faces": "right", "legs": True}],
        "B": [{"t": .8, "box": [.6, .3, .7, 1.], "pose": "stand", "faces": "left", "legs": True}, {"t": 1.6, "box": [.5, .5, .6, 1.], "pose": "lifting", "faces": "left", "legs": False}]}


class ActingTest(unittest.TestCase):
    def test_only_action_asks_for_the_closer_look(self):
        self.assertTrue(acting.called_for("the girl runs to him and he lifts her up"))
        self.assertTrue(acting.called_for("", "Two brothers fight over a drum kit"))
        self.assertFalse(acting.called_for("A man tells his wife a sad story at a table", None))
        self.assertTrue(acting.lively(LIFT))
        self.assertFalse(acting.lively({"A": [dict(LIFT["A"][0], pose="stand", t=t) for t in (0, 1, 2)]}))

    def test_moments_leave_no_long_gap(self):
        for start, end in ((0, 12.6), (3, 3.7), (5, 9)):
            times, step = acting.moments(start, end)
            self.assertEqual(len(times) % 4, 0)
            self.assertTrue(start < times[0] and times[-1] < end and step <= .8)

    def test_a_beat_that_makes_no_sense_is_dropped(self):
        good = {"who": "A", "box": [.1, .1, .3, .9], "pose": "float", "faces": "up"}
        self.assertEqual(acting.beat(good, 1, "AB")[1]["pose"], "stand")
        for bad in ({**good, "who": "Z"}, {**good, "box": [.1, .1, .3]}, {**good, "box": "x"}, {**good, "box": [.5, .1, .3, .9]}, {}):
            self.assertIsNone(acting.beat(bad, 1, "AB"))

    def test_she_crosses_the_picture_and_leaves_the_floor(self):
        keys = acting.perform(LIFT, 0, 2, 1.8)
        neck = lambda k: (sum(k["joints"][i][0] for i in (11, 12)) / 2, sum(k["joints"][i][1] for i in (11, 12)) / 2)
        hips = lambda k: (sum(k["joints"][i][0] for i in (23, 24)) / 2, sum(k["joints"][i][1] for i in (23, 24)) / 2)
        first, last = keys["A"][0], keys["A"][-1]
        self.assertGreater(neck(last)[0] - neck(first)[0], .3)
        self.assertGreater(hips(first)[1] - neck(first)[1], .1)                      # upright
        self.assertLess(abs(hips(last)[1] - neck(last)[1]), .05)                      # flat
        self.assertLess(neck(last)[1], neck(keys["B"][-1])[1])                        # above him
        self.assertLess(max(last["joints"][i][1] for i in (27, 28)), .6)              # her feet are off the floor
        self.assertLess(keys["B"][-1]["joints"][15][1], neck(keys["B"][-1])[1])       # his hands are up
        steps = [abs(neck(b)[0] - neck(a)[0]) for a, b in zip(keys["A"], keys["A"][1:])]
        self.assertLess(max(steps), .08)                                              # nobody jumps across the picture in one frame

    def test_every_pose_can_be_drawn_facing_any_way(self):
        for pose in acting.POSES:
            for faces in ("left", "right", "viewer", "away"):
                self.assertTrue({0, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28} <= set(acting.figure(pose, .3, faces)))

    def test_people_who_are_gone_are_not_drawn(self):
        beats = [dict(LIFT["A"][0], t=t) for t in (0, .8, 6., 6.8)]
        times = [k["t"] for k in acting.perform({"A": beats}, 0, 10, 1.8)["A"]]
        self.assertFalse([t for t in times if 1.5 < t < 5.5 or t > 8.5])

    def test_the_action_replaces_the_tracked_people(self):
        still = lambda who, box: {"who": who, "keys": [{"t": 0, "box": box, "z": 1.6}], "tall": .5}
        shot = {"start": 0, "end": 2, "wide": True, "people": [still("A", [.1, .1, .2, .9]), still(None, [.12, .3, .2, .9]), still("C", [.9, .2, 1, 1])]}
        acting.cast_shot(shot, LIFT, 1.8)
        self.assertEqual([p["who"] for p in shot["people"]], ["C", "B", "A"])
        self.assertGreater(shot["people"][-1]["keys"][0]["z"], shot["people"][0]["keys"][0]["z"])
        self.assertTrue(shot["people"][-1]["beats"])

    def test_following_reads_every_board_and_survives_a_missing_answer(self):
        texts = iter(['{"still": 1, "who": "A", "box": [0.1,0.2,0.3,0.9], "pose": "run", "faces": "right", "legs": true}\n{"still": 9, "who": "A", "box": [0,0,1,1]}', ""])
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(movie, "grab", lambda c, t, target, **_: target), \
                mock.patch.object(movie, "sheet", lambda tiles, target, columns: target), mock.patch.object(movie, "noted", lambda *a: next(texts)):
            found = acting.follow("clip", {2: (0, 6)}, {"A": "x"}, "idea", SimpleNamespace(together=1), Path(folder), 1.8)
        self.assertEqual([b["pose"] for b in found[2]["A"]], ["run"])


class ActionChangeTest(unittest.TestCase):
    def setUp(self):
        keys = [{"t": t / 10, "box": [.1, .2, .3, .9]} for t in range(41)]
        self.film = {"duration": 4, "shots": [{"start": 0, "end": 4, "wide": True, "set": "S1", "effects": [], "people": [{"who": "A", "keys": keys, "legs": True}]}]}

    def test_action_words_become_a_new_look_or_a_move(self):
        found = feedback.understand('AGAIN: 1 | she runs and he lifts her\nAGAIN: 7 | no\nMOVE: 1 | {"t": 1.5, "who": "A", "box": [0.4,0.1,0.6,0.8], "pose": "jump", "faces": "left", "legs": true}\n'
                                    'MOVE: 1 | {"t": 99, "who": "A", "box": [0,0,1,1]}', self.film, ["A"], ["S1"])
        self.assertEqual(found["again"], {1: "she runs and he lifts her"})
        self.assertEqual([b["pose"] for b in found["move"][1]["A"]], ["jump"])

    def test_a_move_changes_its_moments_and_leaves_the_rest(self):
        shot = self.film["shots"][0]
        people = feedback.directed(shot, {"A": [{"t": 2., "box": [.5, .1, .7, .8], "pose": "jump", "faces": "right", "legs": True}]})
        self.assertEqual(movie.moves(people["A"]), ["stand", "jump", "stand"])

    def test_sticks_in_the_hands_do_not_float_as_well(self):
        shots = lambda pose, name: [{"thing": {"name": name}, "people": [{"keys": [{"act": {"pose": pose}}]}]}]
        for pose, name, gone in (("drum", "drumstick", True), ("stand", "drumstick", False), ("drum", "bottle", False)):
            some = shots(pose, name)
            self.assertEqual(acting.loose_sticks(some), gone)
            self.assertEqual(some[0]["thing"] is None, gone)


if __name__ == "__main__":
    unittest.main()
