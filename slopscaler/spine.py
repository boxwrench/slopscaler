"""The spine of a clip: the one idea that has to survive the remake, and what a viewer must see to get it."""
import json
import re
import subprocess
from pathlib import Path

import numpy as np

KINDS = ("water", "rain", "snow", "smoke", "steam", "fire")

ASK = """These numbered stills are {what} of one short film clip, in order. The clip will be remade as a crude toy
cartoon with the original sound. Most details may go wrong, but the SPINE must survive: the one idea that makes the clip worth watching.
{heard}First work out for yourself what each place is for, what is going on there that would be odd in real life, and what is wet, falling,
running, smoking or burning, even if it is hard to see in a still.
Do not think at length. Then imagine somebody who watches the remake with the sound OFF and has never seen the clip. What must they SEE to get the idea?
Things that can be seen, not words that are said. Answer in exactly this form, short plain lines:
SPINE: one sentence: who does what, where, and why it is funny, tense or touching
MUST: one visible thing, most important first (3 to 5 of these lines). If somebody uses a weapon or tool, say who holds what: that is the first thing to go wrong
FREE: one thing that may be wrong without harm (up to 3 of these lines)
WHO: name or short label | how they look: age, build, hair, clothes, anything odd | what they do in the scene
Give one WHO line for each person the idea needs, 1 to 6 of them, most important first, even if small or far away. No other people.
Every WHO line is exactly ONE person: two friends who sit together are two lines."""

APART = "\nLast time you put two people into one WHO line ({name}). Give each of them a line of their own."

MOVING = """These numbered stills are the shots of one short film clip, in order.
The idea of the clip: {spine}
{heard}Which moving stuff belongs in these places while this happens? Choose from: water (a stream from a tap, shower or pipe), rain, snow
(falling), smoke, steam, fire. Look closely: moving stuff is thin, pale
and easily missed in a still, so also go by its traces on people and things, and by what is said. Do not add anything that is not
happening: what already lies on the ground is not falling.
For each still answer one line, and nothing else:
STILL 1: none
STILL 2: water {{"x": 0.5, "top": 0.1, "bottom": 0.9, "width": 0.1}}
Do not think at length. x is its middle, top and bottom its upper and lower end, width its width, as fractions of that still."""

OBJECT = """These numbered stills are moments of one short film clip, in order of time.
The idea of the clip: {spine}
Is there ONE loose object that the idea depends on: something held, passed, thrown, eaten, read or fought over? Not clothes, furniture,
a building or anything that never moves. If there is none, answer only: OBJECT: none
Otherwise find its middle in every still. Do not think at length. Answer in exactly this form and nothing else:
OBJECT: {{"name": "cup", "shape": "ball" or "box" or "stick" or "disc" or "bottle", "color": "#hex", "size": 0.1}}
STILL 1: {{"x": 0.5, "y": 0.5, "size": 0.1}}
STILL 2: hidden
size is its longest side as a fraction of the height of that still: large in a close-up, small in a wide picture. x and y are fractions of that still,
left 0 to right 1, top 0 to bottom 1. Say hidden only if no part of it can be seen."""
SHAPES = ("ball", "box", "stick", "disc", "bottle")

CHECK = """These numbered stills are from a crude silent toy cartoon, in order. It should get this idea across: {spine}
Several stills may come from one shot; what is done in the cartoon is done over time, so judge them together. Crude shapes are fine. For each line below, answer with its number and yes or no, and if no, what is missing, in a few words:
{must}"""

SEEN = """These numbered stills are from a silent toy cartoon, in order. In one or two plain sentences: what is going on, where, and what is
funny, tense or touching about it? Say only what you can see."""


def hear(clip, models, target):
    """What is said in the clip, one line per phrase, kept in a file. Empty if there is no speech, or no model for it."""
    folder = Path(models) / "whisper-base-en"
    if not target.exists():
        lines = []
        if folder.exists():
            from faster_whisper import WhisperModel
            ears = WhisperModel(str(folder), device="cpu", compute_type="int8", cpu_threads=4, local_files_only=True)
            sound = subprocess.run(["ffmpeg", "-v", "error", "-i", str(clip), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                                   capture_output=True).stdout   # its own reader does not work with the current PyAV
            parts = ears.transcribe(np.frombuffer(sound, np.float32), language="en", vad_filter=True,
                                    condition_on_previous_text=False)[0] if sound else []
            lines = [f"{p.start:.1f} {p.text.strip()}" for p in parts if p.text.strip() and p.no_speech_prob < .7]
        target.write_text("\n".join(lines) + "\n")
    return [line.split(" ", 1)[1] for line in target.read_text().splitlines() if " " in line]


def told(about):
    """The owner's own summary. It outranks whatever the model makes of the pictures."""
    return ("The person who chose this clip says what it is about: \"" + about.strip() + "\"\nThat is right even where a still seems to say "
            "otherwise. Keep its meaning in your answer and make sure everybody and everything it mentions is there.\n") if about and about.strip() else ""


def said(heard):
    return "What is said in the clip, as heard by a machine, so some words may be wrong: " + " / ".join(heard) + "\n" if heard else ""


def parse(text):
    """{"spine", "must", "free"} from the answer."""
    def lines(word):
        return [m.strip(" *") for m in re.findall(rf"^[\s*\-]*{word}[\s*]*:[\s*]*(.+)$", text, re.M)]
    must = [re.fullmatch(r"(.*?)(?:\s*\|\s*((?:(?:place\s*)?S\d+[\s,;and]*)+))?\.?", line, re.I).groups() for line in lines("MUST")[:5]]   # "a thing | S1, S2"
    return {"spine": next(iter(lines("SPINE")), ""), "must": [m.strip() for m, _ in must], "where": [re.findall(r"S\d+", (w or "").upper()) for _, w in must], "free": lines("FREE")[:3],
            "cast": [([part.strip() for part in line.split("|")] + ["", ""])[:3] for line in lines("WHO")[:6]]}


def joined(cast):
    """The first name in the cast that stands for two people, or ""."""
    return next((name for name, _, _ in cast if re.search(r"\band\b|&|\+", re.split(r"\b(?:with|in|wearing)\b", name)[0])), "")


def dead(name, look):
    """Whether this member of the cast is a body that must not get up. The widow of a dead man is not."""
    return bool(re.match(r"(?:the )?(?:dead|deceased|corpse|cadaver)\b(?!-)", name.lower()) or re.search(r"\b(?:corpse|cadaver)$", name.lower())
                or re.search(r"\blying (?:still|dead)\b|^(?:dead|corpse|cadaver)\b(?!-)", look.lower()))


# an effect is only looked for if the idea speaks of it; asked freely, the model sees rain in film grain
WORDS = {"water": r"water|shower|tap|drip|soak|wet|drench|bath|fountain|hose|pour", "rain": r"rain|storm|downpour", "snow": r"snowing|snowfall|snowstorm|blizzard|falling snow",
         "smoke": r"smok|cigar|pipe", "steam": r"steam|boiling|kettle", "fire": r"fires?\b|flame|burn|blaz|bonfire"}


def called_for(about, spine):
    text = " ".join([about or "", spine["spine"], *spine["must"]]).lower()
    return {kind for kind, words in WORDS.items() if re.search(rf"\b(?:{words})", text)}


def moving(text, count):
    """{shot index: [effect]} from the STILL lines. Anything that is not a known effect in a known shot is dropped."""
    found = {}
    for number, rest in re.findall(r"STILL\s*(\d+)[\s*]*:(.+)", text):
        for kind, numbers in re.findall(r"(\w+)\s*(\{[^}]*\})", rest):
            try:
                e = json.loads(numbers)
                x, top, bottom, width = (min(1., max(0., float(e[k]))) for k in ("x", "top", "bottom", "width"))
            except (ValueError, KeyError, TypeError):
                continue
            if kind in KINDS and 1 <= int(number) <= count and bottom - top > .05:
                found.setdefault(int(number) - 1, []).append({"kind": kind, "x": x, "top": top, "bottom": bottom, "width": max(.03, width)})
    return found


def handled(text, times, shots):
    """The key object as {"name", "shape", "color", "size", "keys": {shot index: [{"t", "x", "y"}]}}, or None.
    times: the time of each still. In a still where it is hidden it stays on its way between the places where it was seen."""
    line = re.search(r"OBJECT[\s*]*:[\s*]*(\{[^}]*\})", text)
    try:
        thing = json.loads(line.group(1))
        thing = {"name": str(thing["name"])[:40], "shape": thing["shape"] if thing["shape"] in SHAPES else "ball",
                 "color": thing["color"] if re.fullmatch(r"#[0-9a-fA-F]{6}", str(thing["color"])) else "#cc8844",
                 "size": min(.5, max(.04, float(thing["size"]))), "keys": {}}
    except (AttributeError, ValueError, KeyError, TypeError):
        return None
    for number, spot in re.findall(r"STILL\s*(\d+)[\s*]*:[\s*]*(\{[^}]*\})", text):
        try:
            spot, t = json.loads(spot), times[int(number) - 1]
            x, y, size = float(spot["x"]), float(spot["y"]), min(.5, max(.04, float(spot.get("size", thing["size"]))))
        except (ValueError, KeyError, TypeError, IndexError):
            continue
        shot = next((i for i, s in enumerate(shots) if s["start"] - 1e-6 <= t < s["end"]), None)
        if shot is not None and 0 <= x <= 1 and 0 <= y <= 1:
            thing["keys"].setdefault(shot, []).append({"t": round(t, 3), "x": x, "y": y, "size": size})
    return thing if thing["keys"] else None


def reminder(spine, place=""):
    """What the builder of a place is told: which of its things carry the idea. Only what was seen in this place may be built in it."""
    if not spine or not spine["spine"]:
        return ""
    where = spine.get("where") or []
    here = [m for i, m in enumerate(spine["must"]) if not any(where) or not (i < len(where) and where[i]) or place in where[i]]
    return ("\n\nBuild ONLY things from the description above. " + ("What a viewer must see in this place: " + "; ".join(here) + ".\nIf a thing in the description "
            "is part of that, make it big and obvious. If the description does not list it, it is somewhere else: do not add it. " if here else "") + "Leave the people to somebody else. Water, rain, snow, smoke and fire are added by the app: do not build them.")
