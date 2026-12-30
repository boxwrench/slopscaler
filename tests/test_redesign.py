import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from slopscaler import feedback, movie


class RedesignTest(unittest.TestCase):
    def test_a_place_is_rebuilt_with_what_it_was_told_before(self):
        """A place with a car people sit in, at night, must stay one when it is designed again."""
        page = Path(tempfile.mkdtemp())
        (page / "sets").mkdir()
        (page / "cast").mkdir()
        (page / "sets" / "S1.js").write_text("export default function (S) {}")
        (page / "sets" / "S1.txt").write_text("a street")
        front = {"name": "car", "inside": True, "glass": [.1, .2, .9, .6], "top": .6, "open": False}
        scene = {"width": 16, "height": 9, "shots": [{"start": 0, "end": 2, "wide": True, "set": "S1", "front": front, "night": True, "people": []}]}
        asked = []
        maker = SimpleNamespace(page=page, checks=page, design=lambda kind, part, prompt, again=False: asked.append((kind, part, str(prompt))))
        found = {"design": {"S1": "more lamps"}, "who": [], "size": {}, "front": [], "again": {}, "move": {}, "stop": [], "cannot": []}
        with mock.patch.object(movie, "say"):
            done = feedback.carry_out("clip", scene, found, {"spine": "", "must": [], "cast": []}, None, maker, "more lamps")
        self.assertEqual(done, ["S1: more lamps"])
        self.assertEqual(asked[0][:2], ("sets", "S1"))
        self.assertIn("do NOT build it", asked[0][2])
        self.assertIn("NIGHT", asked[0][2])


if __name__ == "__main__":
    unittest.main()
