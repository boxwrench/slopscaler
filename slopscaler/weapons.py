"""What people hold: who has the sword and who the gun, when a shot is fired, and what is in people's hands before the story is written.

A summary made from one picture per shot misses what is quick, and a loose object floats beside people. So hands get a look of their own, several
moments per shot, and what they hold is drawn in them."""
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

import numpy as np

KINDS = {"gun": r"guns?|pistols?|revolvers?|handguns?|firearms?", "rifle": r"rifles?|shotguns?|muskets?|machine guns?",
         "blade": r"swords?|sabers?|sabres?|scimitars?|blades?|machetes?|katanas?|knife|knives|daggers?|cutlass(?:es)?",
         "whip": r"whips?|lasso|coiled rope", "stick": r"clubs?|(?:baseball |cricket )?bats?|canes?|staffs?|batons?|sticks?|poles?|spears?|axes?|axe|hammers?|crowbars?"}
FIRES = ("gun", "rifle")

HANDS = """These {count} numbered stills are moments of one film clip, in order of time, {step:.1f} seconds apart or less.
{about}{bang}Look at the HANDS and at what happens from still to still. Things in hands are small, thin or blurred when they move: look closely, and name each thing exactly. A sword, a
gun, a whip and a stick are not the same thing: a long shiny or curved blade is a sword, a coil of cord or leather is a whip. For every still one short line, nothing else:
STILL 1: who (by clothes) holds what in the hands and does what with it; who has fallen or lies on the ground
Leave out the crowd. Only what can be seen, no guesses. Do not think at length."""


def kinds(text):
    """The things worth drawing in a hand, in the order they are named: ["gun", "whip"]."""
    if not isinstance(text, str):
        return []
    spots = {kind: m.start() for kind, words in KINDS.items() if (m := re.search(rf"\b(?:{words})\b", text.lower()))}
    if "rifle" in spots:
        spots.pop("gun", None)
    return sorted(spots, key=spots.get)[:2]


def bangs(clip, least=3., most=3, loud=.5):
    """Times of sudden loud noises, in order. A drum solo is loud all along and gives next to none."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(clip), "-vn", "-ac", "1", "-ar", "8000", "-f", "f32le", "-"], capture_output=True).stdout
    return sudden(np.frombuffer(raw[:len(raw) // 4 * 4], np.float32), 8000, least, most, loud)


def sudden(sound, rate, least=3., most=3, part=.5):
    n = rate // 20
    if len(sound) < 10 * n:
        return []
    loud = np.sqrt((sound[:len(sound) // n * n].reshape(-1, n) ** 2).mean(1))
    jump = [(loud[i] / (loud[i - 6:i].mean() + .01), i) for i in range(6, len(loud)) if loud[i] > part * loud.max()]
    found = []
    for much, i in sorted(jump, reverse=True):
        if much >= least and all(abs(i - j) > 10 for j in found) and len(found) < most:
            found.append(i)
    return sorted(round(i / 20, 2) for i in found)


FIRED = """These 4 numbered stills are one moment of a film, from {before:.1f} s before to {after:.1f} s after a sudden loud noise in the sound.
{about}{cast}{speech}Is this noise a GUN BEING FIRED? Say yes only if the stills fit it: a gun points at somebody or comes up, there is a flash or smoke, or somebody jerks, falls or doubles
up as if hit. If they only talk or shout and the gun hangs down or cannot be seen, it is a voice: say no. Do not think at length. Answer with one line and nothing else:
FIRED: yes or no | letter of who fires, or none | letter of who is hit, or none"""


WHICH = """These numbered stills belong to {count} moments of one film clip; at each there is a sudden loud noise. Each row is one moment, just before and just after the noise:
{rows}
{about}{cast}At which of these moments is a gun really FIRED? Somebody who shouts while the gun comes up is no shot. After a real shot somebody is hurt, falls or doubles up, and
what the owner says about the order of things fits. Do not think at length. Answer with one line and nothing else, the letters of the moments that are shots, or none:
SHOTS: P, Q"""


def shot_with_a_gun(*texts):
    return bool(set(FIRES) & {k for t in texts for k in kinds(t)}) or any(re.search(r"\b(?:shoots?|shot (?:him|her|them|dead|down)|gunshots?|gunfire)\b", (t or "").lower()) for t in texts)


def fired(clip, model, checks, aspect, cast, about="", heard=()):
    """The noises that are gunshots, looked at one by one: a shout is as sudden as a shot. [{"t", "by", "hit"}]; heard: [(time, words)]."""
    from .movie import grab, noted, sheet
    size, asks = (480, round(480 / aspect / 2) * 2), []
    for n, t in enumerate(bangs(clip, most=12, loud=.3)):
        board = sheet([grab(clip, t + d, checks / f"bang-{n}-{i}.jpg", size=size) for i, d in enumerate((-.5, -.1, .15, .5))], checks / f"bang-{n}.jpg", 2)
        near = [f"{at:.1f} s: {words}" for at, words in heard if t - 3 < at < t + 1.5]
        asks.append((t, board, FIRED.format(before=.5, after=.5, about=about, cast="".join(f"{c} is {d}\n" for c, d in cast.items()),
                     speech=f"The noise is at {t:.1f} s. Said around it, as heard by a machine: {' / '.join(near)}\n" if near else ""), checks / f"bang-{n}.txt"))
    with ThreadPoolExecutor(max(1, int(getattr(model, "together", 1) or 1))) as crew:
        answers = list(crew.map(lambda a: noted(model, a[1], a[2], a[3], ""), asks))
    found = []
    for (t, *_), text in zip(asks, answers):
        if line := re.search(r"FIRED[\s*]*:[\s*]*yes\W*\|\s*\**(\w+)\W*\|\s*\**(\w+)", text, re.I):
            by, hit = (who if who in cast else None for who in line.groups())
            found.append({"t": t, "by": by, "hit": hit if hit != by else None})
    if 1 < len(found) <= 6:   # side by side it is plainer which one is only a shout
        near = lambda t: " / ".join(words for at, words in heard if t - 3 < at < t + .5)
        marks = [chr(80 + i) for i in range(len(found))]
        rows = "\n".join(f"{m}: stills {3 * i + 1} to {3 * i + 3}, noise at {f['t']:.1f} s" + (f", said just before or during it: {said}" if (said := near(f["t"])) else "") for i, (m, f) in enumerate(zip(marks, found)))
        board = sheet([grab(clip, f["t"] + d, checks / f"bang-which-{i}-{k}.jpg", size=size) for i, f in enumerate(found) for k, d in enumerate((-.15, .3, .9))], checks / "bang-which.jpg", 3)
        text = noted(model, board, WHICH.format(count=len(found), rows=rows, about=about, cast="".join(f"{c} is {d}\n" for c, d in cast.items())), checks / "bang-which.txt", "")
        if line := re.search(r"SHOTS[\s*]*:([^\n]*)", text):
            sure = [f for m, f in zip(marks, found) if re.search(rf"\b{m}\b", line.group(1))]
            found = sure or ([] if "none" in line.group(1).lower() else found)
    return found


def times(shots, shown, noises, most=24):
    """Moments spread over the shots by their length, about one a second, and one just after each sudden noise."""
    some = [shots[i] for i in shown]
    total = sum(s["end"] - s["start"] for s in some)
    many = min(most, max(len(some), 8, round(total)))
    spread = [round(s["start"] + (s["end"] - s["start"]) * (k + .5) / count, 3) for s in some
              for count in [max(1, round(many * (s["end"] - s["start"]) / total))] for k in range(count)]
    extra = [round(t + .06, 3) for t in noises if any(s["start"] <= t < s["end"] - .1 for s in some)]
    return sorted([t for t in spread if all(abs(t - e) > .15 for e in extra)] + extra)


def hands(clip, shots, shown, noises, model, checks, aspect, about=""):
    """A look at hands and events before the story is written: plain lines with their times, or ""."""
    from .movie import grab, noted, sheet
    every, size = times(shots, shown, noises), (640, round(640 / aspect / 2) * 2)
    asks = []
    for part in range(0, len(every), 4):
        some = every[part:part + 4]
        board = sheet([grab(clip, t, checks / f"hand-{part + i}.jpg", size=size) for i, t in enumerate(some)], checks / f"hands-{part}.jpg", 2)
        loud = [i + 1 for i, t in enumerate(some) if any(0 <= t - n < .1 for n in noises)]
        step = max([b - a for a, b in zip(some, some[1:])] or [1])
        asks.append((some, board, HANDS.format(count=len(some), step=step, about=about, bang=f"At still {loud[0]} there is a sudden loud noise in the sound.\n" if loud else ""), checks / f"hands-{part}.txt"))
    with ThreadPoolExecutor(max(1, int(getattr(model, "together", 1) or 1))) as crew:
        answers = list(crew.map(lambda a: noted(model, a[1], a[2], a[3], ""), asks))
    lines = []
    for (some, *_), text in zip(asks, answers):
        for number, rest in re.findall(r"STILL\s*(\d+)[\s*]*:[\s*]*([^\n]+)", text):
            if 1 <= int(number) <= len(some):
                t = some[int(number) - 1]
                shot = next((i + 1 for i, s in enumerate(shots) if s["start"] <= t < s["end"]), 0)
                noise = " (a sudden loud noise here)" if any(0 <= t - n < .1 for n in noises) else ""
                lines.append(f"{t:.1f} s, shot {shot}{noise}: {rest.strip(' *')[:260]}")
    return "\n".join(lines)


def told(lines):
    return (f"Somebody followed the hands and events of the clip moment by moment. Quick things are in this list that no single still shows, so trust it for who holds "
            f"what and for what happens in which order:\n{lines}\n") if lines else ""


def arm(found, shots, fires=()):
    """Make what the model saw still by still hang together. found: {shot index: {letter: [beat]}}.
    A thing does not leave a hand because one still is blurred; whoever swings or aims has the thing for it; a gun that is fired is aimed.
    fires: what fired() found."""
    owns = {}
    for people in found.values():
        for who, beats in people.items():
            for b in beats:
                for kind in b.get("holds", []):
                    owns.setdefault(who, {}).setdefault(kind, 0)
                    owns[who][kind] += 1
    best = lambda who, some: max((k for k in owns.get(who, {}) if k in some), key=lambda k: owns[who][k], default=None)
    for i, people in found.items():
        for who, beats in people.items():
            for kind in {k for b in beats for k in b.get("holds", [])}:
                seen = [n for n, b in enumerate(beats) if kind in b.get("holds", [])]
                for b in beats if len(seen) * 2 >= len(beats) else beats[seen[0]:seen[-1] + 1]:
                    if kind not in b.setdefault("holds", []):
                        b["holds"].append(kind)
            for b in beats:
                fit = {"swing": ("blade", "stick", "whip"), "aim": FIRES}.get(b["pose"], ())
                if fit and not set(fit) & set(b.setdefault("holds", [])) and (kind := best(who, fit)):
                    b["holds"].append(kind)
        shot = shots[i]
        for f in fires:   # the one with the gun fires it; if two have one, the one who was seen to, or who aims
            t = f["t"]
            armed = [(who, beats) for who, beats in people.items() if beats and who == f["by"] or any(set(FIRES) & set(b.get("holds", [])) and abs(b["t"] - t) < 1.5 for b in beats)]
            if not shot["start"] <= t < shot["end"] or not armed:
                continue
            who, beats = max(armed, key=lambda a: (a[0] == f["by"], any(b["pose"] == "aim" and abs(b["t"] - t) < 1. for b in a[1])))
            near = min(beats, key=lambda b: abs(b["t"] - t))
            gun = best(who, FIRES) or "gun"
            for at in (t - .25, t + .35):   # up before the bang, and still up just after it
                if shot["start"] <= at < shot["end"]:
                    beats.append({**near, "t": round(at, 3), "pose": "aim", "holds": [gun, *(k for k in near.get("holds", []) if k != gun)][:2], **({"fired": t} if at > t else {})})
            beats[:] = sorted([b for b in beats if b["pose"] == "aim" and "fired" in b or not t - .25 < b["t"] < t + .35], key=lambda b: b["t"])
            for b in people.get(f["hit"], []) if f["hit"] != who else []:
                if b["t"] > t and b["pose"] in ("sit", "stand", "crouch"):
                    b["pose"], b["up"] = "hurt", False
        for beats in people.values():
            for b in beats:
                b["holds"] = sorted(b.get("holds", []), key=lambda k: k == "whip")[:2]   # the weapon in use goes in the first hand
    return found
