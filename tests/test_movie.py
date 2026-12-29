import json
import unittest
from types import SimpleNamespace
from unittest import mock
import numpy as np

from slopscaler import bodies, meme, movie, spine
from slopscaler.video import difference_cut


def person(box, face=False, joints=None):
    return {"box": box, "face": {"box": box, "kit": {"smile": 0.1}, "head": {"pitch": 0, "yaw": 0, "roll": 0}} if face else None,
            "pose": {"joints": joints} if joints else None}


def scene(people, frames=20):
    return {"clip": {"width": 100, "height": 50}, "shots": [{"start": 0, "end": 1}],
            "frames": [{"t": i / frames, "shot": 0, "people": people(i), "camera": None} for i in range(frames)]}


class MovieTest(unittest.TestCase):
    def test_groups_covers_every_tile_once(self):
        self.assertEqual(movie.groups("GROUP: 1, 3\nGROUP: 3, 2, 9", 4), [[0, 2], [1], [3]])
        self.assertEqual(movie.groups("no idea", 2), [[0], [1]])

    def test_code_takes_the_longest_block(self):
        self.assertEqual(movie.code("Hi\n```js\na\n```\n```js\nlonger();\n```"), "longer();\n")
        self.assertEqual(movie.code("export default 1"), "export default 1\n")

    def test_close_shot_keeps_only_faces(self):
        shot, = movie.read_shots(scene(lambda i: {"a": person([.4, .2, .6, .6], True), "b": person([0, 0, .3, .9])}))
        self.assertFalse(shot["wide"])
        self.assertEqual([p["pid"] for p in shot["people"]], ["a"])

    def test_wide_shot_drops_tiny_brief_and_doubled_people(self):
        joints = [[.2, .5, 1]] * 33
        shot, = movie.read_shots(scene(lambda i: {
            "man": person([.1, .1, .3, .9], joints=joints), "ghost": person([.1, .12, .3, .9]),
            "tiny": person([.8, .1, .82, .2]), "brief": person([.5, .1, .7, .9]) if i < 3 else None}))
        self.assertTrue(shot["wide"])
        self.assertEqual([p["pid"] for p in shot["people"]], ["man"])
        self.assertEqual(len(shot["people"][0]["keys"][0]["joints"]), 33)

    def test_crop_stays_inside_the_frame(self):
        for box in ([0, 0, .1, .2], [.9, .8, 1, 1], [.4, .4, .6, .6]):
            x0, y0, x1, y1 = movie.around(box, 3, 1.8)
            self.assertTrue(0 <= x0 < x1 <= 1.02 and 0 <= y0 < y1 <= 1.02)

    def test_model_adds_the_person_the_detector_missed(self):
        man, boy = [.1, .1, .3, 1], [.3, .5, .4, 1]
        data = scene(lambda i: {"a": person(man)})
        said = bodies.spotted('{"box": [0.1,0.1,0.3,1], "pose": "stand", "faces": "right"}\n{"box": [0.3,0.5,0.4,1], "pose": "sit", '
                              '"faces": "away"}\n{"box": "nonsense"}\n{"box": [0.5,0.1,0.6,0.15]}')
        self.assertEqual(len(said), 2)
        notes = bodies.merge(data["frames"], [(.5, said)])
        self.assertEqual(notes["a"][0][1]["faces"], "right")
        added, = [p for p in notes if p != "a"]
        self.assertTrue(all(f["people"][added]["box"] == boy for f in data["frames"]))

    def test_a_person_seen_twice_stays_one_person(self):
        data = scene(lambda i: {"a": person([.3, .5, .4, 1]) if i > 12 else None})
        notes = bodies.merge(data["frames"], [(.1, bodies.spotted('{"box": [0.3,0.5,0.4,1], "faces": "away"}'))])
        self.assertEqual(list(notes), ["a"])
        self.assertTrue(all(f["people"]["a"] for f in data["frames"]))

    def test_a_number_that_jumps_to_another_body_is_put_right(self):
        man, woman = [.5, .1, .9, .8], [.75, 0, 1, .6]
        data = scene(lambda i: {"a": person(man), "b": person(woman)} if i < 10 else {"a": person(woman), "b": person(man)} if i < 15 else {"c": person(man)})
        bodies.relink(data["frames"])
        self.assertTrue(all(f["people"]["a"]["box"] == man for f in data["frames"]))
        self.assertEqual(sum(f["people"].get("b", {}).get("box") == woman for f in data["frames"]), 15)
        self.assertEqual({p for f in data["frames"] for p in f["people"]}, {"a", "b"})

    def test_depth_decides_who_is_in_front_as_people_move(self):
        data = scene(lambda i: {"man": person([.1, .1, .3, 1]), "woman": person([.2, .1, .4, 1])})
        for i, frame in enumerate(data["frames"]):
            if i % 6 == 0:
                frame["people"]["man"]["near"], frame["people"]["woman"]["near"] = .5, .2 if i < 10 else .9
        bodies.layers(data["frames"])
        first, last = data["frames"][0]["people"], data["frames"][-1]["people"]
        self.assertGreater(first["man"]["z"], first["woman"]["z"])
        self.assertLess(last["man"]["z"], last["woman"]["z"])

    def test_skeleton_gaps_are_bridged_or_dropped(self):
        self.assertEqual(bodies.fill([1, None, 3]), [1, 1, 3])
        self.assertEqual(bodies.fill([None, None, 3]), [None] * 3)

    def test_a_cut_off_answer_leaves_people_undescribed(self):
        people = [{}, {}]
        movie.describe(people, '{"n": 1, "who": "A", "top": "#111111"}\n{"n": 2, "who": null, "top": "#d9d9d9", "bottom": "#2f3b', ["A"])
        self.assertEqual(people[0]["who"], "A")
        self.assertNotIn("plain", people[1])

    def test_the_back_is_read_off_the_outline(self):
        depth = np.zeros((480, 888), np.float32)
        for y in range(80, 480):   # a head to the upper right, a body leaning from lower left
            x = 330 if y < 190 else int(300 - .3 * (y - 210))
            half = 45 if y < 180 else 18 if y < 205 else 85
            depth[y, max(0, x - half):x + half] = 1
        head_x, head_y, neck_x, neck_y, lean = bodies.backbone(depth, [110 / 888, 80 / 480, 400 / 888, 1])
        self.assertLess(lean, -.1)
        self.assertGreater(head_x, neck_x)
        self.assertAlmostEqual(neck_y * 480, 192, delta=15)
        self.assertIsNone(bodies.backbone(np.ones((480, 888), np.float32), [.2, .1, .5, 1]))

    def test_someone_seen_at_the_last_look_stays_to_the_cut(self):
        man = [.5, .15, .65, .95]
        frames = [{"t": t / 10, "people": {"p1": {"box": man} if t < 45 else {}}} for t in range(58)]
        bodies.merge(frames, [(.9, [{"box": man, "who": "man"}]), (4.3, [{"box": man, "who": "man"}])])
        self.assertTrue(frames[-1]["people"]["p1"].get("box"))

    def test_the_spine_is_read_and_bad_effects_are_dropped(self):
        found = spine.parse('**SPINE:** A man showers in his suit.\nMUST: the shower\n- MUST: the suit\nFREE: wallpaper')
        self.assertEqual(found, {"spine": "A man showers in his suit.", "must": ["the shower", "the suit"], "free": ["wallpaper"], "cast": []})
        self.assertIn("the suit", spine.reminder(found))
        self.assertEqual(spine.reminder(None), "")
        spot = '{"x": 0.5, "top": 0.1, "bottom": 0.9, "width": 0.01}'
        effects = spine.moving(f'STILL 1: water {spot}\nSTILL 2: none\nSTILL 3: lasers {spot}\nSTILL 4: rain {{"x": 1}}\nSTILL 9: water {spot}', 6)
        self.assertEqual(effects, {0: [{"kind": "water", "x": .5, "top": .1, "bottom": .9, "width": .03}]})

    def test_the_key_object_is_followed_shot_by_shot(self):
        shots = [{"start": 0, "end": 5}, {"start": 5, "end": 9}]
        text = ('OBJECT: {"name": "orange", "shape": "ball", "color": "#ee8822", "size": 0.1}\nSTILL 1: {"x": 0.2, "y": 0.4}\n'
                'STILL 2: hidden\nSTILL 3: {"x": 0.6, "y": 0.5}\nSTILL 7: {"x": 0.6, "y": 0.5}')
        thing = spine.handled(text, [1, 3, 6], shots)
        self.assertEqual(thing["keys"], {0: [{"t": 1, "x": .2, "y": .4}], 1: [{"t": 6, "x": .6, "y": .5}]})
        self.assertIsNone(spine.handled("OBJECT: none", [1], shots))

    def test_a_cut_in_a_dark_scene_is_seen(self):
        cut = (.10, .3, 0, False)
        self.assertEqual(difference_cut(cut, [.006] * 8), "hard cut")
        self.assertIsNone(difference_cut(cut, [.05] * 8))   # everything is moving
        self.assertIsNone(difference_cut((.10, .3, 0, True), [.006] * 8))   # a flash

    def test_the_owners_summary_goes_first(self):
        self.assertIn("he threatens her", spine.told(" he threatens her\n"))
        self.assertEqual(spine.told("  "), "")

    def test_the_cast_and_the_effects_come_from_the_idea(self):
        found = spine.parse("SPINE: A zombie follows them.\nMUST: the graveyard\nWHO: Johnny | young, glasses | teases her\nWHO: zombie | pale")
        self.assertEqual(found["cast"], [["Johnny", "young, glasses", "teases her"], ["zombie", "pale", ""]])
        self.assertEqual(spine.called_for("", found), set())
        self.assertEqual(spine.called_for("He sings in the shower.", found), {"water"})

    def test_a_small_member_of_the_cast_grows_from_the_feet(self):
        zombie = {"who": "C", "tall": .175, "keys": [{"box": [.4, .5, .5, .675]}]}
        movie.enlarge([{"wide": True, "people": [zombie]}])
        self.assertAlmostEqual(zombie["keys"][0]["box"][3], .675)
        self.assertAlmostEqual(zombie["keys"][0]["box"][3] - zombie["keys"][0]["box"][1], .315)

    def test_whoever_is_in_front_stays_there_when_the_depth_cannot_tell(self):
        frames = [{"people": {"man": {"box": [.4, .1, .8, 1], "near": .9}, "woman": {"box": [.3, .3, .5, 1], "near": .5 if n < 5 else .92}}} for n in range(10)]
        bodies.layers(frames)
        self.assertGreater(frames[-1]["people"]["man"]["z"], frames[-1]["people"]["woman"]["z"])

    def test_a_long_clip_shows_the_shots_that_differ_most(self):
        import numpy as np
        pictures = [np.full((2, 2), v, float) for v in [0, 1, 0, 1, 0, 200, 100, 101]]
        self.assertEqual(movie.distinct(pictures, 3), [0, 0, 0, 0, 0, 5, 6, 6])
        self.assertEqual(movie.distinct(pictures[:3], 3), [0, 1, 2])

    def test_names_from_the_first_look_are_used_when_they_agree(self):
        cast = ["Widow", "Bald man with glasses", "Man"]
        self.assertEqual(movie.named(["widow in black veil", "widow"], cast), 1)
        self.assertEqual(movie.named(["man in dark suit", "bald man with glasses"], ["Widow", "Bald man with glasses"]), 2)
        self.assertEqual(movie.named(["bald man with glasses"], cast), 2)
        self.assertEqual(movie.named(["widow", "bald man with glasses"], cast), 0)
        self.assertEqual(movie.named(["usher"], cast), 0)

    def test_the_dead_do_not_sit_up_and_pixels_are_understood(self):
        self.assertTrue(movie.lying({"notes": ["corpse in coffin"], "keys": []}))
        self.assertFalse(movie.lying({"notes": ["widow"], "keys": [{"act": {"pose": "sit"}}]}))
        self.assertEqual(bodies.spotted('{"box": [448, 0, 896, 484], "who": "x"}', (896, 484))[0]["box"], [.5, 0, 1, 1])

    def test_two_people_in_one_line_are_noticed(self):
        self.assertEqual(spine.joined([["Widow and blonde friend", "", ""]]), "Widow and blonde friend")
        self.assertEqual(spine.joined([["Bald man with hat and glasses", "", ""], ["Andy", "", ""]]), "")
        self.assertEqual(len(spine.parse("\n".join(f"WHO: p{n} | x | y" for n in range(9)))["cast"]), 6)

    def test_only_the_dead_are_dead(self):
        self.assertTrue(spine.dead("Dead Charles", "Pale man lying still") and spine.dead("The corpse", "pale"))
        for name, look in (("Widow of dead Charles", "black clothes"), ("Zombie", "undead, pale"), ("Dead-eyed man", "tall")):
            self.assertFalse(spine.dead(name, look))

    def test_a_dead_member_of_the_cast_lies_and_nobody_doubles_him(self):
        def one(who, box, pose):
            return {"who": who, "notes": [], "keys": [{"box": box, "act": {"pose": pose, "faces": "left", "glasses": None}}]}
        coffin = [.3, .5, .7, .9]
        shot = {"wide": True, "people": [one("B", coffin, "sit"), one(None, [.28, .45, .7, .9], "sit"), one("A", [.4, .3, .6, .9], "sit"), one(None, [0, .2, .2, .9], "stand")]}
        movie.lay_down([shot], ["B"])
        self.assertEqual([p["who"] for p in shot["people"]], ["B", "A", None])
        self.assertEqual([p["keys"][0]["act"]["pose"] for p in shot["people"]], ["lie", "sit", "stand"])

    def test_a_speck_does_not_take_the_name_of_somebody_in_front(self):
        speck, star, twin = ({"who": "A", "sure": sure, "tall": tall, "keys": [0] * n} for sure, tall, n in ((True, .17, 343), (False, .68, 429), (False, .2, 343)))
        movie.only_once([speck, star])
        self.assertEqual((speck["who"], star["who"]), (None, "A"))
        speck["who"] = "A"
        movie.only_once([twin, speck])
        self.assertEqual((speck["who"], twin["who"]), ("A", None))

    def test_what_stands_before_the_people(self):
        self.assertEqual(movie.standing_before("TILE 1: none\nTILE 2: dining table, top=0.72\nTILE 3: desk, top=0.1\nTILE 9: bar, top=0.6", 4),
                         {1: {"name": "dining table", "top": .72}})

    def test_a_suit_that_changes_colour_is_noticed(self):
        wear = lambda *lights: [{"people": [{"who": "A", "cloth": np.full(3, v)}]} for v in lights]
        self.assertEqual(movie.doubtful(wear(124, 119, 23, 119)), [2])
        self.assertEqual(movie.doubtful(wear(56, 5, 32, 90)), [])
        self.assertEqual(movie.doubtful(wear(120, 20)), [])

    def test_legs_are_only_drawn_where_they_were_seen(self):
        at = lambda **p: [(0, {"box": [.2, .2, .5, .7], **p})]
        joints = [[.3, .5, 1]] * 27 + [[.3, .7, .1]] * 6
        self.assertFalse(movie.legs_seen(at(act={"legs": False})))
        self.assertTrue(movie.legs_seen(at(act={"legs": True}, pose={"joints": joints})))   # the model's word goes first
        self.assertFalse(movie.legs_seen(at(pose={"joints": joints})))
        self.assertFalse(movie.legs_seen(at(covered=.4)))
        self.assertTrue(movie.legs_seen(at(covered=.03)) and movie.legs_seen(at()))

    def test_a_table_below_somebody_shows_in_the_depth_map(self):
        depth = np.full((100, 100), .1)
        self.assertLess(abs(bodies.covered(depth, {"box": [.2, .2, .5, .6]})), .01)
        depth[60:] = .8
        self.assertGreater(bodies.covered(depth, {"box": [.2, .2, .5, .6]}), .6)

    def test_a_second_look_counts_only_if_the_clothes_then_match(self):
        def shots():
            wear = lambda who, light: {"who": who, "sure": True, "cloth": [light] * 3}
            return [{"people": [wear("A", 200), wear("B", 30)]} for _ in range(3)] + [{"people": [wear("A", 30), wear("B", 200)]}]
        swapped = shots()
        self.assertTrue(movie.renamed(swapped, 3, swapped[3]["people"], ["B", "A"]))
        self.assertEqual([p["who"] for p in swapped[3]["people"]], ["B", "A"])
        for names in (["A", "B"], ["B", "C"], ["B", None], ["A", "A"]):
            same = shots()
            self.assertFalse(movie.renamed(same, 3, same[3]["people"], names))
            self.assertEqual([p["who"] for p in same[3]["people"]], ["A", "B"])

    def test_a_new_plan_drops_what_hung_on_the_old_letters(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            for name in ("spine.txt", "checks/who-0-0.txt", "checks/shots.txt", "page/cast/A.js", "page/sets/S1.js"):
                (out / "assets" / name).parent.mkdir(parents=True, exist_ok=True)
                (out / "assets" / name).write_text("x")
            movie.forget_plan(out)
            self.assertEqual(sorted(p.name for p in out.rglob("*.*") if p.is_file()), ["S1.js", "shots.txt"])

    def test_specks_and_coffins_are_left_out(self):
        who = lambda box, note="", name=None, pose="stand": {"who": name, "note": note, "notes": [note], "tall": box[3] - box[1], "keys": [{"box": box, "act": {"pose": pose}}]}
        body, coffin = who([.3, .57, .6, .91], "dead man", "B", "lie"), who([.24, .45, .7, .92])
        speck, guest = who([.7, .2, .8, .4], "diner"), who([.1, .1, .4, .8], "guest")
        self.assertEqual(movie.fewer([coffin, body, speck, guest]), [body, guest])
        self.assertEqual(movie.fewer([speck]), [speck])

    def test_no_question_is_spent_on_the_background(self):
        self.assertTrue(movie.background({"note": "background diner", "tall": .2}))
        self.assertFalse(movie.background({"note": "", "tall": .2}) or movie.background({"note": "man in light suit", "tall": .8}))

    def test_chat_refuses_a_cut_off_answer(self):
        replies = iter([{"finish_reason": "length", "message": {"content": "half"}}, {"finish_reason": "stop", "message": {"content": "whole"}}])
        model = meme.Model(SimpleNamespace(host="h", port=1, model="m", provider="p", service=""))
        model.ready = lambda: None
        model.ssh = lambda command, **options: SimpleNamespace(returncode=0, stdout=json.dumps({"choices": [next(replies)]}))
        with mock.patch("time.sleep"):
            self.assertEqual(model.chat([]), "whole")


if __name__ == "__main__":
    unittest.main()
