"""Action: who runs, jumps, is lifted, falls or fights, and when.

Body tracking loses people who move fast, cross each other or leave the floor. So when the idea of a clip is something people DO, the model
follows the main people through every wide shot, four moments at a time, and the app plays the moves between those moments.
A beat is one person at one moment: {"t", "box", "pose", "faces", "legs"}."""

import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from statistics import median

POSES = ("stand", "walk", "run", "jump", "lifted", "carried", "lifting", "hug", "hit", "fall", "sit", "crouch", "lie")
MOVES = ("walk", "run", "jump", "lifted", "carried", "lifting", "hit", "fall")   # these need more than a standing figure
WORDS = (r"run|running|runs|ran|chas\w+|leap\w*|jump\w*|lift\w*|rais(?:e|es|ing)|catch\w*|carr(?:y|ies|ying)|danc\w+|fight\w*|punch\w*|hit(?:s|ting)?|kick\w*|slap\w*|push\w*|shov\w+"
         r"|tackl\w+|wrestl\w+|grab\w*|throw\w*|fall(?:s|ing)?|trip\w*|div(?:e|es|ing)|climb\w*|spin\w*|flip\w*|swing\w*|storm\w*|charg(?:e|es|ing)|lung\w+|attack\w*|march\w*|skat\w+")

LINE = """box: the whole visible body with arms and legs, [left, top, right, bottom] as fractions of the picture from 0 to 1.
pose, exactly one of: stand, walk, run, jump (leaving the floor), lifted (held up in the air, the body stretched out flat), carried (held upright
off the floor by somebody), lifting (arms up, holding somebody above), hug, hit (punching, pushing or grabbing somebody), fall, sit, crouch, lie (on a
floor, bed or couch).
faces: left, right, viewer or away (we see the back of the head). legs: true only if the knees and feet can be seen."""

FOLLOW = """These {count} numbered stills are moments of ONE film shot, in order of time, {step:.1f} seconds apart.
The scene: {spine}
{cast}{wish}Follow these people through the stills. Use the order of time: somebody who runs, jumps or is lifted moves on from still to still.
For every still, and for each of them who can be seen in it, even partly or from behind, write one line of JSON and nothing else:
{{"still": 1, "who": "A", "box": [0.1, 0.2, 0.3, 0.9], "pose": "stand", "faces": "right", "legs": true}}
{line}
Fractions are of THAT still, not of the whole picture. Leave out a person who cannot be seen in a still. Answer at once, rough boxes are fine."""


def called_for(*texts):
    return bool(re.search(rf"\b(?:{WORDS})\b", " ".join(t or "" for t in texts).lower()))


def beat(row, t, letters):
    """One line of the model as (letter, beat), or None if it makes no sense."""
    try:
        box = [min(1., max(0., float(v))) for v in row["box"]]
    except (KeyError, TypeError, ValueError):
        return None
    if len(box) != 4 or box[2] - box[0] < .015 or box[3] - box[1] < .04 or row.get("who") not in letters:
        return None
    return row["who"], {"t": round(t, 3), "box": box, "pose": row["pose"] if row.get("pose") in POSES else "stand",
                        "faces": row["faces"] if row.get("faces") in ("left", "right", "away") else "viewer", "legs": row.get("legs") is True}


def lines(text):
    for line in re.findall(r"\{[^{}]*\}", text):
        try:
            yield json.loads(line)
        except ValueError:
            continue


def moments(start, end, most=.8):
    """Times spread through a shot, close enough together that nobody can run through the picture unseen; in fours."""
    count = 4 * max(1, math.ceil((end - start) / most / 4))
    step = (end - start) / count
    return [round(start + step * (i + .5), 3) for i in range(count)], step


def follow(clip, jobs, cast, spine, model, checks, aspect, wish=""):
    """Let the model follow the cast through shots. jobs: {shot index: (start, end)}; cast: {letter: description}.
    Returns {shot index: {letter: [beat]}}."""
    from .movie import grab, noted, sheet
    size = (640, round(640 / aspect / 2) * 2)
    asks = []
    for index, (start, end) in jobs.items():
        times, step = moments(start, end)
        for part in range(0, len(times), 4):
            some = times[part:part + 4]
            board = sheet([grab(clip, t, checks / f"act-{index}-{part + i}.jpg", size=size) for i, t in enumerate(some)], checks / f"acts-{index}-{part}.jpg", 2)
            asks.append((index, some, board, FOLLOW.format(count=len(some), step=step, spine=spine, line=LINE, cast="".join(f"{c} is {d}\n" for c, d in cast.items()),
                         wish=f"The owner saw a first version and said this was wrong, so look for it: {wish}\n" if wish else ""), checks / f"acts-{index}-{part}.txt"))
    with ThreadPoolExecutor(max(1, int(getattr(model, "together", 1) or 1))) as crew:
        answers = list(crew.map(lambda a: noted(model, a[2], a[3], a[4], ""), asks))
    found = {}
    for (index, some, *_), text in zip(asks, answers):
        for row in lines(text):
            number = row.get("still")
            if isinstance(number, int) and 1 <= number <= len(some) and (read := beat(row, some[number - 1], cast)):
                beats = found.setdefault(index, {}).setdefault(read[0], [])
                if all(b["t"] != read[1]["t"] for b in beats):
                    beats.append(read[1])
    return {i: {who: sorted(beats, key=lambda b: b["t"]) for who, beats in people.items()} for i, people in found.items()}


def lively(people):
    """Whether a shot needs the acting: somebody leaves the floor, runs or fights, or crosses a good part of the picture."""
    for beats in people.values():
        middles = [(b["box"][0] + b["box"][2]) / 2 for b in beats]
        if any(b["pose"] in MOVES and b["pose"] != "walk" for b in beats) or (max(middles) - min(middles) > .25 and len(beats) > 2):
            return True
    return False


# ---- how the moves look. Lengths are in torsos: shoulders (0, 0), hips one below; x goes the way the person faces, y goes up.
def figure(pose, t, faces):
    """{joint: (forward, sideways, up)} for shoulders 11 12, elbows, wrists, hips, knees, ankles, and the head as 0."""
    wave = lambda speed, shift=0.: math.sin(2 * math.pi * (speed * t + shift))
    f = {0: (0, 0, 1)}
    for i, s in ((0, -1), (1, 1)):
        half = i / 2
        shoulder, elbow, wrist, hip, knee, ankle = (0, s, 0), (.05, 1.2 * s, -.55), (.15, 1.1 * s, -1.05), (0, .6 * s, -1), (.02, .65 * s, -1.95), (0, .65 * s, -2.9)
        if pose in ("run", "walk"):
            much, speed = (1, 1.6) if pose == "run" else (.5, .9)
            swing, lifted, lean, hop = wave(speed, half), max(0, wave(speed, half + .25)), .28 * much, .1 * much * abs(wave(speed))
            shoulder, hip = (lean, s, hop), (0, .6 * s, -1 + hop)
            elbow, wrist = (lean - .5 * swing * much, 1.1 * s, -.5 + hop), (lean + .45 * much - .8 * swing * much, 1. * s, -.55 * much - .9 * (1 - much) + hop + .25 * much * -swing)
            knee = (.75 * swing * much, .6 * s, -1.85 + .25 * lifted * much + hop)
            ankle = (.95 * swing * much - .55 * lifted * much, .6 * s, -2.8 + .75 * lifted * much + hop)
        elif pose == "jump":
            shoulder, elbow, wrist, knee, ankle = (.3, s, 0), (.8, 1.1 * s, .5), (1.2, 1. * s, 1.1), (-.15, .6 * s, -1.8), (-.8 + .3 * i, .6 * s, -2.3)
        elif pose == "lifted":   # flat in the air, arms out like wings, legs straight behind
            sway = .06 * wave(.4)
            shoulder, elbow, wrist = (0, .5 * s, 0), (.55, 1.3 * s, .45 + sway), (1.15, 1.5 * s, .85 + sway)
            hip, knee, ankle = (-1, .4 * s, -.12), (-1.95, .35 * s, -.08), (-2.85, .3 * s, .1 + sway)
        elif pose == "carried":
            elbow, wrist, knee, ankle = (.5, .9 * s, -.4), (.9, .6 * s, -.6), (.35, .5 * s, -1.75), (-.3, .5 * s, -2.4)
        elif pose == "lifting":
            elbow, wrist = (.1, 1.3 * s, .75), (.1, 1. * s, 1.5)
        elif pose == "hug":
            elbow, wrist = (.5, .9 * s, -.45), (.95, .4 * s, -.35 - .3 * i)
        elif pose == "hit":
            jab = max(0, wave(1.4, half))
            shoulder, elbow, wrist = (.25, s, 0), (.45 + .4 * jab, 1.1 * s, -.35), (.6 + 1. * jab, .8 * s, -.2 + .2 * jab)
            knee, ankle = (.35 * s, .65 * s, -1.85), (.5 * s, .65 * s, -2.8)
        elif pose == "fall":
            f[0] = (-.75, 0, .7)
            shoulder, elbow, wrist = (-.7, s, 0), (-.3, 1.3 * s, .5), (.3, 1.4 * s, .9)
            hip, knee, ankle = (0, .6 * s, -.75), (.75, .6 * s, -1.1 + .2 * wave(2, half)), (1.4, .6 * s, -1.2 + .4 * wave(2, half))
        elif pose == "sit":
            elbow, wrist, knee, ankle = (.2, 1.1 * s, -.5), (.6, .8 * s, -.85), (.85, .7 * s, -1.15), (.85, .7 * s, -2.)
        elif pose == "crouch":
            shoulder, elbow, wrist = (.35, s, 0), (.6, 1.1 * s, -.6), (.8, .8 * s, -1.1)
            knee, ankle = (.7, .7 * s, -1.2), (.1, .7 * s, -1.9)
        for joint, spot in zip((11, 13, 15, 23, 25, 27), (shoulder, elbow, wrist, hip, knee, ankle)):
            f[joint + i] = spot
    if pose == "lifted":
        f[0] = (.6, 0, .8)
    side = {"left": -1, "right": 1}.get(faces, 0)
    wide = .2 if side else .42   # seen from the side, shoulders are close together
    # somebody who faces the viewer moves forward towards us, which cannot be seen: a little of it is shown sideways
    flat = side or (.9 if pose in ("lifted", "fall") else .15)
    return {joint: (x * flat + z * wide, y) for joint, (x, z, y) in f.items()}


def scale(b, aspect):
    """How long a torso is at this beat, as a fraction of the picture's height."""
    wide, tall = (b["box"][2] - b["box"][0]) * aspect, b["box"][3] - b["box"][1]
    if b["pose"] == "lifted":
        return max(wide / 4.4, tall / 4.4)
    if b["pose"] in ("sit", "crouch"):
        return tall / 3.3 if b["legs"] else tall / 2.4
    if b["pose"] == "lifting" and b["legs"]:
        return tall / 4.6
    return tall / 4.15 if b["legs"] else min(tall / 2.4, max(tall / 3.6, wide / 1.6))


def anchor(b, size, aspect):
    """Where the shoulders are, in fractions of the picture."""
    x, y = (b["box"][0] + b["box"][2]) / 2, (b["box"][1] + b["box"][3]) / 2
    if b["pose"] == "lifted":
        return x + {"left": -1}.get(b["faces"], 1) * .85 * size / aspect, y
    return x, b["box"][1] + 1.25 * size


ease = lambda w: w * w * (3 - 2 * w)
mix = lambda a, b, w: a + (b - a) * w


def perform(people, start, end, aspect, fps=24):
    """Beats of everybody in one shot as keys for the stage: {letter: [{"t", "box", "joints", "act", "size", "z"}]}."""
    ready = {}
    for who, beats in people.items():
        raw = [scale(b, aspect) for b in beats]
        whole = median(raw)
        near = [median(raw[max(0, i - 1):i + 2]) for i in range(len(raw))]   # one bad box must not make somebody swell up
        ready[who] = [{**b, "size": min(1.5 * whole, max(.67 * whole, n))} for b, n in zip(beats, near)]
    for beats in ready.values():   # whoever holds somebody up is no dwarf beside them, and stands right under them
        for b in beats:
            above = [o for others in ready.values() if others is not beats for o in others if o["t"] == b["t"] and o["pose"] in ("lifted", "carried")]
            if b["pose"] == "lifting" and above:
                b["size"], b["up"] = max(b["size"], .85 * above[0]["size"]), above[0]
    for beats in ready.values():
        for b in beats:
            b["at"] = anchor(b, b["size"], aspect)
    for beats in ready.values():
        for b in beats:
            if up := b.pop("up", None):
                side = {"left": -1}.get(up["faces"], 1) if up["pose"] == "lifted" else 0
                b["at"] = (up["at"][0] - side * .8 * up["size"] / aspect, max(b["at"][1], up["at"][1] + (.15 if side else .9) * up["size"] + 1.45 * b["size"]))
    played = {}
    for who, beats in ready.items():
        gap = median([b["t"] - a["t"] for a, b in zip(beats, beats[1:])] or [.8])
        keys = []
        for n in range(int((end - start) * fps) + 1):
            t = start + n / fps
            i = max(0, sum(b["t"] <= t for b in beats) - 1)
            a, b = beats[i], beats[min(i + 1, len(beats) - 1)]
            if t < beats[0]["t"] - 1.2 * gap or t > beats[-1]["t"] + 1.2 * gap or (a["t"] < t < b["t"] and b["t"] - a["t"] > 2.6 * gap + .01):
                continue   # not in the picture
            w = min(1, max(0, (t - a["t"]) / (b["t"] - a["t"]))) if b is not a else 0
            over = ease(min(1, max(0, (w - .25) / .5)))   # the move changes in the middle, the place changes all the way
            size = mix(a["size"], b["size"], ease(w))
            old, new = figure(a["pose"], t, a["faces"]), figure(b["pose"], t, b["faces"])
            x, y = mix(a["at"][0], b["at"][0], w), mix(a["at"][1], b["at"][1], w)
            joints = [[round(x, 4), round(y, 4), 1] for _ in range(33)]
            for joint in old:
                (x0, y0), (x1, y1) = old[joint], new[joint]
                joints[joint] = [round(x + mix(x0, x1, over) * size / aspect, 4), round(y - mix(y0, y1, over) * size, 4), 1]
            joints[7] = joints[8] = joints[0]
            now = b if over > .5 else a
            keys.append({"t": round(t, 3), "box": [round(mix(p, q, w), 4) for p, q in zip(a["box"], b["box"])], "joints": joints, "size": round(size, 4), "played": True,
                         "act": {"pose": now["pose"], "faces": now["faces"], "glasses": None, "legs": True}})
        if keys:
            played[who] = keys
    return played


def shares(a, b):
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return max(0, w) * max(0, h) / max(1e-6, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))


def cast_shot(shot, people, aspect):
    """Put the played people into a shot, in place of what the tracker made of them. Strangers who stand in their way go: the action must be seen."""
    keys = perform(people, shot["start"], shot["end"], aspect)
    boxes = [b["box"] for beats in people.values() for b in beats]
    extras = [p for p in shot["people"] if not p.get("who") and any(k.get("joints") for k in p["keys"])
              and all(shares(p["keys"][len(p["keys"]) // 2]["box"], box) < .2 for box in boxes)]
    others = [p for p in shot["people"] if p.get("who") and p["who"] not in keys]
    floor = max([k.get("z", 0) for p in extras + others for k in p["keys"]], default=0) + 2
    old = {p["who"]: p for p in shot["people"] if p.get("who")}
    actors = []
    for rank, who in enumerate(sorted(keys, key=lambda w: any(b["pose"] == "lifted" for b in people[w]))):   # whoever is held up is drawn in front
        for key in keys[who]:
            key["z"] = floor + 1.6 * rank
        actors.append({**{k: v for k, v in old.get(who, {}).items() if k in ("plain", "tall", "notes", "note", "pid")}, "who": who, "legs": True, "keys": keys[who],
                       "beats": [{k: b[k] for k in ("t", "box", "pose", "faces", "legs")} for b in people[who]]})
    shot["people"] = extras + others + actors
    return shot
