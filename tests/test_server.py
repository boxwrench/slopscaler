import hashlib
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from slopscaler import server, setup


class Web:
    """A stand-in model server. answer(body, headers) returns (status, reply)."""
    def __init__(self, answer):
        seen = self.seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((self.path, body, dict(self.headers)))
                status, reply = answer(body, len(seen))
                self.send_response(status)
                self.end_headers()
                self.wfile.write(json.dumps(reply).encode())
        self.http = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}/v1"

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.http.shutdown()
        self.http.server_close()


def said(text, why="stop"):
    return {"choices": [{"finish_reason": why, "message": {"content": text}}]}


class ServerTest(unittest.TestCase):
    def model(self, url, **more):
        return server.Model(SimpleNamespace(url=url, model="m", **more))

    def setUp(self):
        for patch in (mock.patch.object(server, "say"), mock.patch.object(server.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_an_answer_over_the_web_with_a_key(self):
        with Web(lambda *_: (200, said(" hello "))) as web, mock.patch.dict("os.environ", {"MY_KEY": "abc"}):
            self.assertEqual(self.model(web.url + "/", key_env="MY_KEY").chat([]), "hello")
            path, body, headers = web.seen[0]
        self.assertEqual((path, body["model"], headers["Authorization"]), ("/v1/chat/completions", "m", "Bearer abc"))

    def test_extras_a_server_does_not_know_are_left_out(self):
        with Web(lambda body, _: (400, {"error": "unknown"}) if {"reasoning_effort", "temperature"} & set(body) else (200, said("ok"))) as web:
            model = self.model(web.url)
            self.assertEqual([model.chat([]), model.chat([])], ["ok", "ok"])
            self.assertEqual(len(web.seen), 4)   # it remembers for the next question

    def test_answers_have_no_length_limit_and_a_lost_model_is_asked_to_answer_at_once(self):
        with Web(lambda body, _: (200, said("yes") if body["reasoning_effort"] == "none" else said("", "length"))) as web:
            self.assertEqual(self.model(web.url).chat([]), "yes")
            self.assertEqual([b["reasoning_effort"] for _, b, _ in web.seen], ["low", "none"])
            self.assertFalse({"max_tokens", "max_completion_tokens"} & set(web.seen[0][1]))
        with Web(lambda *_: (200, said("", "length"))) as web, self.assertRaises(server.Lost):
            self.model(web.url).chat([])

    def test_a_server_that_is_down_is_not_a_lost_model(self):
        with self.assertRaises(RuntimeError) as caught:
            self.model("http://127.0.0.1:9/v1").chat([])
        self.assertNotIsInstance(caught.exception, server.Lost)

    def test_too_slow_an_answer_is_asked_for_again_without_thinking(self):
        def answer(body, _):
            if body["reasoning_effort"] == "low":
                threading.Event().wait(1.5)
            return 200, said("yes")
        with Web(answer) as web:
            self.assertEqual(self.model(web.url).chat([], patience=1), "yes")

    def test_a_model_that_repeats_itself_is_stopped_and_one_that_thinks_long_is_not(self):
        import random
        words = random.Random(1).choices(["chair", "gun", "left", "still", "box", "maybe", "blue", "seen", "hand", "so", "it", "is", "0.4", "0.71", "face", "door"], k=9000)
        self.assertFalse(server.stuck(" ".join(words)))
        self.assertFalse(server.stuck("the same " * 100))
        self.assertTrue(server.stuck(" ".join(words) + " Wait, let me look at still 2 again." * 500))

        class Handler(BaseHTTPRequestHandler):
            asked = []

            def log_message(self, *_):
                pass

            def do_POST(self):
                self.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.end_headers()
                send = lambda **delta: self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": delta, "finish_reason": None}]}).encode() + b"\n\n")
                try:
                    for _ in range(200000 if len(self.asked) == 1 else 5):
                        send(reasoning_content="Wait, let me look again. ")
                    send(content="yes")
                    send(content=" sir")
                    self.wfile.write(b'data: {"choices": [{"delta": {}, "finish_reason": "stop"}]}\n\ndata: [DONE]\n\n')
                except OSError:
                    self.asked[-1]["hung up"] = True
        http = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        self.assertEqual(self.model(f"http://127.0.0.1:{http.server_address[1]}/v1").chat([]), "yes sir")
        self.assertEqual(len(Handler.asked), 2)
        self.assertTrue(Handler.asked[0]["hung up"])
        http.shutdown()
        http.server_close()

    def test_a_busy_server_is_asked_again_and_a_wrong_key_is_not(self):
        with Web(lambda _, n: (503, {}) if n == 1 else (200, said("half", "length")) if n == 2 else (200, said("ok"))) as web:
            self.assertEqual(self.model(web.url).chat([]), "ok")
        with Web(lambda *_: (401, {"error": "bad key"})) as web:
            with self.assertRaisesRegex(RuntimeError, "401"):
                self.model(web.url).chat([])
            self.assertEqual(len(web.seen), 1)
        with self.assertRaisesRegex(RuntimeError, "NOT_SET"):
            self.model("http://127.0.0.1:9/v1", key_env="NOT_SET").chat([])

    def test_the_bench_on_this_computer_hands_over_what_was_made(self):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / "page"
            page.mkdir()
            (page / "shoot.py").write_text("import sys\nopen('movie.mp4', 'w').write('film')\nprint('made', *sys.argv[1:])\n")
            bench = self.model("http://x/v1").bench(page, "clip")
            self.assertEqual(bench.shoot("movie", 3), "made movie 3")
            self.assertTrue(bench.fetch("movie.mp4", Path(folder) / "out.mp4"))
            self.assertFalse(bench.fetch("movie.mp4", Path(folder) / "out.mp4"))
            (page / "shoot.py").write_text("raise SystemExit('broken')")
            with self.assertRaisesRegex(RuntimeError, "broken"):
                bench.shoot("movie")

    def test_settings_fill_the_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            self.assertEqual(server.settings(path), server.DEFAULTS)
            path.write_text('{"model": "x"}')
            self.assertEqual(server.settings(path)["model"], "x")


class SetupTest(unittest.TestCase):
    def test_the_check_can_ask_the_model(self):
        with Web(lambda *_: (200, said("red"))) as web, mock.patch.object(server, "say"), mock.patch.object(server.time, "sleep"):
            self.assertIsInstance(setup.try_model({**server.DEFAULTS, "url": web.url, "model": "m"}), str)

    def test_every_file_in_the_list_has_an_address(self):
        self.assertEqual(set(setup.manifest((setup.MODELS / "MODELS.md").read_text())), set(setup.SOURCES))

    def test_a_damaged_download_is_thrown_away(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / "a", Path(folder) / "models" / "b"
            source.write_bytes(b"data")
            right = hashlib.sha256(b"data").hexdigest()
            with self.assertRaises(RuntimeError):
                setup.fetch(source.as_uri(), target, 4, "0" * 64)
            self.assertEqual(list(target.parent.iterdir()), [])
            setup.fetch(source.as_uri(), target, 4, right)
            self.assertEqual(target.read_bytes(), b"data")


if __name__ == "__main__":
    unittest.main()
