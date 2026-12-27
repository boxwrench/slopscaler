import tempfile
import unittest
from unittest import mock
from pathlib import Path

from slopscaler import feedback, movie


def scene():
    key = lambda z, box=(.4, .2, .6, 1): {"t": 0, "box": list(box), "z": z}
    return {"width": 4, "height": 3, "shots": [{"start": 0, "end": 5, "wide": True, "set": "S1", "effects": [{"kind": "rain"}], "people": [
        {"who": None, "keys": [key(2.2)]}, {"who": "B", "keys": [key(.6)]}, {"who": "A", "keys": [key(-1, (.1, .5, .2, .9))]}]}]}


class FeedbackTests(unittest.TestCase):
    def changed(self, text):
        data = scene()
        found = feedback.understand(text, data, ["A", "B"], ["S1"])
        return data["shots"][0], feedback.rearrange(data, found), found

    def test_a_wrong_person_is_renamed_and_nobody_is_there_twice(self):
        shot, done, _ = self.changed("WHO: shot 1 | person 1 | A")
        self.assertEqual([p["who"] for p in shot["people"]], ["A", "B", None])
        self.assertEqual(len(done), 1)

    def test_several_changes_to_one_shot_keep_their_numbers(self):
        shot, _, _ = self.changed("WHO: 1 | 3 | remove\nWHO: 1 | 1 | A\nFRONT: 1 | B\nSTOP: rain")
        self.assertEqual([p["who"] for p in shot["people"]], ["A", "B"])
        self.assertGreater(shot["people"][1]["keys"][0]["z"], shot["people"][0]["keys"][0]["z"])
        self.assertEqual(shot["effects"], [])

    def test_a_renaming_that_changes_nothing_is_noticed(self):
        data = scene()
        found = feedback.understand("WHO: 1 | 3 | A\nWHO: 1 | 1 | A", data, ["A", "B"], ["S1"])
        self.assertEqual(feedback.pointless(found, data), [(1, 3, "A")])

    def test_bigger_stands_on_the_same_spot(self):
        shot, _, _ = self.changed("SIZE: A | 1.5")
        self.assertEqual(shot["people"][2]["keys"][0]["box"], [.075, .3, .225, .9])

    def test_designs_are_named_and_nonsense_is_dropped(self):
        _, done, found = self.changed("DESIGN: A | red tie\nDESIGN: Z | hat\nWHO: 9 | 1 | A\nWHO: 1 | 9 | A\nSIZE: A | big\nSTOP: snow\nhello")
        self.assertEqual((found["design"], done), ({"A": "red tie"}, []))

    def test_undo_brings_the_version_before_back(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            page, final = out / "assets" / "page", out / "final" / "x-remake.mp4"
            for path, text in ((final, "one"), (page / "movie.js", "one"), (page / "cast" / "A.js", "one"), (page / "sets" / "S1.js", "one")):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
            feedback.keep(out, final)
            final.write_text("two")
            (page / "cast" / "A.js").write_text("two")
            self.assertTrue(feedback.back(out, final))
            self.assertEqual((final.read_text(), (page / "cast" / "A.js").read_text()), ("one", "one"))
            self.assertFalse(feedback.back(out, final))

    def test_a_change_that_breaks_a_design_keeps_the_old_one(self):
        class Model:
            host = "nowhere"
            def chat(self, *_, **__):
                return "```js\nbroken\n```"
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder)
            (page / "cast").mkdir()
            (page / "cast" / "A.js").write_text("good\n")
            maker = movie.Maker(Model(), mock.Mock(), page, page)
            maker.bench.shoot.return_value = '{"ok": false, "faults": ["it breaks"]}'
            run, movie.subprocess.run = movie.subprocess.run, lambda *_, **__: None
            try:
                maker.design("cast", "A", "change it", again=True)
            finally:
                movie.subprocess.run = run
            self.assertEqual((page / "cast" / "A.js").read_text(), "good\n")


if __name__ == "__main__":
    unittest.main()
