"""The model that looks and designs, and the folder the page is rendered in. Two ways to reach them:
a web address (any OpenAI-compatible server or hosted API; rendering happens on this computer), or a second machine over ssh
that runs the model and renders."""

import base64
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / "settings.json"
DEFAULTS = {"url": "http://127.0.0.1:8080/v1", "model": "", "key_env": "", "host": "", "port": 8097, "provider": "", "service": "", "workers": 0, "together": 1}   # together: questions the server answers at the same time


def say(text):
    print(time.strftime("%H:%M:%S ") + text, flush=True)


def settings(path=SETTINGS):
    """What setup wrote down, over the defaults."""
    return {**DEFAULTS, **(json.loads(path.read_text()) if path.exists() else {})}


class Refused(RuntimeError):
    """The server said no in a way that asking again will not change."""


class Lost(RuntimeError):
    """The server works, but the model gave no answer to this one question."""


def stuck(text, window=12000):
    """Whether a text has gone round in circles for a while: its last part says the same things over and over, so it packs into next to nothing."""
    tail = text[-window:].encode()
    return len(text) >= window and len(zlib.compress(tail)) < .08 * len(tail)


class Model:
    def __init__(self, options):
        for name, value in DEFAULTS.items():
            setattr(self, name, getattr(options, name, value))
        self.name, self.url = self.model, self.url.rstrip("/")
        self.restarts, self.restarted, self.dead = 0, float("-inf"), 0
        self.plain = 0   # how many of the extras in a request this server turned down

    # over ssh
    def ssh(self, command, **options):
        return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=30", self.host, command],
                              capture_output=True, text=True, **options)

    def check(self):
        """One health check; True if the model can answer. A known bug kills the model while the server process lives
        on, answering "No model is ready" for ever. It says the same while loading, so after three of those in a row
        the service is restarted, but never within 90 s of the last restart."""
        health = self.ssh(f"curl -s -m 4 127.0.0.1:{self.port}/health").stdout
        self.dead = self.dead + 1 if "No model is ready" in health else 0
        if self.dead >= 3 and self.service and self.restarts < 10 and time.time() - self.restarted > 90:
            self.restarts, self.dead = self.restarts + 1, 0
            say(f"  the model crashed; restarting {self.service} (restart {self.restarts})")
            self.ssh(f"systemctl --user restart {shlex.quote(self.service)}")
            self.restarted = time.time()
        return '"ok"' in health

    def ready(self, patience=240):
        deadline = time.time() + patience
        while time.time() < deadline:
            if self.check():
                return
            time.sleep(4)
        raise RuntimeError("the model server is not answering")

    # over the web
    def open(self, path, body=None, timeout=900):
        """One request to the server's address. The key, if any, comes from the environment and is never written down."""
        headers = {"Content-Type": "application/json", "User-Agent": "slopscaler"}
        if self.key_env:
            if not os.environ.get(self.key_env):
                raise Refused(f"the settings say the key is in ${self.key_env}, but that is not set")
            headers["Authorization"] = "Bearer " + os.environ[self.key_env]
        request = urllib.request.Request(f"{self.url}/{path}", json.dumps(body).encode() if body else None, headers)
        return urllib.request.urlopen(request, timeout=timeout)

    def web(self, path, body=None, timeout=900):
        with self.open(path, body, timeout) as reply:
            return json.loads(reply.read())

    def listen(self, body, patience):
        """The answer as it is being written, put together like one that comes in one piece. Hanging up makes the server stop.
        {"stuck": seconds} if the model repeats itself, {"slow": True} if it is still at it after patience seconds."""
        began, thought, text, why, tested = time.time(), [], [], None, 0
        with self.open("chat/completions", {**body, "stream": True}, patience) as reply:
            first = reply.readline()
            if not first.startswith((b"data:", b":", b"event:")):   # a server that does not stream
                return json.loads(first + reply.read())
            line = first
            while line:
                if line.startswith(b"data:") and line[5:].strip() not in (b"", b"[DONE]"):
                    piece = json.loads(line[5:])
                    if piece.get("error"):
                        return {}
                    for choice in piece.get("choices") or []:
                        delta = choice.get("delta") or {}
                        thought.append(delta.get("reasoning_content") or delta.get("reasoning") or "")
                        text.append(delta.get("content") or "")
                        why = choice.get("finish_reason") or why
                    if len(thought) - tested >= 400:
                        tested = len(thought)
                        thought, text = ["".join(thought)] + [""] * (len(thought) - 1), ["".join(text)] + [""] * (len(text) - 1)
                        if stuck(thought[0]) or stuck(text[0]):
                            return {"stuck": time.time() - began}
                if time.time() - began > patience:
                    return {"slow": True}
                line = reply.readline()
        return {"choices": [{"finish_reason": why, "message": {"content": "".join(text)}}]} if why else {}

    def body(self, messages, effort="low"):
        """No limit on the length of the answer: one that is cut off is lost, and all the thinking with it."""
        body = {"model": self.name, "messages": messages}
        if self.plain < 1:
            body["reasoning_effort"] = effort
        if self.plain < 2:
            body["temperature"] = 0.4 if effort == "low" else 0.7   # the second time a little freer, or it takes the same wrong turn
        return body

    def ask(self, messages, effort="low", patience=900):
        """The server's reply as a dict; {} if there was none worth reading, {"slow": True} if it took longer than patience seconds."""
        if self.host:
            self.ready()
            reply = self.ssh(f"curl -s -m {patience} -H 'Content-Type: application/json' --data-binary @- "
                             f"127.0.0.1:{self.port}/v1/chat/completions", input=json.dumps(self.body(messages, effort)))
            if reply.returncode == 28:   # curl's word for out of time
                return {"slow": True}
            try:
                return json.loads(reply.stdout)
            except ValueError:
                return {}
        while True:
            try:
                return self.listen(self.body(messages, effort), patience)
            except urllib.error.HTTPError as error:
                said = error.read().decode("utf-8", "replace")[:300]
                if error.code in (400, 422) and self.plain < 2:   # some servers do not know every extra: leave them out one by one
                    self.plain += 1
                    continue
                if error.code in (400, 401, 403, 404, 422):
                    raise Refused(f"the model server at {self.url} refused ({error.code}): {said}") from None
                say(f"  the model server said {error.code}")
                return {}
            except (OSError, ValueError) as error:
                if isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError):
                    return {"slow": True}
                say(f"  the model server at {self.url} did not answer: {error}")
                return {}

    def chat(self, messages, tries=4, patience=900):
        """One request. After a crash or an empty answer it is asked again. A model that got lost in thought is told to answer at once."""
        effort, answered = "low", False
        for attempt in range(tries):
            reply = self.ask(messages, effort, patience)
            try:
                choice = reply["choices"][0]
                answered, text = True, choice["message"]["content"]
                if text and text.strip() and choice.get("finish_reason") != "length":   # a cut-off answer is no answer
                    return text.strip()
            except (KeyError, IndexError, TypeError):
                pass
            if reply.get("stuck"):
                answered, effort = True, "none"
                say(f"  the model went round in circles, stopped after {reply['stuck']:.0f} s (try {attempt + 1} of {tries}); asking again")
            elif reply.get("slow") or answered:
                answered = True
                say(f"  the model {'thought for ' + str(patience) + ' s and' if reply.get('slow') else 'thought and'} gave no answer (try {attempt + 1} of {tries}); asking again without thinking")
                effort = "none"
            else:
                say(f"  the model server did not answer (try {attempt + 1} of {tries})")
                time.sleep(5 * (attempt + 1))
        raise (Lost if answered else RuntimeError)("the model thinks but gives no answer to this question" if answered else "the model server is not answering")

    def look(self, image, prompt, patience=240):
        """A question about one picture, or about several."""
        pictures = [base64.b64encode(Path(i).read_bytes()).decode() for i in (image if isinstance(image, (list, tuple)) else [image])]
        return self.chat([{"role": "user", "content": [{"type": "text", "text": prompt}, *(
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}} for data in pictures)]}], patience=patience)

    def bench(self, page, name):
        return Bench(self, page, name)


class Bench:
    """Where the page is tried out and rendered: its own folder on this computer, or a copy on the model's machine."""
    def __init__(self, model, page, name):
        self.model, self.page = model, Path(page)
        self.far = f"memes/qs-{name}-{time.strftime('%m%d-%H%M%S')}" if model.host else ""
        self.workers = model.workers or (8 if model.host else max(1, min(4, (os.cpu_count() or 2) // 2)))
        if self.far:
            made = model.ssh(f"mkdir -p {shlex.quote(self.far)}")
            if made.returncode:
                raise RuntimeError(made.stderr.strip())
            self.push(*sorted(self.page.iterdir()))

    def push(self, *paths):
        for path in paths if self.far else []:
            target = f"{self.model.host}:{self.far}/{Path(path).relative_to(self.page).parent}/"
            subprocess.run(["scp", "-q", "-r", "-o", "BatchMode=yes", str(path), target], check=True)

    def shoot(self, *args, timeout=1800):
        args = [str(a) for a in args]
        if self.far:
            done = self.model.ssh(f"cd {shlex.quote(self.far)} && timeout {timeout} python3 shoot.py " + " ".join(map(shlex.quote, args)))
        else:
            try:
                done = subprocess.run([sys.executable, "shoot.py", *args], cwd=self.page, capture_output=True, text=True, timeout=timeout)
            except subprocess.TimeoutExpired:
                raise RuntimeError(f"rendering took more than {timeout} s") from None
        if done.returncode:
            raise RuntimeError((done.stdout + done.stderr).strip()[-1500:])
        return done.stdout.strip()

    def fetch(self, name, target):
        """Take a finished picture or video off the bench. False if it is not there."""
        if self.far:
            return subprocess.run(["scp", "-q", "-o", "BatchMode=yes", f"{self.model.host}:{self.far}/{name}", str(target)],
                                  stderr=subprocess.DEVNULL).returncode == 0
        if not (self.page / name).exists():
            return False
        shutil.move(self.page / name, target)
        return True

    def clear(self):
        if self.far:
            self.model.ssh(f"rm -rf {shlex.quote(self.far)}")
