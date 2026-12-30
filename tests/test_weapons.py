import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from slopscaler import acting, feedback, movie, weapons


def beat(t, pose="stand", holds=(), box=(.1, .1, .3, .9)):
    return {"t": t, "box": list(box), "pose": pose, "faces": "viewer", "legs": True, "holds": list(holds)}


class WeaponsTest(unittest.TestCase):
    def test_words_become_things(self):
        self.assertEqual(weapons.kinds("revolver, coiled whip"), ["gun", "whip"])
        self.assertEqual(weapons.kinds("a long curved sword"), ["blade"])
        self.assertEqual(weapons.kinds("hunting rifle (gun)"), ["rifle"])
        for nothing in ("", None, 3, "a cup of tea", "begun"):
            self.assertEqual(weapons.kinds(nothing), [])

    def test_a_shot_is_heard_but_steady_noise_is_not(self):
        rng = np.random.default_rng(1)
        sound = rng.normal(0, .02, 80000).astype(np.float32)
        self.assertEqual(weapons.sudden(sound, 8000), [])
        sound[40000:42000] *= 15
        self.assertEqual(weapons.sudden(sound, 8000), [5.0])
        self.assertEqual(weapons.sudden(sound[:100], 8000), [])

    def test_moments_cover_every_shot_and_the_noise(self):
        shots = [{"start": 0, "end": 4}, {"start": 4, "end": 5}, {"start": 5, "end": 16}]
        times = weapons.times(shots, [0, 1, 2], [12.5])
        self.assertIn(12.56, times)
        self.assertEqual(times, sorted(times))
        for s in shots:
            self.assertTrue(any(s["start"] <= t < s["end"] for t in times))
        many = [{"start": i, "end": i + 1} for i in range(50)]
        self.assertLessEqual(len(weapons.times(many, list(range(0, 50, 5)), [])), 24)

    def test_a_sword_stays_in_the_hand_and_the_gun_goes_off_with_the_sound(self):
        shots = [{"start": 0, "end": 3}, {"start": 3, "end": 6}]
        found = {0: {"B": [beat(.4, "swing", ["blade"]), beat(1.2, "swing"), beat(2., "swing", ["blade"])]},
                 1: {"A": [beat(3.4, holds=["whip", "gun"]), beat(4.2), beat(5., holds=["gun"])], "B": [beat(3.4, "swing"), beat(4.2, "fall")]}}
        weapons.arm(found, shots, [{"t": 4.3, "by": "A", "hit": None}])
        self.assertTrue(all(b["holds"] == ["blade"] for b in found[0]["B"]))
        self.assertEqual(found[1]["B"][0]["holds"], ["blade"])                       # known from the other shot
        a = found[1]["A"]
        self.assertEqual([b["t"] for b in a], sorted(b["t"] for b in a))
        self.assertTrue([b for b in a if b["pose"] == "aim" and b.get("fired") == 4.3 and b["holds"][0] == "gun"])
        self.assertFalse(any("fired" in b for b in found[1]["B"]))

    def test_nobody_fires_without_a_gun(self):
        found = weapons.arm({0: {"A": [beat(1, "hit"), beat(2)]}}, [{"start": 0, "end": 3}], [{"t": 1.5, "by": None, "hit": None}])
        self.assertEqual([b["pose"] for b in found[0]["A"]], ["hit", "stand"])

    def test_a_shout_is_no_shot_and_the_one_who_is_hit_doubles_up(self):
        shots, people = [{"start": 0, "end": 4}], lambda: {0: {"A": [beat(1, holds=["gun"]), beat(3, holds=["gun"])], "B": [beat(1, "sit"), beat(3, "sit")]}}
        self.assertFalse(any("fired" in b or b["pose"] == "aim" for b in weapons.arm(people(), shots)[0]["A"]))
        found = weapons.arm(people(), shots, [{"t": 2., "by": "A", "hit": "B"}])[0]
        self.assertEqual([b["pose"] for b in found["B"]], ["sit", "hurt"])
        self.assertTrue(any(b.get("fired") == 2. for b in found["A"]))
        self.assertTrue(weapons.shot_with_a_gun("", "she shoots him"))
        self.assertFalse(weapons.shot_with_a_gun("they shout", None))

    def test_only_what_the_look_confirms_is_a_gunshot(self):
        class Judge:
            def look(self, image, prompt):
                return "FIRED: yes | A | B" if "at 5.0 s" in prompt else "FIRED: no | none | none"
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(weapons, "bangs", return_value=[2., 5.]), mock.patch.object(movie, "grab"), mock.patch.object(movie, "sheet"):
            self.assertEqual(weapons.fired("x", Judge(), Path(folder), 1, {"A": "", "B": ""}, heard=[(2., "hey"), (4.9, "no")]), [{"t": 5., "by": "A", "hit": "B"}])

    def test_boxes_measured_on_the_whole_sheet_are_blown_up(self):
        beats = [beat(1, box=(.5, .1, .74, .5)), beat(2, box=(.5, .1, .76, .5))]
        self.assertEqual(acting.unsheeted(beats, [[0, .2, .5, 1]])[0]["box"], [0, .2, .48, 1])
        self.assertEqual(acting.unsheeted([beat(1)], [[.1, .1, .3, .9]])[0]["box"], [.1, .1, .3, .9])
        self.assertEqual(acting.unsheeted([beat(1)], [])[0]["box"], [.1, .1, .3, .9])

    def test_raised_hands_are_played_wide_and_close(self):
        beats = lambda: [{**beat(t, "sit"), "up": True} for t in (.4, 1.2, 2.)]
        shot = {"start": 0, "end": 2.4, "people": [{"who": "B", "keys": [{"t": 1, "box": [.1, .1, .3, .9]}], "tall": .8}]}
        self.assertTrue(acting.lively({"B": beats()}))
        key = acting.cast_shot(shot, {"B": beats()}, 1)["people"][0]["keys"][20]
        self.assertLess(key["joints"][15][1], key["joints"][11][1])
        close = {"people": [{"who": "B", "keys": [{"t": 1}]}]}
        self.assertEqual(acting.hands(close, {"B": beats()}), ["B"])
        self.assertEqual(close["people"][0]["keys"][0]["busy"], "up")
        acting.perform({"A": [beat(.4, "lifting")], "B": [beat(.4, "carried")]}, 0, 1, 1)   # one above the other still works

    def test_two_that_pass_are_compared(self):
        class Judge:
            def look(self, image, prompt):
                return "SHOTS: Q" if "SHOTS" in prompt else "FIRED: yes | A | B"
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(weapons, "bangs", return_value=[2., 5.]), mock.patch.object(movie, "grab"), mock.patch.object(movie, "sheet"):
            self.assertEqual([f["t"] for f in weapons.fired("x", Judge(), Path(folder), 1, {"A": "", "B": ""})], [5.])

    def test_each_still_in_its_own_quarter_means_the_whole_sheet(self):
        rows = [{"still": n + 1, "box": [.1 + .5 * (n % 2), .5 * (n // 2), .5 + .5 * (n % 2), .5 + .5 * (n // 2)]} for n in range(4)]
        self.assertEqual([[round(v, 2) for v in r["box"]] for r in acting.own_quarter(rows)], [[.2, 0, 1, 1]] * 4)
        still = [{"still": n + 1, "box": [.1, 0, .5, .5]} for n in range(4)]
        self.assertEqual(acting.own_quarter(still), still)
        self.assertEqual(acting.own_quarter([{"box": 3}]), [{"box": 3}])

    def test_a_close_look_beats_a_glance(self):
        person = lambda who, box, **more: {"who": who, "keys": [{"box": box}], "tall": .5, **more}
        shots = [{"people": [person(None, [.7, 0, 1, .7], double="B"), person("B", [.1, .2, .4, .6], sure=True), person("A", [.7, 0, 1, .9], sure=True), person(None, [0, 0, 1, 1], double="A")]}]
        movie.undoubled(shots)
        self.assertEqual([(p["who"], p["keys"][0]["box"][0]) for p in shots[0]["people"]], [("B", .7)])

    def test_who_has_no_face_stands_beside_the_one_who_has(self):
        look = lambda who, box, head=True: {"who": who, "box": box, "pose": "sit", "faces": "left", "glasses": None, "legs": False, "head": head}
        shots = [{"start": 0, "end": 2, "wide": False, "people": [{"tall": .2, "keys": [{"t": 1, "box": [.1, .2, .3, .4]}]}]}]
        seen = {0: [(1, [look("Mr Green", [0, .18, .8, 1]), look("Mr Red in red", [.7, .1, 1, 1]), look("Mr Grey", [0, .6, .3, 1], False), look("a stranger", [.4, 0, .6, .5])])]}
        movie.beside(shots, seen, ["Mr Green", "Mr Red", "Mr Grey"], "ABC")
        self.assertEqual([(p["who"], bool(p.get("body"))) for p in shots[0]["people"]], [("A", False), ("B", True)])
        self.assertEqual(shots[0]["people"][1]["keys"][0]["z"], 14)
        box = shots[0]["people"][1]["keys"][0]["box"]
        self.assertGreater((box[0] + box[2]) / 2 - .2, .4)   # the head beside does not cover the face that is followed

    def test_nobody_is_in_a_shot_twice(self):
        person = lambda who, n: {"who": who, "keys": [{"box": [0, 0, 1, 1]}] * n, "tall": .5}
        shots = [{"people": [person("A", 9), person("A", 3), person(None, 3), {"keys": [{"box": [0, 0, 1, 1]}], "tall": .4}]}]
        movie.only_once(shots[0]["people"])
        self.assertEqual(movie.undoubled(shots), ["shot 1: A was there twice"])
        self.assertEqual([p.get("who") for p in shots[0]["people"]], ["A", None, None])

    def test_who_is_tall_in_the_picture_does_not_lie(self):
        row = {"who": "B", "box": [.7, .39, .8, .99], "pose": "lie"}
        self.assertEqual(acting.beat(row, 1, "AB", 1.78)[1]["pose"], "stand")
        self.assertEqual(acting.beat({**row, "box": [.55, .65, .72, .77]}, 1, "AB", 1.78)[1]["pose"], "lie")

    def test_who_fell_stays_and_the_shot_is_kept(self):
        beats = [beat(.4), {**beat(1.2, "aim", ["gun"]), "fired": 1.1}, beat(2., "lie", box=(.5, .7, .7, .8))]
        keys = acting.perform({"A": beats}, 0, 9, 1.78)["A"]
        self.assertGreater(keys[-1]["t"], 8.9)
        self.assertEqual(keys[-1]["act"]["pose"], "lie")
        self.assertTrue(any(k["act"].get("fired") == 1.1 and k["act"]["holds"] == ["gun"] for k in keys))

    def test_a_repair_does_not_put_the_end_first(self):
        shot = {"people": [{"who": "B", "beats": [beat(0), beat(1)]}]}
        self.assertEqual([b["pose"] for b in feedback.upright({"B": [beat(0, "lie"), beat(1)]}, shot)["B"]], ["stand", "stand"])
        self.assertEqual([b["pose"] for b in feedback.upright({"B": [beat(0), beat(1, "fall"), beat(2, "lie")]}, shot)["B"]], ["stand", "fall", "lie"])

    def test_a_description_is_required_before_anything_is_made(self):
        with tempfile.TemporaryDirectory() as folder:
            clip, out = Path(folder) / "clip.mp4", Path(folder) / "out"
            clip.write_bytes(b"x")
            done = subprocess.run([sys.executable, "-m", "slopscaler.meme", str(clip), "-o", str(out), "--url", "http://127.0.0.1:9/v1", "--model", "m"], capture_output=True, text=True,
                                  stdin=subprocess.DEVNULL, cwd=Path(__file__).parents[1])
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("description of the clip is needed", done.stderr)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
