"""Change a finished remake from what the owner says about it, redoing only what the words touch."""

import base64
import json
import re
import shutil
import time
from pathlib import Path

from . import acting, weapons
from .spine import parse

ASK = """A toy-cartoon remake of a film scene is finished. The owner watched it and gave feedback. Turn the feedback into changes.
The idea of the scene: {spine}
The first picture shows one numbered still per shot of the remake as it is now. The second shows moments of the ORIGINAL film, in order: {original}.
The remake is a moving cartoon: the app can make people stand, walk, run, jump, be lifted into the air, lift somebody, hug, hit, fall, sit,
crouch, lie, drum, play an instrument and point, at any moment and anywhere in the picture.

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
AGAIN: shot number | what people do there in the original that the remake shows wrongly or not at all. The app then follows them through that shot of
the original, moment by moment, and plays it. This is the line for any wish about action: who does what, where or when. One line per shot it happens in
MOVE: shot number | {{"t": second, "who": letter, "box": [left, top, right, bottom], "pose": "run", "faces": "right", "legs": true}}
one line per moment, about every 0.8 seconds. Only for action that is NOT in the original
STOP: water, rain, snow, smoke, steam or fire that must go
CANNOT: a wish that really none of these lines can do, in a few words. Do not change something else in its place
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
    found = {"design": {}, "who": [], "size": {}, "front": [], "again": {}, "move": {}, "stop": [], "cannot": []}
    for kind, rest in re.findall(r"^[\s*\-]*(DESIGN|WHO|SIZE|FRONT|AGAIN|MOVE|STOP|CANNOT)[\s*]*:[\s*]*(.+)$", text, re.M):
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
        elif kind == "AGAIN" and shot and shot["wide"] and not (shot.get("front") or {}).get("inside"):
            found["again"][number[0]] = " | ".join(parts[1:])
        elif kind == "MOVE" and shot and shot["wide"] and not (shot.get("front") or {}).get("inside"):
            for row in acting.lines(rest):
                if isinstance(row.get("t"), (int, float)) and shot["start"] <= row["t"] <= shot["end"] and (read := acting.beat(row, row["t"], letters, movie.get("width", 0) / movie.get("height", 1))):
                    found["move"].setdefault(number[0], {}).setdefault(read[0], []).append(read[1])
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


def known(person, shot):
    """The beats of somebody, read off their keys if the app did not play them so far."""
    if person.get("beats"):
        return person["beats"]
    times, _ = acting.moments(shot["start"], shot["end"])
    near = [min(person["keys"], key=lambda k: abs(k["t"] - t)) for t in times]
    return [{"t": t, "box": k["box"], "pose": (k.get("act") or {}).get("pose", "stand"), "faces": (k.get("act") or {}).get("faces", "viewer"), "legs": person.get("legs", True), "holds": (k.get("act") or {}).get("holds", []), "up": False}
            for t, k in zip(times, near) if abs(k["t"] - t) < .5]


def directed(shot, moved):
    """New beats for some people, in place of their old ones between the first and the last new one. Everybody else in the cast goes on as before."""
    people = {p["who"]: known(p, shot) for p in shot["people"] if p.get("who")}
    for who, beats in moved.items():
        first, last = min(b["t"] for b in beats), max(b["t"] for b in beats)
        people[who] = sorted([b for b in people.get(who, []) if not first - .4 < b["t"] < last + .4] + beats, key=lambda b: b["t"])
    return {who: beats for who, beats in people.items() if beats}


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


def upright(people, shot):
    """Asked for somebody on the floor, the model sees them there from the start. Who stood in the first look and stands again later, stood."""
    before = {p["who"]: {b["pose"] for b in p.get("beats", [])} for p in shot["people"] if p.get("who")}
    for who, beats in people.items():
        later = max((n for n, b in enumerate(beats) if b["pose"] not in ("lie", "fall")), default=-1)
        if who in before and not {"lie", "fall"} & before[who]:
            for b in beats[:later]:
                if b["pose"] in ("lie", "fall"):
                    b["pose"] = "stand"
    return people


def play(clip, scene, found, spine, letters, model, checks, aspect, words, m):
    """Look at the action of the original again, or play what the owner asked for. Returns what was done, in words."""
    done, describe = [], lambda people: "; ".join(f"{who} " + ", ".join(m.moves(beats)) for who, beats in sorted(people.items()))
    for n in found["again"]:
        for path in checks.glob(f"acts-{n - 1}-*.txt"):
            path.unlink()
    jobs = {n - 1: (scene["shots"][n - 1]["start"], scene["shots"][n - 1]["end"]) for n in found["again"]}
    cast = {c: ": ".join(filter(None, spine["cast"][ord(c) - 65])) + "." for c in letters if ord(c) - 65 < len(spine["cast"])}
    seen = acting.follow(clip, jobs, cast, spine["spine"], model, checks, aspect, words) if jobs else {}
    fires = [f for s in scene["shots"] for f in s.get("fires", [])]
    seen = weapons.arm({i: upright(people, scene["shots"][i]) for i, people in seen.items()}, scene["shots"], fires)
    for i in jobs:
        if seen.get(i):
            acting.cast_shot(scene["shots"][i], seen[i], aspect)
            done.append(f"shot {i + 1} played anew: {describe(seen[i])}")
        else:
            m.say(f"  shot {i + 1}: the people were not found in the original")
    for n, moved in found["move"].items():
        shot = scene["shots"][n - 1]
        acting.cast_shot(shot, directed(shot, moved), aspect)
        done.append(f"shot {n}, as you asked: {describe(moved)}")
    return done


def work_out(clip, scene, stills, spine, model, page, checks, words):
    """Ask the model which changes the words mean. stills: one picture of the remake per shot. Returns what understand() found, with the answer as "text"."""
    from . import movie as m
    letters, places = designs(page)
    aspect = scene["width"] / scene["height"]
    name = lambda c: ": ".join(spine["cast"][ord(c) - 65][:2]) if len(c) == 1 and ord(c) - 65 < len(spine["cast"]) else "a character"
    where = {p: ", ".join(str(n) for n, s in enumerate(scene["shots"], 1) if s["set"] == p) for p in places}
    times = [s["start"] + (s["end"] - s["start"]) * (k + .5) / count for s in scene["shots"]
             for count in [max(1, round(12 * (s["end"] - s["start"]) / scene["duration"]))] for k in range(count)]
    times = [times[i] for i in sorted({round(k * (len(times) - 1) / 11) for k in range(12)})]
    film = m.sheet([m.grab(clip, t, checks / f"was-{i}.jpg", size=(480, round(480 / aspect / 2) * 2)) for i, t in enumerate(times)], checks / "was.jpg", 3)
    question = ASK.format(original=", ".join(f"still {n} at {t:.1f} s" for n, t in enumerate(times, 1)),
        spine=spine["spine"] or "not known", words=words, shots=listing(scene), cast="\n".join(f"{c} is {name(c)}" for c in letters),
        places="\n".join(f"{p}: the background of shot {where[p]}" for p in places))
    board = [m.sheet(stills, checks / "now.jpg", 3 if len(stills) <= 12 else 5), film]
    answer = model.look(board, question)
    found = understand(answer, scene, letters, places)
    if wrong := pointless(found, scene):   # asked once more, with the mistake spelled out
        answer = model.look(board, question + "\nYou answered this before:\n" + answer + "\nBut " + "; ".join(
            f"person {i} in shot {n} is already drawn as {who}, so that changes nothing" for n, i, who in wrong)
            + ". The owner means somebody else in that shot, who is drawn as the wrong person. Give all the lines again, corrected.")
        found = understand(answer, scene, letters, places)
        found["who"] = [w for w in found["who"] if w not in pointless(found, scene)]
    for wish in found["cannot"]:
        m.say(f"  cannot do: {wish}")
    return {**found, "text": answer}


def designs(page):
    return [sorted(p.stem for p in (page / part).glob("*.js")) for part in PARTS]


def carry_out(clip, scene, found, spine, model, maker, words):
    """Make the changes in the scene and the designs. Returns what was done, in words; the scene is not saved yet."""
    from . import movie as m
    page, checks, aspect = maker.page, maker.checks, scene["width"] / scene["height"]
    letters, places = designs(page)
    done = rearrange(scene, found) + play(clip, scene, found, spine, letters, model, checks, aspect, words, m)
    done += [f"{part}: {wish}" for part, wish in found["design"].items()]
    for line in done:
        m.say("  " + line)
    if done and scene.get("bodies"):   # people may have been followed again or changed names
        from . import arms
        arms.apply(clip, page.parents[1], scene, m.MODELS)
    if found["design"]:
        m.say(f"  redesigning {len(found['design'])} of {len(letters) + len(places)} designs")
    for part, wish in found["design"].items():
        kind = "cast" if part in letters else "sets"
        described = (page / kind / f"{part}.txt")
        text = described.read_text() if described.exists() else ""
        width = 10 * aspect
        task = m.TOY.format(notes=text) if kind == "cast" else m.set_task(text, width, next((s["front"] for s in scene["shots"] if s["set"] == part and m.inside(s)), None), any(s.get("night") for s in scene["shots"] if s["set"] == part))
        prompt = [{"type": "text", "text": CHANGE.format(task=task, code=(page / kind / f"{part}.js").read_text(), wish=wish)}]
        if (checks / f"look-{part}.jpg").exists():
            prompt[0]["text"] += "\nThe picture shows how it looks in the film. Add nothing to a place that cannot be seen there."
            prompt.append(picture(checks / f"look-{part}.jpg"))
        maker.design(kind, part, prompt, again=True)
    return done


def real_arms(clip, out, model):
    """Give a finished remake the arms of the second body tracker, and render it again. The model is not needed."""
    from . import arms, movie as m
    began, page, checks = time.time(), out / "assets" / "page", out / "assets" / "checks"
    final, scene = out / "final" / f"{Path(clip).stem}-remake.mp4", load(page)
    acting.loose_sticks(scene["shots"])
    if not arms.apply(clip, out, scene, m.MODELS):
        return False
    kept = keep(out, final)
    try:
        save(page, scene)
        maker = m.open_page(model, clip, page, checks)
        m.say("rendering")
        m.finish(clip, out, model, maker, scene, {**parse(""), "must": []}, final)
    except BaseException:
        back(out, final)
        raise
    m.say(f"done in {(time.time() - began) / 60:.0f} min: {final}  (the one before is in {kept})")
    return True


def change(clip, out, model, words):
    """Carry out the owner's words on a finished remake. Returns False if there was nothing it could do."""
    from . import movie as m
    began = time.time()
    page, checks = out / "assets" / "page", out / "assets" / "checks"
    final = out / "final" / f"{Path(clip).stem}-remake.mp4"
    scene, notes = load(page), out / "assets" / "spine.txt"
    spine = parse(notes.read_text()) if notes.exists() else parse("")
    aspect = scene["width"] / scene["height"]
    m.say("1. working out what to change")
    stills = [m.grab(final, (s["start"] + s["end"]) / 2, checks / f"now-{i}.jpg", size=(480, round(480 / aspect / 2) * 2))
              for i, s in enumerate(scene["shots"])]
    found = work_out(clip, scene, stills, spine, model, page, checks, words)
    (out / "assets" / "change.txt").write_text(f"{words}\n\n{found['text']}\n")
    kept = keep(out, final)
    try:
        maker = m.open_page(model, clip, page, checks)
        m.say("2. changing it")
        if not carry_out(clip, scene, found, spine, model, maker, words):
            m.say("  NOTHING WAS CHANGED: the film is as it was")
            shutil.rmtree(kept)
            return False
        save(page, scene)
        maker.bench.push(page / "movie.js")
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
