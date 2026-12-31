import unittest

from slopscaler import arms


def body(x, y=.2, wrist=(.1, .05), size=.3, score=.9, sure=1):
    """Somebody who faces us: joints in COCO order, own left on the right of the picture. wrist: from the shoulder."""
    j = [[x, y, 1]] * 5 + [[x + .05, y + .1, 1], [x - .05, y + .1, 1]]
    j += [[x + .05 + wrist[0] / 2, y + .1 + wrist[1] / 2, sure], [x - .05 - wrist[0] / 2, y + .1 + wrist[1] / 2, sure]]
    j += [[x + .05 + wrist[0], y + .1 + wrist[1], sure], [x - .05 - wrist[0], y + .1 + wrist[1], sure]]
    j += [[x + .04, y + .1 + size, 1], [x - .04, y + .1 + size, 1]] + [[x, .95, 1]] * 4
    return {"box": [x - .15, y - .05, x + .15, 1], "score": score, "joints": j}


def movie(*people, pose="drum", **shot):
    keys = lambda x: [{"t": n / 24, "box": [x - .15, .15, x + .15, 1], "act": {"pose": pose}} for n in range(24)]
    return {"width": 100, "height": 100, "shots": [{"start": 0, "end": 1, "people": [{"who": w, "keys": keys(x)} for w, x in people], **shot}]}


rows = lambda *found: [[n / 10, list(found)] for n in range(10)]


class ArmsTest(unittest.TestCase):
    def test_arms_are_measured_from_the_shoulder_and_sorted_by_side(self):
        scene = movie(("A", .3))
        self.assertEqual(arms.dress(scene, rows(body(.3, wrist=(.1, -.15)))), {1: ["A"]})
        left, right = scene["shots"][0]["people"][0]["keys"][12]["arms"]
        self.assertAlmostEqual(left[2], -1 / 3, 2)
        self.assertAlmostEqual(right[2], 1 / 3, 2)
        self.assertAlmostEqual(left[3], .5, 2)   # up

    def test_strangers_change_nothing_and_names_stay(self):
        scene = movie(("A", .3), ("B", .7))
        arms.dress(scene, rows(body(.7, wrist=(.1, .2)), body(.3, wrist=(.1, -.2)), body(.02)))
        a, b = scene["shots"][0]["people"]
        self.assertGreater(a["keys"][5]["arms"][0][3], 0)
        self.assertLess(b["keys"][5]["arms"][0][3], 0)
        self.assertEqual(arms.dress(movie(("A", .9)), rows(body(.1))), {})

    def test_weapons_cars_and_unsure_arms_keep_the_stock_moves(self):
        self.assertEqual(arms.dress(movie(("A", .3), pose="aim"), rows(body(.3))), {})
        self.assertEqual(arms.dress(movie(("A", .3), front={"inside": True}), rows(body(.3))), {})
        self.assertEqual(arms.dress(movie(("A", .3)), rows(body(.3, sure=.1))), {})

    def test_one_wild_moment_does_not_count(self):
        scene, seen = movie(("A", .3)), rows(body(.3))
        seen[5] = [.5, [body(.3, wrist=(.1, -.29))]]
        arms.dress(scene, seen)
        self.assertLess(max(k["arms"][0][3] for k in scene["shots"][0]["people"][0]["keys"]), 0)

    def test_second_run_starts_clean(self):
        scene = movie(("A", .3))
        arms.dress(scene, rows(body(.3)))
        arms.dress(scene, rows())
        self.assertNotIn("arms", scene["shots"][0]["people"][0]["keys"][0])

    def test_the_same_person_twice_is_one(self):
        self.assertEqual(len(arms.single([body(.3), body(.31, score=.5), body(.7, score=.6)])), 2)


if __name__ == "__main__":
    unittest.main()
