import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from slopscaler import acting, movie, places
from slopscaler.spine import handled, parse, reminder


class PlacesTest(unittest.TestCase):
    def test_what_stands_before_or_behind_the_people(self):
        text = "TILE 1: none\nTILE 2: dining table, solid, top=0.72\nTILE 3: desk, solid, top=0.1\nTILE 4: drum kit, open, top=0.2\nTILE 5: behind\nTILE 9: bar, solid, top=0.6"
        self.assertEqual(places.fronts(text, 5, "drum kit"), {1: {"name": "dining table", "top": .72, "open": False}, 3: {"name": "drum kit", "top": .2, "open": True},
                                                              4: {"name": "drum kit", "behind": True}})
        self.assertEqual(places.fronts("TILE 1: behind", 1), {})

    def test_people_in_a_car_are_seen_through_its_windscreen(self):
        text = "TILE 1: inside car, glass=0.2,0.3,0.95,0.6, paint=#eeeeee, stripe=#111111\nTILE 2: inside the truck, solid"
        found = places.fronts(text, 2)
        self.assertEqual(found[0], {"name": "car", "inside": True, "glass": [.2, .3, .95, .6], "top": .6, "open": False, "paint": "#eeeeee", "stripe": "#111111"})
        self.assertEqual((found[1]["name"], found[1]["glass"]), ("truck", [.1, .2, .9, .6]))
        sat = lambda *box: {"box": list(box), "pose": "sit", "head": True}
        self.assertEqual(movie.fitted(found[1], [(1, [sat(.25, .31, .39, .6), sat(.57, .34, .78, .6)])])["glass"][3], .6)
        self.assertEqual(movie.painted(found[1], "paint=#ffffff, stripe=#222222")["stripe"], "#222222")
        seen = lambda who, x: {"who": who, "box": [x, .3, x + .15, .6], "pose": "sit", "faces": "viewer", "glasses": None, "legs": False, "head": True}
        looked = [(1, [seen("Newcomer", 0)]), (5, [seen("Newcomer", .4), seen("Friend", .2), seen("Driver", .6)]), (9, [seen("Newcomer", .2), seen("Friend", .4), seen("Driver", .6)]),
                  (12, [seen("Driver", .6), seen("Newcomer", .4), seen("Friend", .2)])]
        crew = {p["who"]: p["keys"][-1]["box"][0] for p in movie.aboard({"start": 0, "end": 13}, looked, ["Newcomer", "Driver", "Friend"], "ABC")}
        self.assertEqual(crew, {"A": .4, "B": .6, "C": .2})
        task = movie.set_task("a street", 17.8, found[0], True)
        self.assertIn("do NOT build it", task)
        self.assertIn("NIGHT", task)

    def test_a_thing_stays_in_the_place_it_belongs_to(self):
        drums, table = {"name": "drum kit", "behind": True}, {"name": "table", "top": .7, "open": False}
        before = {0: drums, 1: drums, 2: drums, 5: drums, 7: table}
        self.assertEqual(places.at_home(before, [[0, 1, 2, 3], [4, 5, 6, 7]]), {0: drums, 1: drums, 2: drums, 7: table})   # a table seen once, in its only place, stays

    def test_every_tile_gets_a_place_or_says_so(self):
        self.assertEqual(places.assigned("TILE 1: B\n**TILE 2:** new\nTILE 3: Q", 4, ["A", "B"]), ["B", "new", None, None])

    def test_shots_that_only_look_alike_are_placed_by_what_is_seen(self):
        """20 shots, all of one colour: the look decides, and a staircase gets a place of its own."""
        def noted(model, board, prompt, target, otherwise=None):
            if target.name == "backdrops.txt":
                return "BIG THING: drum kit — 1, 2\nGROUP: 1, 2\nGROUP: 3, 4, 5, 6, 7, 8, 9, 10, 11, 12"
            if target.name.startswith("where-"):
                return "TILE 1: A\nTILE 2: new\nTILE 3: B\nTILE 4: B\nTILE 5: B\nTILE 6: B\nTILE 7: B\nTILE 8: B"
            return "TILE 1: drum kit, open, top=0.5" if target.name == "front-0.txt" else "TILE 1: none"
        shots = [{"start": i, "end": i + 1} for i in range(20)]
        with tempfile.TemporaryDirectory() as folder, mock.patch.multiple(movie, noted=noted, grab=lambda c, t, target, **_: target, sheet=lambda tiles, target, *_: target,
                                                                         tiny=lambda p: np.zeros((2, 2)), distinct=lambda p, most=12: [min(i, 11) for i in range(len(p))], say=lambda *_: None):
            placed = places.settle("clip", shots, SimpleNamespace(together=2), Path(folder), 1.8)
        self.assertEqual([p["set"] for p in placed], ["S1"] * 2 + ["S2"] * 10 + ["S1", "S3"] + ["S2"] * 6)
        self.assertEqual([i for i, p in enumerate(placed) if p["front"]], [0])

    def test_the_corrected_summary_keeps_the_people_and_names_the_places(self):
        spine = parse("SPINE: he drums in the living room\nMUST: a drum kit in the living room\nWHO: Ann | red shirt | lies on the couch\nWHO: Bo | blue shirt | drums")
        answer = "SPINE: Ann drums, then argues\nMUST: Ann drums | S1\nMUST: they argue | place S2, S9.\nWHO: Ann | red shirt | drums\nWHO: Eve | hat | sings"
        with tempfile.TemporaryDirectory() as folder, mock.patch.multiple(movie, noted=lambda *_: answer, sheet=lambda *_: "board", say=lambda *_: None):
            notes = Path(folder)
            shots = [{"start": 0, "end": 2}, {"start": 2, "end": 5}]
            better = places.corrected("clip", shots, [{"set": "S1"}, {"set": "S2"}], spine, "first", SimpleNamespace(), notes, notes, 1.8)
            again = parse((notes / "spine.txt").read_text())
        self.assertEqual([c[0] for c in better["cast"]], ["Ann", "Bo"])
        self.assertEqual((better["cast"][0][2], better["cast"][1][2]), ("drums", "drums"))
        self.assertEqual((better["must"], better["where"]), (["Ann drums", "they argue"], [["S1"], ["S2"]]))
        self.assertEqual((again["must"], again["where"], again["cast"]), (better["must"], better["where"], better["cast"]))

    def test_a_place_is_only_told_what_was_seen_in_it(self):
        spine = {"spine": "x", "must": ["a drum kit", "two men shout"], "where": [["S1"], ["S2"]]}
        self.assertIn("drum kit", reminder(spine, "S1"))
        self.assertNotIn("drum kit", reminder(spine, "S2"))
        self.assertNotIn("drum kit", reminder({**spine, "where": [["S1"], []]}, "S2"))
        self.assertIn("two men shout", reminder({**spine, "where": [["S1"], []]}, "S1"))

    def test_the_object_may_be_small_in_one_shot_and_large_in_another(self):
        thing = handled('OBJECT: {"name": "stick", "shape": "stick", "color": "#aabbcc", "size": 0.9}\nSTILL 1: {"x": 0.5, "y": 0.5, "size": 0.1}\nSTILL 2: {"x": 0.5, "y": 0.5}',
                        [1, 3], [{"start": 0, "end": 2}, {"start": 2, "end": 4}])
        self.assertEqual([thing["keys"][i][0]["size"] for i in (0, 1)], [.1, .5])


class HandsTest(unittest.TestCase):
    def test_hands_work_in_close_shots_and_the_face_stays(self):
        face = lambda who: {"who": who, "keys": [{"t": t / 10, "box": [.3, .2, .6, .7], "kit": {}, "head": {}} for t in range(20)]}
        shot = {"people": [face("A"), face("B")]}
        beats = [{"t": .2, "pose": "drum"}, {"t": 1.6, "pose": "sit"}]
        self.assertEqual(acting.hands(shot, {"A": beats, "B": [{"t": .2, "pose": "stand"}]}), ["A"])
        self.assertEqual((shot["people"][0]["keys"][0]["busy"], "busy" in shot["people"][0]["keys"][-1], "kit" in shot["people"][0]["keys"][0]), ("drum", False, True))

    def test_words_for_work_of_the_hands(self):
        self.assertTrue(acting.busy("He drums furiously") and acting.busy("she plays the piano") and acting.called_for("jabbing fingers"))
        self.assertFalse(acting.busy("a man tells a sad story"))


class ShirtsTest(unittest.TestCase):
    RED, BLUE = (20, 25, 105), (108, 90, 5)

    def person(self, who, cloth, start=0., x=.3):
        return {"who": who, "cloth": np.array(cloth, float), "keys": [{"t": start + t / 10, "box": [x, .1, x + .2, .9]} for t in range(10)]}

    def film(self, *people):
        usual = [{"people": [self.person("A", self.RED), self.person("B", self.BLUE, x=.7)]} for _ in range(3)]
        return [*usual, {"people": list(people)}]

    def test_a_stranger_in_known_clothes_is_joined(self):
        shots = self.film(self.person("A", self.RED), self.person(None, (10, 12, 50), 1.2, .35))
        self.assertEqual(len(movie.shirts(shots)), 1)
        self.assertEqual([(p["who"], len(p["keys"])) for p in shots[3]["people"]], [("A", 20)])

    def test_a_wrong_name_is_corrected_and_others_stay(self):
        shots = self.film(self.person("B", self.RED))
        movie.shirts(shots)
        self.assertEqual(shots[3]["people"][0]["who"], "A")
        far = self.film(self.person("A", self.RED), self.person(None, self.RED, 0, .8))
        self.assertEqual((movie.shirts(far), len(far[3]["people"])), ([], 2))

    def test_somebody_only_the_model_saw_goes(self):
        shots = self.film(self.person("B", (60, 80, 90)))   # brown, like nobody
        movie.shirts(shots)
        self.assertEqual((shots[3]["people"], shots[3]["gone"]), ([], {"B"}))
        shots = self.film(self.person("B", (60, 80, 90)))
        shots[3]["people"][0]["keys"][0]["act"] = {"pose": "lie"}   # the shirt of somebody who lies is not where it is measured
        movie.shirts(shots)
        self.assertEqual(len(shots[3]["people"]), 1)
        shots = self.film(self.person("B", (60, 80, 90)))
        shots[3]["people"][0]["keys"][0]["joints"] = [[0, 0, 1]]   # a body was measured: it stays
        movie.shirts(shots)
        self.assertEqual(len(shots[3]["people"]), 1)

    def test_black_and_white_changes_nothing(self):
        shots = [{"people": [self.person("A", (90, 90, 90)), self.person("B", (30, 30, 30), x=.7), self.person(None, (30, 30, 30), 1.2, .7)]} for _ in range(4)]
        self.assertEqual(movie.shirts(shots), [])


class RehearsalTest(unittest.TestCase):
    def test_what_is_missing_is_read_from_the_verdict(self):
        must = ["a kit", "a couch", "a fight"]
        self.assertEqual(movie.missing("1. **Yes**\n2. **No** — nobody lies there.\n3. no", must), [("a couch", "nobody lies there."), ("a fight", "")])
        self.assertEqual(movie.missing("1. **1–4 — yes** (furiously in 2).\n2. **5, 10 — no:** no feet up.\n3. **9 — yes.**", must), [("a couch", "no feet up.")])
        self.assertEqual(movie.missing("nobody looked: the model gave no answer", must), [])

    def rehearse(self, verdicts):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder)
            for part in ("cast", "sets"):
                (page / part).mkdir()
            (page / "sets" / "S1.js").write_text("old")
            scene = {"width": 16, "height": 9, "shots": [{"start": 0, "end": 2, "people": []}]}
            def carry_out(clip, movie_, *_):
                movie_["shots"][0]["people"].append({"who": "A"})
                (page / "sets" / "S1.js").write_text("new")
                return ["something"]
            answers = iter(verdicts)
            with mock.patch.multiple(movie, sheet=lambda *_: "x", noted=lambda *_: next(answers), moments_to_check=lambda *_: [1.], say=lambda *_: None), \
                    mock.patch("slopscaler.feedback.work_out", lambda *_: {}), mock.patch("slopscaler.feedback.carry_out", carry_out):
                result = movie.rehearse("clip", page, None, SimpleNamespace(page=page, checks=page, bench=mock.Mock()), scene, {"spine": "x", "must": ["a", "b"]})
            return len(result["shots"][0]["people"]), (page / "sets" / "S1.js").read_text()

    def test_a_repair_that_helps_stays_and_one_that_does_not_goes(self):
        self.assertEqual(self.rehearse(["1. no\n2. yes", "1. yes\n2. yes"]), (1, "new"))
        self.assertEqual(self.rehearse(["1. no\n2. yes", "1. yes\n2. no"]), (0, "old"))
        self.assertEqual(self.rehearse(["1. yes\n2. yes"]), (0, "old"))


if __name__ == "__main__":
    unittest.main()
