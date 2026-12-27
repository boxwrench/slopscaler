"""slopscaler setup: fetch what is missing, ask where the model is, and try everything once. slopscaler check: only look.
Uses nothing but the standard library until the packages are known to be there."""

import argparse
import base64
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from .server import DEFAULTS, ROOT, SETTINGS, Model, settings

MODELS = ROOT / "models"
GOOGLE = "https://storage.googleapis.com/mediapipe-models/"
WHISPER = "https://huggingface.co/Systran/faster-whisper-base.en/resolve/3d3d5dee26484f91867d81cb899cfcf72b96be6c/"
SOURCES = {
    "face_landmarker.task": GOOGLE + "face_landmarker/face_landmarker/float16/latest/face_landmarker.task",
    "pose_landmarker_full.task": GOOGLE + "pose_landmarker/pose_landmarker_full/float16/latest/pose_landmarker_full.task",
    "efficientdet_lite0.tflite": GOOGLE + "object_detector/efficientdet_lite0/float16/latest/efficientdet_lite0.tflite",
    "depth_anything_v2_small.onnx": "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/4472b7362082ad9968fee890ca0f1e5aca36b93d/onnx/model.onnx",
    **{f"whisper-base-en/{name}": WHISPER + name for name in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")},
}


def manifest(text):
    """{file: (bytes, sha256)} from the table in models/MODELS.md."""
    return {name: (int(size), digest) for name, size, digest in re.findall(r"^\| (\S+) \| (\d+) \| ([0-9a-f]{64}) \|$", text, re.M)}


def digest(path):
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def fetch(url, target, size, wanted):
    """Download one file; it only gets its name once size and checksum are right."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "slopscaler"}), timeout=60) as reply, open(part, "wb") as file:
        shutil.copyfileobj(reply, file, 1 << 20)
    if part.stat().st_size != size or digest(part) != wanted:
        part.unlink()
        raise RuntimeError(f"{target.name} is not the file it should be; it was thrown away")
    part.replace(target)


def ask(question, default=""):
    return input(f"{question}{f' [{default}]' if default else ''}: ").strip() or default


def try_model(kept):
    """The model must see: it is shown a red ball on a white ground. Returns what is wrong, or ''."""
    from PIL import Image, ImageDraw
    with tempfile.TemporaryDirectory() as folder:
        picture = Path(folder) / "ball.jpg"
        image = Image.new("RGB", (256, 256), "white")
        ImageDraw.Draw(image).ellipse((58, 58, 198, 198), fill=(220, 20, 20))
        image.save(picture)
        try:
            said = Model(SimpleNamespace(**kept)).chat([{"role": "user", "content": [
                {"type": "text", "text": "What shape is in this picture and what colour is it? Answer in one short line."},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(picture.read_bytes()).decode()}}]}],
                tries=1, tokens=2000)
        except RuntimeError as error:
            return str(error)
    return "" if "red" in said.lower() else f"it answers, but does not seem to see pictures: {said[:120]}"


def try_browser():
    sys.path.insert(0, str(Path(__file__).resolve().parent / "stage"))
    import _chrome
    folder = tempfile.mkdtemp(prefix="slopscaler-")
    try:
        child, _ = _chrome.launch_chrome(_chrome.find_chrome(), folder)
        _chrome.kill_chrome(child)
        return ""
    except RuntimeError as error:
        return str(error).splitlines()[0] + ". Install Chrome or Chromium, or set CHROME_PATH."
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def main(words):
    parser = argparse.ArgumentParser(prog="slopscaler " + words[0], description=__doc__)
    for name in ("url", "model", "key-env", "host"):
        parser.add_argument("--" + name)
    given, only_look = parser.parse_args(words[1:]), words[0] == "check"
    wrong = []

    def tell(what, fault):
        print(("  ok     " if not fault else "  WRONG  ") + what + (f": {fault}" if fault else ""), flush=True)
        if fault:
            wrong.append(what)

    print("Programs")
    for tool in ("ffmpeg", "ffprobe"):
        tell(tool, "" if shutil.which(tool) else "not installed; get ffmpeg from your package manager")
    missing = [n for n in ("mediapipe", "cv2", "numpy", "onnxruntime", "PIL", "faster_whisper") if not importlib.util.find_spec(n)]
    tell("Python packages", "missing " + ", ".join(missing) if missing else "")
    if not missing:
        tell("Chrome or Chromium", try_browser())

    print("Measuring models (about 270 MB, they run on the processor)")
    for name, (size, wanted) in manifest((MODELS / "MODELS.md").read_text()).items():
        path, fault = MODELS / name, ""
        if not path.exists() or path.stat().st_size != size or (only_look and digest(path) != wanted):
            fault = "missing or damaged"
            if not only_look:
                print(f"         fetching {name}, {size / 1e6:.0f} MB", flush=True)
                try:
                    fetch(SOURCES[name], path, size, wanted)
                    fault = ""
                except (OSError, RuntimeError) as error:
                    fault = str(error)
        tell(name, fault)

    print("The model that looks and designs")
    kept = settings()
    for name in ("url", "model", "key_env", "host"):
        if getattr(given, name) is not None:
            kept[name] = getattr(given, name)
    if given.url:
        kept["host"] = ""
    if not only_look and sys.stdin.isatty() and not (given.url or given.host or given.model):
        print("Any server that speaks the OpenAI chat format and has a model that can see pictures.\n"
              "Pictures from your clips are sent there, so with a hosted API they leave this computer.")
        if not kept["host"]:
            kept["url"] = ask("Address, up to /v1", kept["url"])
            kept["key_env"] = ask("Name of the environment variable with the API key, or Enter for none", kept["key_env"])
        kept["model"] = ask("Name of the model", kept["model"])
    if not only_look:
        SETTINGS.write_text(json.dumps({k: v for k, v in kept.items() if v != DEFAULTS[k] or k in ("url", "model")}, indent=2) + "\n")
    where = f"{kept['model'] or 'no name given'} at {kept['host'] or kept['url']}"
    tell(where, "no model chosen; run `slopscaler setup`" if not kept["model"] else "" if missing else try_model(kept))
    print("\nReady: slopscaler my-clip.mp4 --about \"who is who, and what must come across\"" if not wrong else
          f"\nNot ready yet: {len(wrong)} thing(s) to put right.")
    return 1 if wrong else 0
