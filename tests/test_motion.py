import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from slopscaler import meme
from slopscaler.motion import pack

ROOT = Path(__file__).resolve().parent.parent
KIT = {"lidL": .5, "lidR": .5, "lowL": .9, "lowR": .9, "look": [.2, -.9], "browL": -.4, "browR": .2, "browTilt": 0,
       "smile": 1, "asym": 0, "press": 0, "open": .2, "mouthW": 1}


def scene():
    frames = []
    for i in range(10):
        kit = {**KIT, **({"lidL": 0, "lidR": 0} if i == 7 else {})}
        face = {"kit": kit, "head": {"yaw": 10, "pitch": i * 2, "roll": 0}, "box": [.3, .2, .7, .8]}
        frames.append({"t": 5 + i / 10, "shot": 1, "people": {"a": None, "b": {"face": None if i == 4 else face}}})
    return {"version": 2, "clip": {"width": 480, "height": 366, "fps": 10, "frame_count": 10, "duration": 6},
            "shots": [{"start": 0, "end": 5}, {"start": 5, "end": 6}], "people": {"a": {}, "b": {}}, "frames": frames}


class MotionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.clip = Path(folder.name) / "clip.gif"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=3.3:s=480x366:r=10", str(cls.clip)], check=True)

    def test_pack_plays_back(self):
        text, info, moments = pack(scene(), 1)
        self.assertEqual(info["duration_s"], 1)
        self.assertEqual(moments, [5.0, 5.9])
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "motion.js").write_text(text)
            (folder / "package.json").write_text('{"type":"module"}')
            (folder / "slopscaler.js").write_text((ROOT / "slopscaler.js").read_text())
            (folder / "t.mjs").write_text("import * as M from './motion.js';"
                "console.log(JSON.stringify([0,.4,.7].map(t=>[M.faceAt(t),M.headAt(t),M.spotAt(t)])))")
            run = subprocess.run(["node", "t.mjs"], cwd=folder, capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        squint, gap, blink = json.loads(run.stdout)
        self.assertGreater(squint[0]["lidL"], .65)                  # squint stays open
        self.assertAlmostEqual(blink[0]["lidL"], 0)                 # a real blink still shuts
        self.assertEqual(gap[0]["lidL"], squint[0]["lidL"])         # a gap holds the last face
        self.assertAlmostEqual(squint[2]["size"], .6)

    def test_judge_reads_scores(self):
        answers = iter(["SCORE: 4\nHair wrong. Fix: x", "**SCORE:** 7\nfine"])
        clip = self.clip
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            model = SimpleNamespace(look=lambda image, prompt: next(answers))
            score, review = meme.judge(model, clip, clip, [0.0, 3.3], 0.0, folder, "r")
            self.assertGreater((folder / "r-1.jpg").stat().st_size, 5000)
        self.assertEqual(score, 5.5)
        self.assertIn("Hair wrong", review)

    def test_duel_needs_both_orders(self):
        clip = self.clip
        for answers, expected in ((["BETTER: A", "BETTER: B"], True), (["BETTER: A", "**BETTER:** A"], False)):
            replies = iter(answers)
            model = SimpleNamespace(look=lambda image, prompt: next(replies))
            with tempfile.TemporaryDirectory() as folder:
                self.assertEqual(meme.beats(model, clip, clip, clip, 1.0, 0.0, Path(folder), "r"), expected)

    def test_restarts_only_a_dead_model(self):
        options = SimpleNamespace(host="h", port=1, model="m", provider="p", service="s.service")
        for replies, restarts in ((["", "", "", "", '{"status":"ok"}'], 0),
                                  (["No model is ready"] * 3 + ['{"status":"ok"}'], 1),
                                  # still loading after the restart: leave it alone
                                  (["No model is ready"] * 12 + ['{"status":"ok"}'], 1)):
            model, queue, commands = meme.Model(options), iter(replies), []

            def ssh(command, **_):
                commands.append(command)
                return SimpleNamespace(stdout=next(queue) if "health" in command else "")
            model.ssh = ssh
            with mock.patch.object(meme.time, "sleep"), mock.patch.object(meme, "say"):
                model.ready()
            self.assertEqual(sum("restart" in c for c in commands), restarts)

    def test_restarts_a_model_that_dies_during_work(self):
        model = meme.Model(SimpleNamespace(host="h", port=1, model="m", provider="p", service="s.service"))
        restarted = threading.Event()

        def ssh(command, **_):
            if "restart" in command:
                restarted.set()
            if "hermes" in command:   # the agent keeps retrying until the server is back
                return SimpleNamespace(returncode=0 if restarted.wait(10) else 2)
            return SimpleNamespace(stdout="No model is ready" if not restarted.is_set() else '{"status":"ok"}')
        model.ssh, model.ready = ssh, lambda: None
        real = meme.wait
        with mock.patch.object(meme, "say"), mock.patch.object(meme, "wait", lambda jobs, timeout: real(jobs, 0.01)):
            self.assertEqual(meme.work(model, "d", "p", "l", 1), 0)
        self.assertEqual(model.restarts, 1)


class SoundTest(unittest.TestCase):
    def test_single_shot_keeps_the_clips_sound(self):
        def make(folder, name, *parts):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=d=2:s=64x64:r=10", *parts, str(folder / name)], check=True)
            return folder / name
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            clip = make(folder, "clip.mp4", "-f", "lavfi", "-i", "sine=d=2")
            silent, video = make(folder, "silent.mp4"), make(folder, "video.mp4")
            self.assertFalse(meme.add_sound(silent, 0, video))
            self.assertTrue(meme.add_sound(clip, 0, video))
            self.assertTrue(meme.has_sound(video))
            self.assertTrue(meme.has_sound(meme.side_by_side(clip, 0, video)))


if __name__ == "__main__":
    unittest.main()
