"""Change a finished remake from what the owner says about it, redoing only what the words touch."""

import base64
import json
import re
import shutil
import time
from pathlib import Path

from .spine import parse

ASK = """A toy-cartoon remake of a film scene is finished. The owner watched it and gave feedback. Turn the feedback into changes.
The idea of the scene: {spine}
The picture shows one numbered still per shot of the remake as it is now.

CHARACTERS
{cast}
PLACES
{places}
SHOTS and who is in them, with where they are in the picture
{shots}

THE OWNER SAYS: {words}

Answer only with lines of these kinds, one line per change, and nothing else:
DESIGN: letter of a character or name of a place | what to change about how it looks, in concrete shapes and colours
WHO: shot number | person number | letter of the character this person really is, or remove to take the person out
SIZE: letter | how many times bigger, for example 1.5, or 0.7 for smaller
FRONT: shot number | letter of the one who must stand in front of the others
STOP: water, rain, snow, smoke, steam or fire that must go
CANNOT: a wish that none of these lines can do, in a few words
Only change what the owner asks for. What the owner likes stays as it is: write no line for it. If a person looks like the wrong
character in one shot, that is WHO, not DESIGN."""

CHANGE = """{task}

THE MODULE AS IT IS NOW
```js
{code}```

The owner watched the film and wants this changed: {wish}
Make that change clear to see. Keep everything else exactly as it is. Output the whole changed module in one ```js block."""


def load(page):
    text = (Path(page) / "movie.js").read_text()
    return json.loads(text[text.index("{"):text.rindex(";")])


def save(page, movie):
    (Path(page) / "movie.js").write_text("export const movie = " + json.dumps(movie, separators=(",", ":")) + ";\n")


def place(person):
    x0, y0, x1, y1 = person["keys"][len(person["keys"]) // 2]["box"]
    side = "left" if x0 + x1 < .8 else "right" if x0 + x1 > 1.2 else "middle"
    tall = y1 - y0
    size = "large" if tall > .6 else "middle-sized" if tall > .35 else "small, easily overlooked"
    return f"{size}, {side}, seen for {person['keys'][-1]['t'] - person['keys'][0]['t']:.0f} s"


def listing(movie):
    lines = []
    for n, shot in enumerate(movie["shots"], 1):
        people = "; ".join(f"person {i} is drawn as {p.get('who') or 'a plain stranger with no design of his own'} ({place(p)})" for i, p in enumerate(shot["people"], 1))
        lines.append(f"shot {n}, {shot['start']:.0f} to {shot['end']:.0f} s, place {shot['set']}: {people or 'nobody'}")
    return "\n".join(lines)


def pointless(found, movie):
    """Renamings of people who already have that name: the model took the wrong person."""
    return [(n, i, who) for n, i, who in found["who"] if who != "remove" and movie["shots"][n - 1]["people"][i - 1].get("who") == who]


def understand(text, movie, letters, places):
    """The model's lines as changes; lines that name something that is not there are dropped."""
    found = {"design": {}, "who": [], "size": {}, "front": [], "stop": [], "cannot": []}
    for kind, rest in re.findall(r"^[\s*\-]*(DESIGN|WHO|SIZE|FRONT|STOP|CANNOT)[\s*]*:[\s*]*(.+)$", text, re.M):
        parts = [part.strip(" *.") for part in rest.split("|")]
        number = [int(m.group()) if (m := re.search(r"\d+", part)) else 0 for part in parts]
        shot = movie["shots"][number[0] - 1] if 1 <= number[0] <= len(movie["shots"]) else None
        if kind == "DESIGN" and len(parts) > 1 and parts[0] in [*letters, *places]:
            found["design"][parts[0]] = "; ".join(filter(None, [found["design"].get(parts[0]), " | ".join(parts[1:])]))
        elif kind == "WHO" and len(parts) > 2 and shot and 1 <= number[1] <= len(shot["people"]) and parts[2] in [*letters, "remove"]:
            found["who"].append((number[0], number[1], parts[2]))
        elif kind == "SIZE" and len(parts) > 1 and parts[0] in letters and (m := re.search(r"\d*\.?\d+", parts[1])):
            found["size"][parts[0]] = min(2.5, max(.4, float(m.group())))
        elif kind == "FRONT" and len(parts) > 1 and shot and parts[1] in letters:
            found["front"].append((number[0], parts[1]))
        elif kind == "STOP":
            found["stop"] += re.findall(r"water|rain|snow|smoke|steam|fire", rest.lower())
        elif kind == "CANNOT":
            found["cannot"].append(rest.strip())
    return found


def grown(key, by):
    """One moment of a person made bigger or smaller, standing on the same spot."""
    x, y = (key["box"][0] + key["box"][2]) / 2, key["box"][3]
    grow = lambda q: [round(x + (q[0] - x) * by, 4), round(y + (q[1] - y) * by, 4), *q[2:]]
    key["box"] = [*grow(key["box"][:2]), *grow(key["box"][2:])]
    if key.get("joints"):
        key["joints"] = [grow(q) for q in key["joints"]]
    if key.get("back"):
        key["back"] = [*grow(key["back"][:2]), *grow(key["back"][2:4]), *key["back"][4:]]


def rearrange(movie, found):
    """Put the changes that need no new design into the scene. Returns what was done, in words."""
    done, gone = [], []
    for n, i, who in found["who"]:
        people = movie["shots"][n - 1]["people"]
        if who == "remove":
            gone.append((n, people[i - 1]))
            done.append(f"shot {n}: person {i} taken out")
            continue
        for other in people:   # nobody is in a shot twice
            if other.get("who") == who:
                other["who"] = None
        people[i - 1]["who"] = who
        done.append(f"shot {n}: person {i} is {who}")
    for n, person in gone:
        shot = movie["shots"][n - 1]
        shot["people"] = [p for p in shot["people"] if p is not person]
    for who, by in found["size"].items():
        for shot in movie["shots"]:
            for person in shot["people"] if shot["wide"] else []:
                if person.get("who") == who:
                    for key in person["keys"]:
                        grown(key, by)
        done.append(f"{who}: {by:g} times the size")
    for n, who in found["front"]:
        people = movie["shots"][n - 1]["people"]
        others = [k.get("z", 0) for p in people if p.get("who") != who for k in p["keys"]]
        for person in people:
            if person.get("who") == who and others:
                for key in person["keys"]:
                    key["z"] = round(max(others) + 1.6, 3)
                done.append(f"shot {n}: {who} in front")
    for kind in dict.fromkeys(found["stop"]):
        if any(e["kind"] == kind for s in movie["shots"] for e in s["effects"]):
            for shot in movie["shots"]:
                shot["effects"] = [e for e in shot["effects"] if e["kind"] != kind]
            done.append(f"no more {kind}")
    return done


PARTS = ("cast", "sets")


def keep(out, final):
    """Set the present version aside, so that a change can be undone."""
    versions = out / "draft" / "versions"
    versions.mkdir(parents=True, exist_ok=True)
    target = versions / str(1 + max([int(p.name) for p in versions.iterdir() if p.name.isdigit()], default=0))
    target.mkdir()
    for path in final.parent.glob("*.mp4"):
        shutil.copy(path, target)
    shutil.copy(out / "assets" / "page" / "movie.js", target)
    for part in PARTS:
        shutil.copytree(out / "assets" / "page" / part, target / part)
    return target


def back(out, final):
    """Return to the version before the last change. The undone one is dropped. False if there is none."""
    versions = sorted((p for p in (out / "draft" / "versions").glob("*") if p.name.isdigit()), key=lambda p: int(p.name))
    if not versions:
        return False
    last, page = versions[-1], out / "assets" / "page"
    for path in last.glob("*.mp4"):
        shutil.copy(path, final.parent)
    shutil.copy(last / "movie.js", page)
    for part in PARTS:
        shutil.rmtree(page / part)
        shutil.copytree(last / part, page / part)
    shutil.rmtree(last)
    return True


def picture(path):
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(Path(path).read_bytes()).decode()}}


def change(clip, out, model, words):
    """Carry out the owner's words on a finished remake. Returns False if there was nothing it could do."""
    from . import movie as m
    began = time.time()
    page, checks = out / "assets" / "page", out / "assets" / "checks"
    final = out / "final" / f"{Path(clip).stem}-remake.mp4"
    scene, notes = load(page), out / "assets" / "spine.txt"
    spine = parse(notes.read_text()) if notes.exists() else parse("")
    letters = sorted(p.stem for p in (page / "cast").glob("*.js"))
    places = sorted(p.stem for p in (page / "sets").glob("*.js"))
    name = lambda c: ": ".join(spine["cast"][ord(c) - 65][:2]) if len(c) == 1 and ord(c) - 65 < len(spine["cast"]) else "a character"
    aspect = scene["width"] / scene["height"]
    m.say("1. working out what to change")
    stills = [m.grab(final, (s["start"] + s["end"]) / 2, checks / f"now-{i}.jpg", size=(480, round(480 / aspect / 2) * 2))
              for i, s in enumerate(scene["shots"])]
    where = {p: ", ".join(str(n) for n, s in enumerate(scene["shots"], 1) if s["set"] == p) for p in places}
    question = ASK.format(
        spine=spine["spine"] or "not known", words=words, shots=listing(scene), cast="\n".join(f"{c} is {name(c)}" for c in letters),
        places="\n".join(f"{p}: the background of shot {where[p]}" for p in places))
    answer = model.look(m.sheet(stills, checks / "now.jpg", 3 if len(stills) <= 12 else 5), question)
    found = understand(answer, scene, letters, places)
    if wrong := pointless(found, scene):   # asked once more, with the mistake spelled out
        answer = model.look(checks / "now.jpg", question + "\nYou answered this before:\n" + answer + "\nBut " + "; ".join(
            f"person {i} in shot {n} is already drawn as {who}, so that changes nothing" for n, i, who in wrong)
            + ". The owner means somebody else in that shot, who is drawn as the wrong person. Give all the lines again, corrected.")
        found = understand(answer, scene, letters, places)
        found["who"] = [w for w in found["who"] if w not in pointless(found, scene)]
    (out / "assets" / "change.txt").write_text(f"{words}\n\n{answer}\n")
    for wish in found["cannot"]:
        m.say(f"  cannot do: {wish}")
    kept = keep(out, final)
    try:
        done = rearrange(scene, found)
        for line in done + [f"{part}: {wish}" for part, wish in found["design"].items()]:
            m.say("  " + line)
        if not done and not found["design"]:
            m.say("  nothing to change")
            shutil.rmtree(kept)
            return False
        save(page, scene)
        maker = m.open_page(model, clip, page, checks)
        if found["design"]:
            m.say(f"2. redesigning {len(found['design'])} of {len(letters) + len(places)} designs")
        for part, wish in found["design"].items():
            kind = "cast" if part in letters else "sets"
            described = (page / kind / f"{part}.txt")
            text = described.read_text() if described.exists() else ""
            width = 10 * aspect
            task = m.TOY.format(notes=text) if kind == "cast" else m.SET.format(notes=text, width=width, left=-width / 2, right=width / 2)
            prompt = [{"type": "text", "text": CHANGE.format(task=task, code=(page / kind / f"{part}.js").read_text(), wish=wish)}]
            if (checks / f"look-{part}.jpg").exists():
                prompt[0]["text"] += "\nThe picture shows how it looks in the film."
                prompt.append(picture(checks / f"look-{part}.jpg"))
            maker.design(kind, part, prompt, again=True)
        m.keep_designs(out)
        m.say("3. rendering")
        m.finish(clip, out, model, maker, scene, spine, final)
    except BaseException:   # a change that fails leaves the remake as it was
        back(out, final)
        raise
    with (out / "assets" / "changes.txt").open("a") as log:
        log.write(words.strip() + "\n")
    m.say(f"changed in {(time.time() - began) / 60:.0f} min: {final}  (the one before is in {kept})")
    return True
