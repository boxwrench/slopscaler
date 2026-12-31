"""A whole scene with cuts: the local model designs each character and each place once, the app does the acting.

The app measures the motion, works out the shots and plays them (stage/stage.js). The model looks at the clip, says who and
where, and writes one short design module per character and per place. There are no review rounds, so nothing is redone
unless a design does not run."""

import hashlib
import json
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import permutations
from pathlib import Path

import numpy as np

from . import acting, places as rooms, weapons
from .feedback import grown
from .server import Lost, say
from .spine import APART, ASK, CHECK, MOVING, called_for, dead, joined, OBJECT, handled, hear, moving, parse, reminder, said, told
from .bodies import SPOT, follow, looks, overlap, owner, spotted

STAGE = Path(__file__).resolve().parent / "stage"
MODELS = STAGE.parent.parent / "models"

SAME = """These numbered tiles are {what} from one film scene. Decide which tiles show {same}.
{hint}Answer with one line per group and nothing else, for example:
GROUP: 1, 4, 5
GROUP: 2, 3
Every tile number must appear exactly once."""

BACKDROPS = """Ignore the people. This is a crude cartoon and every backdrop costs time, so use few: the same room or outdoor place seen from another side,
closer or further away is the same backdrop. Two streets, yards or parking lots are different places, even if a car stands in each. There are only two reasons for another one:
- a really different place: another room, or indoors against outdoors
- the one big thing the scene plays at (such as a stage, a car, a coffin, a shower, a table) can be seen in some tiles and not in others. Then the
tiles that show it are one group and the tiles of that place without it are another, or it would stand behind people who are not near it.
First write one line, BIG THING: what it is, and the numbers of the tiles that show it, or none. Then the groups.
"""

STANDS_BEFORE = """

IN FRONT OF THE PEOPLE stands this: {name}. Build it, and the few biggest things on it, with S.front(mesh, x, y, z) instead of S.add, and do not
build it a second time behind the people. S.front has the same x and y; use z from 0 to 2. Its upper edge is at y = {y:.1f}, and it goes on down to
y = -5.5 without a gap. Make its main part ONE wide mesh. Nothing on it may be higher than 1.5 above the edge."""

INSIDE = """

The people sit in a {name} and are seen through its windscreen. The {name} is built already, with its bonnet, windscreen, seats and roof: do NOT build it or any part of it,
whatever the description says. Build only what lies outside, behind and beside it: the sky, trees, houses, street, lamps and signs."""

NIGHT = """

It is NIGHT. Make the sky dark blue, 0x0a1230 at the top and 0x24365c at the bottom, and let lit windows, lamps and signs glow in bright colours. Give everything else its
ordinary colour, not black: the stage dims the light by itself."""

STANDS_OPEN = """

IN FRONT OF THE PEOPLE stands this: {name}. Build it with S.front(mesh, x, y, z) instead of S.add, and do not build it a second time behind the people.
S.front has the same x and y; use z from 0 to 2. People sit or stand right behind it and must be seen through and above it, so build it from its real separate
parts (6 to 14 of them, in their real shapes and colours, light against dark) with gaps between them, and no wide plate, box or cloth that closes the gaps. Its
main parts lie between y = -5 and y = -1.2, the biggest one in the middle. Thin tall parts may rise to y = 2.5, but only where x is below -3 or above 3."""

SAME_CLOTHES = """These tiles are people from one film scene, each in a yellow frame. The tiles with a LETTER show characters as they look in other shots:
{cast}The tiles with a NUMBER are people in one other shot. The scene: {spine}
Everybody wears the same clothes all through the scene. Decide who each numbered person is: first compare how light or dark the jacket is with
the lettered tiles, then hair, hat and build. Do not think at length. Answer one line per numbered tile and nothing else:
TILE 1: A
TILE 2: none"""

WHO = """{cast}The numbered tiles are people from shots of this film scene: {spine}
For EVERY numbered tile give one line of JSON and nothing else:
{{"n": 1, "who": {who}, "top": "#hex jacket colour", "bottom": "#hex trousers colour", "hair": "#hex", "long": false, "headwear": "none" or "hat" or "hood", "hat": "#hex", "shades": false, "glasses": false}}
The person meant is the one in the yellow frame; ignore anybody else in the tile.{notes}
"who" is the letter of the character this is, also when seen from behind, far away or half hidden: go by hair, build, clothes and what
happens in the scene. Use null only for somebody who is none of them. Two tiles from the same shot are two different people.
"shades" is dark sunglasses only; "glasses" is any glasses on the face. Colours are the thing's own colour, not its shadow."""

LOOK = """These are stills of one character in a film. Describe the character so a toy maker who cannot see it can build a toy that people
recognise instantly. Short lines, with a hex colour wherever it applies (the thing's own colour, not the shadow on it):
head shape; hair (its colour in sunlight, and say so if it is grey or greying; hairline, parting, volume, length, which way it is combed) or hat/hood and exactly what it covers; eyebrows; eyes;
glasses (shape, frame, lens colour; clear or dark) or none, and list them even if they are worn in only one of the stills; nose; mouth, lips; facial hair or none; ears visible or covered; skin; age; each piece of clothing, its
neckline, collar, zip, pattern; what the hands hold, or nothing; the three features that make this character recognisable.
Do not name any real person."""

SEE = """This is a film still. Describe only the PLACE behind and around the people, so a set builder who cannot see it can rebuild it as a toy
set. Ignore the main people. List 5 to 9 things, back to front, one short line each: what it is, hex colours, and where it sits in the
picture as fractions (left 0 to right 1, top 0 to bottom 1) with its width and height. Give the sky or back wall first with its top and
bottom colour. Then one line: the light (sunny, dim, warm, cold)."""

TOY = """Write one JavaScript module that designs a toy-cartoon character: chunky, smooth, big head, funny, but instantly recognisable as the
character described below. Exaggerate the features it really has. Output ONLY the module in one ```js block, 30 to 70 short lines.
Do not plan at length: decide quickly and write it.

DESCRIPTION
{notes}

FORMAT
export default function (T) {{ ... }}
Colours are numbers like 0xaabbcc. x is right, y is up, z is towards the viewer. The head is centred on (0,0,0).
First call these (every value optional, defaults in brackets):
T.skull({{w:1, h:1.25, d:1, color, bulges:[{{dir:[x,y,z], amount:.1, width:.35}}]}})  half sizes: top of head y=+h, chin y=-h. Use bulges for jaw, cheeks, chin.
T.eyes({{y:.15, gap:.8, r:.22, iris, brow, browR:.06, browLift:.14}})   T.nose({{y:-.15, w:.2, h:.3, d:.3}})
T.mouth({{y:-.62, w:.75, lipR:.045, lip}})   T.ears({{y:0, size:.28}}) only if ears show
T.glasses({{r:.38, squash:.85, frame, lens}}) only if it wears glasses; give lens only for dark sunglasses
T.colors({{top, bottom, shoes, hand}})  jacket, trousers, shoes, and gloves or skin
The app already animates eyes, lids, brows and mouth. Do not make those yourself.
Then add hair or hat, facial hair and clothes from these meshes:
T.blob(rx,ry,rz,mat,{{bulges}})  smooth ellipsoid, the best part for hair, hats, hoods, fur, collars
T.capsule([x,y,z],[x,y,z],r0,r1,mat)   T.roundBox(w,h,d,r,mat)   T.tube([[x,y,z],...],r,mat)   T.lathe([[r,y],...],mat)
Materials: T.cloth(0x..) T.skin(0x..) T.shiny(0x..)
Head parts: set mesh.position and mesh.rotation, then T.head.add(mesh); they turn with the head. For something ON the face use
T.onFace(mesh, x, y, lift) which seats it on the skin.
- Hair at the sides lies flat on the head and ends above the ears. No round dark balls or discs beside the face: they look like headphones.
- Hair must read as hair, never as a hat: no flat bar or lip across the forehead, no brim, no thin wires on top. One rounded mass follows the
  skull (centred near y=+.5*h, z=-.25, only a little wider than the head), plus a back and two sides that reach the ears. Then 4 to 7 fat
  locks, T.capsule from the hairline over the top, side by side and half sunk into the mass, all running the way the hair is combed
  (swept back: from the forehead to the crown; parted: from the parting to each side; fringe: down over the forehead). Greying hair: make
  the sides and one or two of the locks the grey colour. Leave the forehead and eyebrows clear unless there is a fringe
- A hat is one blob at y about .8*h, about 1.08 times as wide as the skull and sunk into it, its front edge above y=.55. A hood is that plus one larger blob BEHIND the head (z about -.5).
- Nothing you add may cover the eyes, eyebrows or mouth.
Never build arms, hands or fingers: the app adds them.
Body parts go in T.body.add(mesh). Its origin (0,0,0) is the base of the neck, in the same units; shoulders are at y about -.7 and reach
x = -2.1 to 2.1; the body goes down to y = -5. Build a wide rounded torso (a blob about 2.1 x 2.6 x 1.1 at y=-2.8 joined with shoulder
blobs), then collar, lapels, zip or buttons on its front (z about 1.0 to 1.2). Collars stay below y=.35.
If it holds an object, build it small (under 1.2 long) around (0,0,0) with T.prop.add(mesh). Otherwise leave T.prop alone.
Dark clothes: lighten them a little so the folds and collar can be seen."""

SET = """Write one JavaScript module that builds a toy-cartoon film set: chunky, smooth, colourful, simple, but instantly recognisable as the
place described below. Output ONLY the module in one ```js block, 30 to 60 short lines. Do not plan at length or check the
arithmetic twice: decide quickly, a rough toy version is right. If the list is long, build the big things and skip the small ones.

DESCRIPTION (positions are fractions of the picture, left 0 to right 1, top 0 to bottom 1)
{notes}

FORMAT
export default function (S) {{ ... }}
The picture is a flat stage {width:.1f} wide and 10 high: x runs from {left:.1f} (left edge) to {right:.1f} (right edge), y from 5 (top) to -5 (bottom).
So fraction (u, v) is x = (u - 0.5) * {width:.1f}, y = (0.5 - v) * 10. The camera is straight on with no perspective: things only look far away if
you make them small, pale and further back. z runs from -28 (far) to -5 (nearest); nearer things hide further ones.
Start with S.sky(0xtop, 0xbottom), which fills the whole background with a gradient.
Then S.add(mesh, x, y, z) for each thing. Meshes (all centred on their position):
S.blob(rx,ry,rz,mat) ellipsoid: hills, snow, bushes, clouds, cushions    S.roundBox(w,h,d,r,mat): walls, rails, tables, floors, stripes
S.capsule([x,y,z],[x,y,z],r0,r1,mat): poles, legs, trunks    S.lathe([[r,y],...],mat): umbrellas, cups, cones    S.tube([[x,y,z],...],r,mat)
S.lathe with [[1.5,0],[0.1,1]] is a cone 3 wide and 1 high. You can also use S.THREE. Materials: S.cloth(0x..) S.shiny(0x..)
- Colours are numbers like 0xaabbcc. Keep depth d under 1.5 so things do not poke forward.
- Mountains are rows of 5 to 9 overlapping cones or blobs with snowy white caps, pale and bluish in the distance.
- Round things are round, never boxes: a drum, wheel, clock or plate seen from the front is S.blob(r, r, .4, mat) with a smaller, lighter one just before it;
  a drum, pot or barrel seen from the side is S.lathe with [[0,-h],[r,-h],[r,h],[0,h]].
- Make a helper function and loops for repeated things. Fill the whole width past both edges and the bottom edge; leave no gaps.
- Do not build the main people. If background people are described, make them simple: a blob body and a blob head."""


def ffmpeg(*parts):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-threads", "2", *map(str, parts)], check=True)


def grab(clip, t, target, crop=None, size=(300, 300), person=None):
    """One frame, optionally cropped to a box given in fractions, fitted into size with padding.
    person: a box to frame in yellow, with everything outside it dimmed, so that nobody else is described instead."""
    parts = []
    if person:
        x0, y0, x1, y1 = person
        for x, y, w, h in ((0, 0, x0, 1), (x1, 0, 1 - x1, 1), (x0, 0, x1 - x0, y0), (x0, y1, x1 - x0, 1 - y1)):
            if w > .004 and h > .004:
                parts.append(f"drawbox=x=iw*{x:.4f}:y=ih*{y:.4f}:w=iw*{w:.4f}:h=ih*{h:.4f}:color=black@0.7:t=fill")
        parts.append(f"drawbox=x=iw*{x0:.4f}:y=ih*{y0:.4f}:w=iw*{x1 - x0:.4f}:h=ih*{y1 - y0:.4f}:color=yellow:t=3")
    parts += [] if crop is None else ["crop=iw*{:.4f}:ih*{:.4f}:iw*{:.4f}:ih*{:.4f}".format(
        crop[2] - crop[0], crop[3] - crop[1], crop[0], crop[1])]
    w, h = size
    parts.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:0x202020,setsar=1")
    ffmpeg("-ss", f"{max(0, t):.3f}", "-i", clip, "-frames:v", 1, "-vf", ",".join(parts), "-q:v", 3, target)
    return target


def sheet(tiles, target, columns, labels=None):
    """Tile pictures with a big number or letter in each corner."""
    from PIL import Image, ImageDraw, ImageFont
    images = [Image.open(t).convert("RGB") for t in tiles]
    rows, most = -(-len(images) // columns), 2560   # some servers turn bigger pictures down, and tall clips make tall sheets
    small = min(1, most / (images[0].height * rows), most / (images[0].width * min(columns, len(images))))
    if small < 1:
        images = [i.resize((round(i.width * small), round(i.height * small))) for i in images]
    w, h = images[0].size
    out = Image.new("RGB", (w * min(columns, len(images)), h * -(-len(images) // columns)), "#202020")
    font = ImageFont.load_default(30)
    for i, image in enumerate(images):
        x, y = i % columns * w, i // columns * h
        out.paste(image, (x, y))
        pen = ImageDraw.Draw(out)
        pen.rectangle((x, y, x + 44, y + 36), fill="black")
        pen.text((x + 6, y), str((labels or range(1, 99))[i]), fill="yellow", font=font)
        pen.rectangle((x, y, x + w - 1, y + h - 1), outline="black")
    out.save(target, quality=90)
    return target


def around(box, grow, aspect):
    """A crop around a box, clamped to the frame. aspect = frame width / height."""
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    half = max((box[3] - box[1]), (box[2] - box[0]) * aspect) * grow / 2
    x0, x1, y0, y1 = max(0, x - half / aspect), min(1, x + half / aspect), max(0, y - half), min(1, y + half)
    return [x0, y0, max(x1, x0 + .02), max(y1, y0 + .02)]


def groups(text, count):
    """Parse GROUP lines into lists of 0-based tiles. A tile the model forgot becomes its own group."""
    seen, found = set(), []
    for line in re.findall(r"GROUP[^:\n]*:\**([^\n]*)", text):
        group = [n - 1 for n in map(int, re.findall(r"\d+", line)) if 1 <= n <= count and n - 1 not in seen]
        group = list(dict.fromkeys(group))
        seen.update(group)
        if group:
            found.append(group)
    return found + [[i] for i in range(count) if i not in seen]


def smooth(rows, reach=2):
    """Moving average over neighbouring frames, for noisy body joints."""
    out = []
    for i in range(len(rows)):
        near = rows[max(0, i - reach):i + reach + 1]
        out.append([[round(sum(r[j][k] for r in near) / len(near), 4) for k in range(len(rows[i][j]))]
                    for j in range(len(rows[i]))])
    return out


def bridged(seen, reach=.6):
    """The face of a person at every moment, borrowed from the nearest one within reach seconds; none at all if faces are rare."""
    have = [(t, p["face"]) for t, p in seen if p.get("face")]
    if len(have) < .15 * len(seen):
        return [None] * len(seen)
    near = [min(have, key=lambda h: abs(h[0] - t)) for t, _ in seen]
    return [face if abs(at - t) <= reach else None for (at, face), (t, _) in zip(near, seen)]


def legs_seen(seen):
    """Whether the legs of a person are in the picture: the model's word, else the skeleton's own doubt, else the depth map."""
    said = [p["act"]["legs"] for _, p in seen if p.get("act") and p["act"].get("legs") is not None]
    if said:
        return sum(said) > .5 * len(said)
    ankles = [max(j[27][2], j[28][2]) for _, p in seen if (j := (p.get("pose") or {}).get("joints"))]
    if ankles:
        return float(np.median(ankles)) >= .5
    if np.median([p["box"][3] for _, p in seen]) > .97:
        return False
    depths = [p["covered"] for _, p in seen if p.get("covered") is not None]
    return not depths or float(np.median(depths)) < .15


def steady(boxes, reach=9):
    """Boxes without a skeleton jump when somebody is half hidden: the middle value of the moments around each."""
    rows = np.array(boxes)
    return [[float(v) for v in np.median(rows[max(0, i - reach):i + reach + 1], axis=0)] for i in range(len(rows))]


def read_shots(scene):
    """Turn a scene.json into shots with the people worth showing: faces in close shots, bodies in wide ones."""
    shots, width, height = [], scene["clip"]["width"], scene["clip"]["height"]
    for index, spec in enumerate(scene["shots"]):
        frames = [f for f in scene["frames"] if f["shot"] == index]
        tracks = {}
        for frame in frames:
            for pid, person in frame["people"].items():
                if person and (person.get("box") or person.get("face")):
                    tracks.setdefault(pid, []).append((frame["t"], person))
        faces = {pid: seen for pid, seen in tracks.items()
                 if sum(bool(p.get("face")) for _, p in seen) >= .5 * len(frames)}
        people = []
        for pid, seen in (faces or tracks).items():
            if faces:
                seen = [(t, p) for t, p in seen if p.get("face")]
                boxes = [p["face"]["box"] for _, p in seen]
            else:
                seen = [(t, p) for t, p in seen if p.get("box")]
                boxes = [p["box"] for _, p in seen]
            if not seen:
                continue
            tall = sorted(b[3] - b[1] for b in boxes)[len(boxes) // 2]
            noticed = any(p.get("note") for _, p in seen)   # somebody small whom the model pointed out may be the whole point
            if not faces and (len(seen) < .4 * len(frames) and not noticed or tall < (.1 if noticed else .2)):
                continue
            joints = [((p.get("pose") or {}).get("joints")) for _, p in seen]
            posed = [j for j in joints if j]
            soft = iter(smooth(posed))
            joints = [next(soft) if j else None for j in joints]
            made = [bool(p.get("made_up")) for _, p in seen]   # bodies.py already bridged the gaps in these
            if posed and len(posed) < .6 * len(joints) and not any(made):
                joints = [None] * len(joints)   # mixing measured and made-up bodies would flicker
            boxes = [row[0] for row in smooth([[b] for b in boxes])] if not faces else boxes
            if not faces and not any(joints):
                boxes = steady(boxes)
            keys = []
            for (t, person), box, j, m, face in zip(seen, boxes, joints, made, bridged(seen)):
                key = {"t": round(t, 3), "box": [round(v, 4) for v in box]}
                if faces:
                    key.update(kit=person["face"]["kit"], head=person["face"]["head"])
                elif face:
                    key.update(kit=face["kit"], head=face["head"])   # a face seen well enough plays in a wide shot too
                if j:
                    key["joints"] = [[round(v, 3) for v in joint[:3]] for joint in j]
                if not faces and person.get("act"):
                    key["act"] = person["act"]
                if not faces and person.get("back"):
                    key["back"] = [round(v, 4) for v in person["back"]]
                if not faces and "z" in person:
                    key["z"] = person["z"]
                if faces or not posed or j or m or not any(joints):
                    keys.append(key)
            people.append({"pid": pid, "notes": next((p["notes"] for _, p in seen if p.get("notes")), []), "note": next((p["note"] for _, p in seen if p.get("note")), ""), "tall": tall, "keys": keys, "posed": any(joints), "legs": bool(faces) or legs_seen(seen)})
        people.sort(key=lambda p: (-p["posed"], -len(p["keys"])))
        kept = []
        for person in people:
            middle = person["keys"][len(person["keys"]) // 2]["box"]
            if all(overlap(middle, k["keys"][len(k["keys"]) // 2]["box"]) < .6 for k in kept):
                kept.append(person)
        def nearness(person):   # lower in the frame is nearer; when both are cut off by the frame, the shorter one is in front
            box = person["keys"][len(person["keys"]) // 2]["box"]
            return round(box[3] * 12), box[1]
        kept = sorted(kept[:8], key=nearness)
        camera = [{"t": round(f["t"], 3), "x": round(-f["camera"]["pan_x"] / width, 4), "y": round(f["camera"]["pan_y"] / height, 4)}
                  for f in frames if f.get("camera") and f["camera"].get("anchored") is not False
                  and f["camera"].get("pan_x") is not None]
        shots.append({"start": spec["start"], "end": spec["end"], "wide": not faces, "people": kept, "camera": camera})
    return shots


def code(text):
    blocks = re.findall(r"```(?:js|javascript)?\s*\n(.*?)```", text, re.S)
    text = max(blocks, key=len) if blocks else text
    return text.strip() + "\n"


class Maker:
    def __init__(self, model, bench, page, checks):
        self.model, self.bench, self.page, self.checks = model, bench, page, checks

    def design(self, kind, name, prompt, again=False):
        """Ask for one module and test it. Only a module that breaks, or hides the face, is asked for again, once."""
        before = (self.page / kind / f"{name}.js").read_text() if again else None   # again: replace a design that works
        if not again and (self.page / kind / f"{name}.js").exists():
            say(f"  {kind}/{name}: kept from the earlier run")
            return
        target, messages, best = self.page / kind / f"{name}.js", [{"role": "user", "content": prompt}], None
        for attempt in range(2):
            began = time.time()
            try:
                answer = self.model.chat(messages, tries=2)
            except RuntimeError as error:   # a missing piece gets a plain stand-in; it does not end the run
                say(f"  {kind}/{name}: {error}")
                break
            target.write_text(code(answer))
            self.bench.push(target)
            result = json.loads(self.bench.shoot("part", f"{kind}/{name}", f"{kind}-{name}.jpg", timeout=120))
            say(f"  {kind}/{name}: {time.time() - began:.0f}s, " + ("; ".join(result["faults"]) or "fine"))
            rank = (result["ok"], -len(result["faults"]))
            if best is None or rank > best[0]:
                best = (rank, target.read_text())
            if not result["faults"]:
                break
            (self.checks / f"{kind}-{name}-fault.txt").write_text("\n".join([*result["faults"], result.get("stack", ""), target.read_text()]))
            messages = [*messages[:1], {"role": "assistant", "content": answer}, {"role": "user", "content":
                        "The module was run. Problems:\n- " + "\n- ".join(result["faults"]) + "\n" + result.get("stack", "")
                        + "\nFix exactly these and output the whole corrected module in one ```js block."}]
        if again and not (best and best[0][0]):
            say(f"  {kind}/{name}: the change did not work; keeping the one before")
            best = (None, before)
        if best and (not target.exists() or target.read_text() != best[1]):
            target.write_text(best[1])
            self.bench.push(target)
        self.bench.fetch(f"{kind}-{name}.jpg", self.checks / f"{kind}-{name}.jpg")


def open_page(model, clip, page, checks):
    """Everything the page needs beside the designs, and somewhere to try it out."""
    for path in STAGE.iterdir():
        if path.is_dir() and path.name != "__pycache__":
            shutil.copytree(path, page / path.name, dirs_exist_ok=True)
        elif path.is_file():
            shutil.copy(path, page)
    return Maker(model, model.bench(page, Path(clip).stem), page, checks)


def noted(model, image, prompt, target, otherwise=None):
    """A look at a picture, kept in a file so that an interrupted run does not look again.
    otherwise: what to go on with if the model has no answer. One unanswered question need not end the run, but it is said aloud."""
    if not target.exists():
        try:
            target.write_text(model.look(image, prompt) + "\n")
        except Lost as error:
            if otherwise is None:
                raise
            say(f"  {target.stem}: {error}; going on without it")
            return otherwise
    return target.read_text()


def side_by_side(clip, start, video):
    """The clip on the left, the remake on the right, with the clip's own sound."""
    target = video.with_name("side-by-side.mp4")
    ffmpeg("-ss", f"{start:.3f}", "-i", clip, "-i", video, "-filter_complex",
           "[0:v]fps=24,scale=-2:540,setsar=1[a];[1:v]fps=24,scale=-2:540,setsar=1[b];[a][b]hstack=shortest=1[v]",
           "-map", "[v]", "-map", "1:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", 18, "-pix_fmt", "yuv420p",
           "-c:a", "copy", "-movflags", "+faststart", target)
    return target


def keep_measured(out):
    """Move the parts of the measurements worth watching into draft/: the tracked faces and bodies, depth maps, curves."""
    measured, draft = out / "assets" / "measured", out / "draft"
    (draft / "depth").mkdir(parents=True, exist_ok=True)
    for name, target in [("overlay.mp4", "tracking.mp4"), ("curves.png", "face-curves.png")]:
        if (measured / name).exists():
            (measured / name).replace(draft / target)
    for path in measured.glob("depth-shot-*.png"):
        path.replace(draft / "depth" / path.name.replace("depth-", ""))
    (measured / "overlay.gif").unlink(missing_ok=True)   # the same pictures as tracking.mp4


def keep_designs(out):
    """Copy the test pictures of each character and place into draft/."""
    for kind, folder in (("cast", "characters"), ("sets", "places")):
        for path in (out / "assets" / "checks").glob(f"{kind}-*.jpg"):
            (out / "draft" / folder).mkdir(parents=True, exist_ok=True)
            shutil.copy(path, out / "draft" / folder / path.name.replace(f"{kind}-", ""))


def describe(people, text, letters):
    """Read the model's lines about numbered people into the people themselves."""
    for line in re.findall(r"\{[^{}]*\}", text):
        try:
            row = json.loads(line)
            number = int(row["n"])
        except (ValueError, KeyError, TypeError):
            continue
        if 1 <= number <= len(people):
            person = people[number - 1]
            person["who"] = row.get("who") if row.get("who") in letters else None
            person["plain"] = {k: row.get(k) for k in ("top", "bottom", "hair", "long", "headwear", "hat", "shades", "glasses")}


def named(notes, names):
    """The number, from 1, of the cast member all the model's notes about somebody agree on; 0 if they name nobody or disagree."""
    found = set()
    for note in notes:
        match = [n for n in names if len(n) > 2 and re.search(rf"\b{re.escape(n.lower())}\b", note.lower())]
        if match:
            found.add(names.index(max(match, key=len)) + 1)
    return found.pop() if len(found) == 1 else 0


def background(person):
    """Somebody small whom the first look saw and did not name: an extra, not worth another question."""
    return bool(person.get("note")) and person["tall"] < .35


def lying(person):
    acts = [k["act"]["pose"] for k in person["keys"] if k.get("act")]
    return "lie" in acts or any(re.search(r"\b(corpse|dead|cadaver)\b", note.lower()) for note in person["notes"])


def fewer(people):
    """Nobody misses a speck in the background that has no name, and it would only hover there. Nor is a coffin a person: a thing without
    a name or a note around somebody who lies is what they lie in. A shot keeps at least one person."""
    middle = lambda p: p["keys"][len(p["keys"]) // 2]["box"]
    def holds(a, b):
        w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
        return w > 0 and h > 0 and w * h > .6 * (b[2] - b[0]) * (b[3] - b[1])
    flat = [p for p in people if lying(p)]
    kept = [p for p in people if p.get("who") or (p["tall"] >= .35 and (p.get("note") or not any(holds(middle(p), middle(f)) for f in flat if f is not p)))]
    return kept or sorted(people, key=lambda p: -p["tall"])[:1]


def only_once(people):
    """One person cannot be in a shot twice: the most prominent, by size and time, keeps the name. A name from the first look counts
    double, but does not let a speck in the background take it from somebody in front."""
    taken = set()
    for person in sorted(people, key=lambda p: -len(p["keys"]) * p["tall"] * (2 if p.get("sure") else 1)):
        if person.get("who") and person["who"] in taken:
            person["double"], person["who"] = person["who"], None
        taken.add(person.get("who"))


def undoubled(shots):
    """Whoever looks like one of the cast, but lost the name to somebody more prominent in the same shot, is that one tracked twice: gone, or two of them stand there."""
    done = []
    middle = lambda p: p["keys"][len(p["keys"]) // 2]["box"]
    for n, shot in enumerate(shots, 1):
        for p in [p for p in shot["people"] if not p.get("who") and p.get("double")]:   # looked at closely it is B, at a glance over the whole picture it was A: the close look counts
            wrong = next((q for q in shot["people"] if q.get("sure") and q.get("who") not in (None, p["double"]) and overlap(middle(p), middle(q)) > .5), None)
            if wrong:
                done.append(f"shot {n}: {wrong['who']} is {p['double']}, looked at closely")
                shot["people"] = [q for q in shot["people"] if q is wrong or q.get("who") != p["double"]]
                shot.setdefault("gone", set()).add(wrong["who"])
                p["double"], wrong["who"] = wrong["who"], p["double"]
        twice = [p for p in shot["people"] if not p.get("who") and p.get("double") in ({q.get("who") for q in shot["people"]} | shot.get("gone", set())) - {None}]
        if twice:
            shot["people"] = [p for p in shot["people"] if all(p is not q for q in twice)]
            done.append(f"shot {n}: {', '.join(p['double'] for p in twice)} was there twice")
    return done


def whole(shot, person):
    """Whether somebody is shown as a body and not only as a tracked face."""
    return shot["wide"] or bool(person.get("body"))


def aside(box, faces):
    """Toy heads are bigger than real ones: whoever stands beside a followed face is a little smaller and further out, so that the face stays free."""
    box[1] += .12 * (box[3] - box[1])
    half = (box[2] - box[0]) / 2
    for face in faces:
        middle, wide = (face[0] + face[2]) / 2, face[2] - face[0]
        x = (box[0] + box[2]) / 2
        out, room = 1 if x >= middle else -1, .7 * wide + .3
        if abs(x - middle) < room:
            x = min(.93, max(.07, middle + out * room))
            box[0], box[2] = round(x - half, 4), round(x + half, 4)


def beside(shots, sightings, names, letters):
    """Close shots follow faces, and somebody who turns away or is cut off by the edge has none. The look at the shot knows them: it names the faces, and whoever
    of the cast is there without one stands beside them as a body."""
    done = []
    for i, shot in enumerate(shots):
        looked = sightings.get(i, []) if not shot["wide"] else []
        if not looked:
            continue
        called = lambda p: letters[n - 1] if (n := named([p["who"]], names)) else None
        taken = []
        for person in shot["people"]:
            mine = [m for t, people in looked if (m := owner(min(person["keys"], key=lambda k: abs(k["t"] - t))["box"], people))]
            taken += mine
            if len(said := {c for m in mine if (c := called(m))}) == 1 and not said & {p.get("who") for p in shot["people"]}:
                person["who"], person["sure"] = said.pop(), True
        there, seen = {p.get("who") for p in shot["people"]}, {}
        for t, people in looked:
            for p in people:
                if (c := called(p)) and c not in there and p["head"] and p["box"][3] - p["box"][1] >= .3 and all(p is not m for m in taken) and all(at != t for at, _ in seen.get(c, [])):
                    seen.setdefault(c, []).append((t, p))
        main = max([m["box"][3] - m["box"][1] for m in taken] or [0])
        for c, spots in seen.items():
            times, keys = [t for t, _ in spots], []
            tall = float(np.median([p["box"][3] - p["box"][1] for _, p in spots]))
            for t in np.arange(shot["start"], shot["end"] + .05, .1):
                if min(((abs(at - t), at in times) for at, _ in looked), default=(0, True))[1]:   # until half way to a look that did not find them
                    p = min(spots, key=lambda s: abs(s[0] - t))[1]
                    keys.append({"t": round(float(t), 3), "box": [round(float(np.interp(t, times, [q["box"][k] for _, q in spots])), 4) for k in range(4)],
                                 "act": {k: p[k] for k in ("pose", "faces", "glasses", "legs")}, "z": 14 if tall >= .8 * main else -3})
            for key in keys:
                aside(key["box"], [min(p["keys"], key=lambda k: abs(k["t"] - key["t"]))["box"] for p in shot["people"] if not whole(shot, p)])
            if keys:
                shot["people"].append({"pid": f"beside-{c}", "who": c, "sure": True, "body": True, "notes": [], "note": spots[0][1]["who"], "tall": tall, "keys": keys, "posed": False, "legs": False})
                done.append(f"shot {i + 1}: {c} is there too, without a face to follow")
    return done


def clothes(clip, shots):
    """Measure the colour of everybody's upper body: person["cloth"] is the median (blue, green, red) of three moments."""
    import cv2
    film = cv2.VideoCapture(str(clip))
    for shot in shots:
        for person in shot["people"]:
            seen = []
            for part in (.2, .5, .8):
                key = person["keys"][int(len(person["keys"]) * part)]
                film.set(cv2.CAP_PROP_POS_MSEC, key["t"] * 1000)
                ok, picture = film.read()
                if not ok:
                    continue
                (x0, y0, x1, y1), (h, w) = key["box"], picture.shape[:2]
                wide, tall = x1 - x0, y1 - y0
                left, top, right, low = (x0 + .25 * wide, y0 + .3 * tall, x1 - .25 * wide, y0 + .6 * tall) if whole(shot, person) else (x0, y1 + .35 * tall, x1, y1 + 1.2 * tall)
                patch = picture[int(max(0, top) * h):int(min(1, low) * h), int(max(0, left) * w):int(min(1, right) * w)]
                if patch.size:
                    seen.append(np.median(patch.reshape(-1, 3), 0))
            person["cloth"] = np.median(seen, 0) if seen else None
    film.release()


def shirts(shots):
    """Tell the cast apart by the hue of their clothes, where it differs clearly. A stranger who wears what one of them wears is that one, lost and
    found again by the tracker; somebody in the clothes of another one has the wrong name; and somebody whom only the model saw, in clothes that are not
    theirs, is not there. Every corrected name makes the comparison better, so it is repeated. Black and white films have no hue: nothing happens."""
    hue = lambda c: None if c is None or sum(c) < 45 else np.asarray(c, float) / sum(c)
    middle = lambda k: ((k["box"][0] + k["box"][2]) / 2, (k["box"][1] + k["box"][3]) / 2)
    done = []

    def usual():
        worn = {}
        for person in (p for s in shots for p in s["people"]):
            if person.get("who") and (h := hue(person.get("cloth"))) is not None:
                worn.setdefault(person["who"], []).append(h)
        return {c: np.median(seen, 0) for c, seen in worn.items() if len(seen) > 2}
    for _ in range(4):
        typical, before = usual(), len(done)
        for n, shot in enumerate(shots, 1):
            for person in list(shot["people"]):
                h = hue(person.get("cloth"))
                near = sorted((float(np.abs(h - t).sum()), c) for c, t in typical.items()) if h is not None else []
                if len(near) < 2 or near[0][0] > .4 or near[1][0] < near[0][0] + .4 or person.get("who") == near[0][1]:
                    continue
                best, name = near[0][1], person.get("who") or "a stranger"
                same = next((p for p in shot["people"] if p.get("who") == best), None)
                if not same:
                    done.append(f"shot {n}: {name} is {best}")
                    person["who"] = best
                    continue
                k, q = min(((k, min(same["keys"], key=lambda q: abs(q["t"] - k["t"]))) for k in person["keys"]), key=lambda pair: abs(pair[0]["t"] - pair[1]["t"]))
                if abs(k["t"] - q["t"]) > 1.5 or abs(middle(k)[0] - middle(q)[0]) > .15 or abs(middle(k)[1] - middle(q)[1]) > .3:
                    continue   # somebody else in the same colour, somewhere else
                solid = lambda p: sum(bool(k.get("joints") or k.get("head")) for k in p["keys"])
                main, other = (person, same) if solid(person) > solid(same) else (same, person)   # a measured body is worth more than a guessed box
                first, last = main["keys"][0]["t"], main["keys"][-1]["t"]
                main["keys"] = sorted(main["keys"] + [k for k in other["keys"] if not first <= k["t"] <= last], key=lambda k: k["t"])
                main["who"] = best
                shot["people"] = [p for p in shot["people"] if p is not other]
                done.append(f"shot {n}: {name} was {best} once more")
        if len(done) == before:
            break
    typical = usual()
    for n, shot in enumerate(shots, 1):
        for person in list(shot["people"]):
            who, h = person.get("who"), hue(person.get("cloth"))
            flat = any((k.get("act") or {}).get("pose") == "lie" for k in person["keys"]) or person["keys"][0]["box"][2] - person["keys"][0]["box"][0] > person["keys"][0]["box"][3] - person["keys"][0]["box"][1]
            if (who in typical and h is not None and not flat and not any(k.get("joints") or k.get("head") for k in person["keys"]) and min(float(np.abs(h - t).sum()) for t in typical.values()) > .4
                    and np.abs(h - typical[who]).sum() > .6 and any(np.abs(typical[who] - t).sum() > .6 for t in typical.values())):
                shot["people"] = [p for p in shot["people"] if p is not person]
                shot.setdefault("gone", set()).add(who)
                done.append(f"shot {n}: {who} is not there")
    return done


def doubtful(shots):
    """Shots in which a character is suddenly in much lighter or darker clothes than in all the others: [shot index]."""
    worn = {}
    for i, shot in enumerate(shots):
        for person in shot["people"]:
            if person.get("who") and person.get("cloth") is not None:
                worn.setdefault(person["who"], []).append((i, float(np.mean(person["cloth"]))))
    odd = set()
    for seen in worn.values():
        for i, light in seen if len(seen) > 2 else []:
            rest = [v for j, v in seen if j != i]
            if max(rest) - min(rest) <= 40 and abs(light - np.median(rest)) > 45:
                odd.add(i)
    return sorted(odd)


def mismatch(shots):
    """How far, all told, everybody's clothes are from what the same character wears in the other shots."""
    worn = {}
    for shot in shots:
        for person in shot["people"]:
            if person.get("who") and person.get("cloth") is not None:
                worn.setdefault(person["who"], []).append(float(np.mean(person["cloth"])))
    return sum(abs(v - float(np.median(seen))) for seen in worn.values() for v in seen)


def renamed(shots, index, people, names):
    """Take the second look's names for one shot only if they pass the same people round and the clothes then really match better."""
    before, old = mismatch(shots), [(p, p.get("who"), p.get("sure")) for p in shots[index]["people"]]
    given = [n for n in names if n]
    if len(set(given)) < len(given) or not set(given) <= {who for _, who, _ in old}:
        return False
    for person, name in zip(people, names):
        person.update(who=name, sure=False)
    if mismatch(shots) < .8 * before and {who for _, who, _ in old if who} == set(given):
        return True
    for person, who, sure in old:
        person.update(who=who, sure=sure)
    return False


def lay_down(shots, bodies):
    """The dead stay lying wherever they are seen, and nobody unnamed is drawn on top of somebody who lies.
    bodies: the letters of the cast who are dead."""
    middle = lambda p: p["keys"][len(p["keys"]) // 2]["box"]
    for shot in (s for s in shots if s["wide"]):
        flat = []
        for person in (p for p in shot["people"] if p.get("who")):
            acts = [k["act"] for k in person["keys"] if k.get("act")]
            if person["who"] in bodies and not any(a["pose"] == "stand" for a in acts):
                for key in person["keys"]:
                    key["act"] = {"faces": "viewer", "glasses": None, **(key.get("act") or {}), "pose": "lie", "dead": True}
            if all((k.get("act") or {}).get("pose") == "lie" for k in person["keys"]):
                flat.append(middle(person))
        shot["people"] = [p for p in shot["people"] if p.get("who") or not (lying(p) or any(overlap(middle(p), f) > .35 for f in flat))]


def head_and_chest(box, aspect):
    """A crop of the upper body from a whole-body box."""
    tall = box[3] - box[1]
    x = (box[0] + box[2]) / 2
    deep = max(.5 * tall, min(tall, 1.3 * (box[2] - box[0]) * aspect))   # cut off by the frame, half the box is only a face
    return around([x - .4 * deep / aspect, box[1], x + .4 * deep / aspect, box[1] + deep], 1.15, aspect)


def distinct(pictures, most=12):
    """For each picture, the one that stands for it: all of them if few, else the ones that differ most from each other."""
    if len(pictures) <= most:
        return list(range(len(pictures)))
    apart = lambda i, j: float(np.abs(pictures[i] - pictures[j]).mean())
    chosen = [0]
    while len(chosen) < most:
        chosen.append(max((i for i in range(len(pictures)) if i not in chosen), key=lambda i: min(apart(i, j) for j in chosen)))
    return [i if i in chosen else min(sorted(chosen), key=lambda j: apart(i, j)) for i in range(len(pictures))]


def tiny(path):
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB").resize((16, 9)), dtype=float)


def plan(clip, shots, out, model, about, aspect, placed):
    """Before anything is built: what the clip is about, who matters in it, and which moving stuff and object it needs."""
    checks, notes = out / "assets" / "checks", out / "assets"
    heard = hear(clip, MODELS, notes / "heard.txt")
    few, middle = len(shots) <= 6, [(s["start"] + s["end"]) / 2 for s in shots]
    scenes = [grab(clip, t, checks / f"scene-{i}.jpg", size=(710, round(710 / aspect / 2) * 2) if few else (480, round(480 / aspect / 2) * 2))
              for i, t in enumerate(middle)]
    stands = distinct([tiny(p) for p in scenes])   # a long clip has more shots than one picture can hold
    shown = sorted(set(stands))
    if len(shown) < len(shots):
        say(f"  {len(shots)} shots; looking at the {len(shown)} that differ most")
    board = sheet([scenes[i] for i in shown], checks / "scenes.jpg", 2 if few else 3)
    noises = weapons.bangs(clip) if has_sound(clip) else []
    held = weapons.told(weapons.hands(clip, shots, shown, noises, model, checks, aspect, told(about)))   # one still per shot misses what is quick
    story, count = board, len(weapons.times(shots, shown, noises))
    if len(shown) < 9 and count > len(shown):   # room for more than one moment of each shot
        story = sheet([checks / f"hand-{i}.jpg" for i in sorted({round(k * (count - 1) / (min(12, count) - 1)) for k in range(min(12, count))})], checks / "story.jpg", 3)
    question = ASK.format(what="the shots, one still per shot," if story is board else "moments, several of them from the same shot,", heard=told(about) + said(heard) + held)
    spine = parse(noted(model, story, question, notes / "spine.txt"))
    if both := joined(spine["cast"]):   # two people in one design: neither would look right
        (notes / "spine.txt").unlink()
        spine = parse(noted(model, story, question + APART.format(name=both), notes / "spine.txt"))
    first = notes / "spine-first.txt"
    if spine["spine"]:   # written after a look at a few shots: compare it with all of them before anything is built by it
        spine = rooms.corrected(clip, shots, placed, spine, first.read_text() if first.exists() else (notes / "spine.txt").read_text(), model, notes, checks, aspect, told(about), said(heard), held)
    say(f"  the idea: {spine['spine'] or 'not found'}")
    for name, look, part in spine["cast"]:
        say(f"  {name}: {look}; {part}")
    wanted = called_for(about, spine)
    spine["effects"], spine["thing"] = {}, None
    if wanted:
        text = noted(model, board, MOVING.format(spine=spine["spine"], heard=said(heard)), notes / "effects.txt", "")
        seen = {shown[n]: kept for n, effects in moving(text, len(shown)).items() if (kept := [e for e in effects if e["kind"] in wanted])}
        spine["effects"] = {n: seen[i] for n, i in enumerate(stands) if i in seen and placed[n]["set"] == placed[i]["set"]}
        for n, effects in spine["effects"].items():
            say(f"  shot {n + 1} needs {', '.join(e['kind'] for e in effects)}")
    # the object the idea turns on, followed over moments spread through every shot in proportion to its length
    total = sum(s["end"] - s["start"] for s in shots)
    times = [s["start"] + (s["end"] - s["start"]) * (k + .5) / count for s in (shots[i] for i in shown)
             for count in [max(1, round((12 - len(shown)) * (s["end"] - s["start"]) / total) + (len(shots) < 12))] for k in range(count)][:12]
    moments = [grab(clip, t, checks / f"moment-{i}.jpg", size=(480, round(480 / aspect / 2) * 2)) for i, t in enumerate(times)]
    spine["thing"] = handled(noted(model, sheet(moments, checks / "moments.jpg", 3), OBJECT.format(spine=spine["spine"]),
                                   notes / "object.txt", ""), times, shots)
    spine["noises"], spine["fires"] = noises, []
    if noises and weapons.shot_with_a_gun(about, held, spine["spine"], *spine["must"]):   # a shout is as sudden as a shot: look
        timed = [(float(t), words) for t, words in (line.split(" ", 1) for line in (notes / "heard.txt").read_text().splitlines() if " " in line)]
        spine["fires"] = weapons.fired(clip, model, checks, aspect, {chr(65 + i): f"{name}: {look}" for i, (name, look, _) in enumerate(spine["cast"])}, told(about), timed)
        say("  gunshots: " + (", ".join(f"{f['t']:.1f} s" + (f" by {f['by']}" if f["by"] else "") for f in spine["fires"]) or "none"))
    if spine["thing"]:
        say(f"  it turns on one object: {spine['thing']['name']}, in shots {', '.join(str(n + 1) for n in sorted(spine['thing']['keys']))}")
    return spine


def forget_plan(out):
    """A new plan may name other people in another order, so what was found and designed under the old letters goes too."""
    for name in ("spine", "spine-first", "effects", "object"):
        (out / "assets" / f"{name}.txt").unlink(missing_ok=True)
    for path in [*(out / "assets" / "checks").glob("*.txt"), *(out / "assets" / "page" / "cast").glob("*.*")]:
        if path.parent.name == "cast" or path.name.startswith(("hands-", "wide-", "who-", "clothes-", "look-", "acts-", "spine-", "bang-")):
            path.unlink()


def set_task(notes, width, front=None, night=False):
    """What the designer of a place is told. front: what stands before the people there."""
    front = None if (front or {}).get("behind") else front
    before = "" if not front else INSIDE.format(name=front["name"]) if front.get("inside") else STANDS_OPEN.format(name=front["name"]) if front.get("open") \
        else STANDS_BEFORE.format(name=front["name"], y=(.5 - front["top"]) * 10)
    return SET.format(notes=notes, width=width, left=-width / 2, right=width / 2) + before + (NIGHT if night else "")


def inside(shot):
    """Whether the people of this shot sit in a vehicle and are seen through its windscreen."""
    return bool((shot.get("front") or {}).get("inside"))


PAINT = """This is a film still. People sit in a {name}, seen from outside through its windscreen. Look at the {name} itself, not at the light: what colour is its paint
in daylight, and does a stripe of another colour run along its bonnet? {about}Answer at once with one line and nothing else, both colours as #rrggbb, such as
paint=#d03020, stripe=none"""


def aboard(shot, looked, names, letters):
    """The people of a shot in a vehicle, straight from the looks at it: behind glass and in the dark a tracker loses them, and nobody walks about in there.
    Who sits on which seat is what most looks say."""
    looked = [(t, [(letters[n - 1], p) for p in people if p["head"] and (n := named([p["who"]], names))]) for t, people in looked]
    looked = [(t, [cp for k, cp in enumerate(people) if cp[0] not in [c for c, _ in people[:k]]]) for t, people in looked]
    most = max((len(people) for _, people in looked), default=0)
    if not most:
        return []
    middle = lambda p: (p["box"][0] + p["box"][2]) / 2
    full = [sorted(people, key=lambda cp: middle(cp[1])) for _, people in looked if len(people) == most]
    crew = max(permutations(sorted({c for people in full for c, _ in people}), most), key=lambda order: sum(c == who for people in full for (c, _), who in zip(people, order)))
    spots = {}
    for t, people in looked:
        for c, p in zip(crew, [p for _, p in sorted(people, key=lambda cp: middle(cp[1]))]) if len(people) == most else people:
            spots.setdefault(c, []).append((t, p))
    crowd = []
    for c, seen in sorted(spots.items()):
        times, keys = [t for t, _ in seen], []
        for t in np.arange(shot["start"], shot["end"] + .05, .1):
            p = min(seen, key=lambda s: abs(s[0] - t))[1]
            keys.append({"t": round(float(t), 3), "box": [round(float(np.interp(t, times, [q["box"][k] for _, q in seen])), 4) for k in range(4)], "act": {k: p[k] for k in ("pose", "faces", "glasses", "legs")}})
        crowd.append({"pid": f"aboard-{c}", "who": c, "sure": True, "body": True, "notes": [], "note": seen[0][1]["who"], "tall": float(np.median([p["box"][3] - p["box"][1] for _, p in seen])), "keys": keys, "posed": False, "legs": False})
    return crowd


def rides(start, end):
    """The moments to look at people in a vehicle: they get in at the start, then every four seconds or so."""
    span = end - start
    return [start + span / 2] if span < 3 else [start + .5, *np.linspace(start + 2.2, end - .4, min(9, max(2, round(span / 4)))).tolist()]


def fitted(front, looked):
    """The windscreen where the people are: seen from outside they end at the bonnet and begin just under the roof."""
    seated = [p["box"] for _, people in looked for p in people if p["pose"] == "sit" and p["head"] and p["box"][3] - p["box"][1] > .08]
    if not seated:
        return front
    left, top, right, _ = front["glass"]
    low = float(np.median([b[3] for b in seated]))
    top = min(max(top, .02), max(.02, float(np.median([b[1] for b in seated])) - .07))
    left, right = min(left, *(b[0] - .03 for b in seated)), max(right, *(b[2] + .03 for b in seated))
    return {**front, "glass": [round(max(.03, left), 3), round(top, 3), round(min(.97, right), 3), round(min(.9, max(low, top + .15)), 3)], "top": round(low, 3)}


def painted(front, text):
    ink = {k: m.group(1) for k in ("paint", "stripe") if (m := re.search(k + r"\W*=\W*(#[0-9a-fA-F]{6})\b", text))}
    return {**front, "paint": ink.get("paint", front["paint"]), "stripe": ink.get("stripe", None if "stripe" in text else front["stripe"])}


def gloomy(picture):
    """Whether a still is so dark that it must be night: night scenes measured 21 to 30, the darkest others 39."""
    from PIL import Image, ImageStat
    return ImageStat.Stat(Image.open(picture).convert("L")).mean[0] < 36


def enlarge(shots, least=.35):
    """Somebody the idea needs must not be a speck: people of the cast who are small in the picture grow, from the feet up."""
    for person in (p for s in shots if s["wide"] for p in s["people"] if p.get("who") and p["tall"] < least and not inside(s)):
        for key in person["keys"]:
            grown(key, min(1.8, least / person["tall"]))


def act(clip, shots, letters, spine, model, checks, aspect, there, sightings=None):
    """Follow the cast through the wide shots, and play what they do where standing figures would miss it.
    there: {shot index: letters of those whom an earlier look found, or None if it saw nobody at all}. Others must at least be of some size. Asked where somebody is, the model finds them even in a close-up of a drumstick."""
    where = [p for m, w in zip(spine["must"], spine.get("where") or []) if acting.busy(m) or weapons.kinds(m) for p in w]   # work of the hands shows in close shots too
    jobs = {i: (s["start"], s["end"]) for i, s in enumerate(shots) if s["end"] - s["start"] >= .6 and not inside(s) and (s["wide"] or s["people"] and s["set"] in where)}
    if not jobs:
        return
    say(f"  the idea is something people do: following them through {len(jobs)} shots")
    cast = {c: f"{name}: {look}. In the scene: {doing}." for c, (name, look, doing) in zip(letters, spine["cast"])}
    found, names = acting.follow(clip, jobs, cast, spine["spine"], model, checks, aspect), [name for name, _, _ in spine["cast"]]
    for i, people in found.items():
        for c, beats in people.items():
            acting.unsheeted(beats, [p["box"] for _, some in (sightings or {}).get(i, []) for p in some if named([p["who"]], names) == ord(c) - 64])
    found = weapons.arm(found, shots, spine.get("fires", []))
    held = {kind for people in found.values() for beats in people.values() for b in beats for kind in b.get("holds", [])}
    if held & set(weapons.kinds(((spine["thing"] or {}).get("name") or ""))):   # it is in somebody's hand now, so it must not float there as well
        for shot in shots:
            shot.pop("thing", None)
    for i, people in sorted(found.items()):
        tall = lambda beats: sorted(b["box"][3] - b["box"][1] for b in beats)[len(beats) // 2]
        people = {c: beats for c, beats in people.items() if c in there[i] or tall(beats) > .2 and c not in shots[i].get("gone", ())} if there[i] is not None else {}
        if not people:
            continue
        if not shots[i]["wide"]:
            if working := acting.hands(shots[i], people):
                say(f"  shot {i + 1}: busy hands: {', '.join(working)}")
        elif acting.lively(people):
            acting.cast_shot(shots[i], people, aspect)
            say(f"  shot {i + 1}: " + "; ".join(f"{who} " + ", ".join(moves(beats)) + armed(beats) for who, beats in sorted(people.items())))
        else:
            carried(shots[i], people)


def armed(beats):
    held = list(dict.fromkeys(kind for b in beats for kind in b.get("holds", [])))
    return (f" with {' and '.join(held)}" if held else "") + ("".join(f", fires at {b['fired']} s" for b in beats if "fired" in b))


def carried(shot, people):
    """Nobody moves much here, so the tracked people stay; they only get what they hold."""
    for person in shot["people"]:
        beats = people.get(person.get("who")) or []
        for key in person["keys"] if any(b.get("holds") for b in beats) else []:
            holds = min(beats, key=lambda b: abs(b["t"] - key["t"])).get("holds", [])
            key["act"] = {**(key.get("act") or {"pose": "stand", "faces": "viewer", "glasses": None, "legs": True}), "holds": holds}


def moves(beats):
    """The poses of somebody in order, without repeats."""
    return [b["pose"] for n, b in enumerate(beats) if not n or beats[n - 1]["pose"] != b["pose"]]


def make(clip, scene, out, model, fps=24, about="", confirm=None, bodies=False):
    """confirm(spine) returns "" to go on, a correction to plan again with, or None to stop after the plan."""
    began = time.time()
    page, checks = out / "assets" / "page", out / "assets" / "checks"
    final = out / "final" / f"{Path(clip).stem}-remake.mp4"
    for folder in (page / "cast", page / "sets"):
        folder.mkdir(parents=True, exist_ok=True)
    checks.mkdir(exist_ok=True)
    final.parent.mkdir(exist_ok=True)
    shots, meta = read_shots(scene), scene["clip"]
    aspect = meta["width"] / meta["height"]
    say("2. planning: where is it, what is it about, and who matters")
    placed = rooms.settle(clip, shots, model, checks, aspect)
    spine = plan(clip, shots, out, model, about, aspect, placed)
    while confirm and (answer := confirm(spine)) != "":
        if answer is None:
            return None
        about = f"{about.strip()} {answer.strip()}".strip()
        (out / "assets" / "about.txt").write_text(about + "\n")
        forget_plan(out)
        spine = plan(clip, shots, out, model, about, aspect, placed)

    say("3. looking: who is where")
    sightings = {}
    if shots:
        people_wanted = "".join(f"- {n}: {look}\n" for n, look, _ in spine["cast"])
        hint = f"The scene: {spine['spine']}\nPeople who matter, list them wherever they can be seen, however small:\n{people_wanted}Often only ONE of them is in the picture, or half of one big face cut off by the edge: go by skin, hair and clothes, and do not make people out of blurred things behind. Strangers in the background are not them: use a name only if hair, build AND clothes fit, else say what they wear.\n" if people_wanted else ""
        size = (896, round(896 / aspect / 2) * 2)
        every = [(i, n, t) for i, shot in enumerate(shots) if shot["wide"] or shot["end"] - shot["start"] >= .4 for n, t in enumerate((rides if inside(placed[i]) else looks)(shot["start"], shot["end"]))]
        def look(one):
            i, n, t = one
            return spotted(noted(model, grab(clip, t, checks / f"wide-{i}-{n}.jpg", size=size), hint + SPOT, checks / f"wide-{i}-{n}.txt", ""), size)
        with ThreadPoolExecutor(max(1, int(getattr(model, "together", 1) or 1))) as crew:
            for (i, _, t), people in zip(every, crew.map(look, every)):
                sightings.setdefault(i, []).append((t, people))
        wide = {i: seen for i, seen in sightings.items() if shots[i]["wide"] and not inside(placed[i])}
        if wide:
            follow(clip, scene, wide, MODELS)
            shots = read_shots(scene)
    for n, effects in spine["effects"].items():
        shots[n]["effects"] = effects
    if spine["thing"]:
        for n, keys in spine["thing"]["keys"].items():
            shots[n]["thing"] = {**{k: spine["thing"][k] for k in ("name", "shape", "color", "size")}, "keys": keys}

    def middle_key(person):
        return person["keys"][len(person["keys"]) // 2]
    def best_key(person):   # the most frontal moment
        return min(person["keys"], key=lambda k: abs(k["head"]["yaw"]) + abs(k["head"]["pitch"]))
    letters = [chr(65 + i) for i in range(len(spine["cast"]))]
    bodies = [c for c, (name, look, _) in zip(letters, spine["cast"]) if dead(name, look)]
    for shot in shots:
        for person in shot["people"]:
            if len(bodies) == 1 and lying(person):
                person["who"], person["sure"] = bodies[0], True
            elif who := named(person["notes"], [name for name, _, _ in spine["cast"]]):
                person["who"], person["sure"] = letters[who - 1], True
        shot["people"] = [p for p in shot["people"] if p.get("sure") or not lying(p)]   # a body nobody named belongs to the scenery
    for i, shot in enumerate(shots):
        if inside(placed[i]):
            shot["wide"], shot["people"] = True, aboard(shot, sightings.get(i, []), [name for name, _, _ in spine["cast"]], letters)
    for line in beside(shots, sightings, [name for name, _, _ in spine["cast"]], letters):
        say(f"  {line}")
    everyone = [(i, s, p) for i, s in enumerate(shots) for p in s["people"]]
    waiting = sorted((n for n, (_, _, p) in enumerate(everyone) if not p.get("sure") and not background(p)), key=lambda n: -everyone[n][2]["tall"])   # the most visible people first
    for turn in range(2):   # the second turn asks again about anyone the answers left out
        for part, start in enumerate(range(0, len(waiting), 8)):
            some, tiles, notes = waiting[start:start + 8], [], ""
            for n, index in enumerate(some, 1):
                i, shot, person = everyone[index]
                key = middle_key(person) if whole(shot, person) else best_key(person)
                frame = key["box"] if whole(shot, person) else around(key["box"], 1.9, aspect)
                crop = around(key["box"], 1.1, aspect) if whole(shot, person) else around(key["box"], 3.4, aspect)
                if whole(shot, person) and person["tall"] >= .4:
                    crop = head_and_chest(key["box"], aspect)
                tiles.append(grab(clip, key["t"], checks / f"who-{index}.jpg", crop, (320, 320), frame))
                notes += f"\nTile {n} is from shot {i + 1}" + (f" and was seen as: {person['note']}." if person["note"] else ".")
            asked = hashlib.md5(json.dumps([[everyone[n][0], everyone[n][2]["keys"][0]["t"], middle_key(everyone[n][2])["box"]] for n in some] + [spine["cast"]]).encode()).hexdigest()[:6]
            text = noted(model, sheet(tiles, checks / f"who-{turn}-{part}.jpg", 4), WHO.format(
                cast="".join(f"{c} is {name}: {look}. {doing}.\n" for c, (name, look, doing) in zip(letters, spine["cast"])),
                spine=spine["spine"], who=" or ".join([f'"{c}"' for c in letters] + ["null"]), notes=notes), checks / f"who-{turn}-{part}-{asked}.txt", "")   # named by who is on it: an old answer about other people must not be reused
            describe([everyone[n][2] for n in some], text, letters)
        waiting = [n for n in waiting if "plain" not in everyone[n][2]]
    for shot in shots:
        only_once(shot["people"])
    clothes(clip, shots)
    for line in shirts(shots):
        say(f"  {line}, by the clothes")
    everyone = [(i, s, p) for i, s in enumerate(shots) for p in s["people"]]
    odd = doubtful(shots)
    for i in odd:   # a light suit does not turn into a dark one: ask again, beside pictures of the others
        known, tiles, marks = {}, [], []
        for j, s, p in everyone:
            if j not in odd and p.get("who") and len(p["keys"]) * p["tall"] > known.get(p["who"], (0,))[0]:
                known[p["who"]] = len(p["keys"]) * p["tall"], s, p
        there = [p for p in shots[i]["people"] if p.get("who") or p["tall"] >= .35]
        for mark, s, p in [(c, *known[c][1:]) for c in sorted(known)] + [(n, shots[i], p) for n, p in enumerate(there, 1)]:
            key = middle_key(p) if whole(s, p) else best_key(p)
            tiles.append(grab(clip, key["t"], checks / f"clothes-{i}-{mark}.jpg", around(key["box"], 1.1 if whole(s, p) else 3.4, aspect), (320, 320),
                              key["box"] if whole(s, p) else around(key["box"], 1.9, aspect)))
            marks.append(mark)
        text = noted(model, sheet(tiles, checks / f"clothes-{i}.jpg", 4, marks), SAME_CLOTHES.format(
            cast="".join(f"{c} is {name}: {look}. {doing}.\n" for c, (name, look, doing) in zip(letters, spine["cast"])), spine=spine["spine"]),
            checks / f"clothes-{i}.txt", "")
        answers = {int(n): who for n, who in re.findall(r"TILE\s*(\d+)[\s*]*:[\s*]*(\w+)", text)}
        better = renamed(shots, i, there, [who if (who := answers.get(n)) in letters else None for n in range(1, len(there) + 1)])
        say(f"  shot {i + 1}: somebody's clothes did not match, looked again: " + (", ".join(p.get("who") or "extra" for p in there) if better else "no better, names kept"))
    for line in undoubled(shots):
        say(f"  {line}")
    for _, _, person in everyone:   # somebody without a name or a description at least wears the right colour
        if not person.get("who") and not person.get("plain") and person["cloth"] is not None:
            person["plain"] = {"top": "#{2:02x}{1:02x}{0:02x}".format(*(int(v) for v in person["cloth"]))}
    for shot in shots:
        if shot["wide"]:
            shot["people"] = fewer(shot["people"])
    lay_down(shots, bodies)
    everyone = [(i, s, p) for i, s in enumerate(shots) for p in s["people"]]
    seen_as = {c: [(s, p) for _, s, p in everyone if p.get("who") == c] for c in letters}
    for c, (name, _, _) in zip(letters, spine["cast"]):
        say(f"  {c} is {name}" + ("" if seen_as[c] else ", but was not found in the picture"))

    middle = [(s["start"] + s["end"]) / 2 for s in shots]
    for shot, spot in zip(shots, placed):
        shot["set"], shot["front"] = spot["set"], spot["front"]
    colours = {}
    for i, shot in enumerate(shots):
        if inside(shot):
            shot["front"], name = fitted(shot["front"], sightings.get(i, [])), shot["front"]["name"]
            if name not in colours and (still := checks / f"wide-{i}-{len(sightings.get(i, [])) - 1}.jpg").exists():   # one look at the paint, so that it stays the same car
                colours[name] = noted(model, still, PAINT.format(name=name, about=f"The clip was described like this, which counts if it names a colour: {about.strip()}\n" if about.strip() else ""), checks / f"paint-{i}.txt", "")
            shot["front"] = painted(shot["front"], colours.get(name, ""))
            say(f"  shot {i + 1}: they sit in a {name}, paint {shot['front']['paint']}, stripe {shot['front']['stripe'] or 'none'}")
        shot["night"] = gloomy(checks / f"shot-{i}.jpg")
        for person in shot["people"] if inside(shot) else []:   # only the upper half shows above the bonnet
            person["legs"] = False
            for key in person["keys"]:
                key["act"] = {**(key.get("act") or {"faces": "viewer", "glasses": None}), "pose": "sit", "legs": False}
    if dark := [str(i) for i, s in enumerate(shots, 1) if s["night"]]:
        say(f"  night in shot {', '.join(dark)}")
    places = [[i for i, p in enumerate(placed) if p["set"] == f"S{n}"] for n in range(1, 1 + max(int(p["set"][1:]) for p in placed))]
    for i, s in enumerate(shots, 1):
        say(f"  shot {i}: {s['set']}, " + (", ".join(p.get("who") or "extra" for p in s["people"]) or "nobody"))
    enlarge(shots)
    if acting.called_for(about, spine["spine"], *spine["must"]):   # the idea is something people do: follow it closely
        names = [name for name, _, _ in spine["cast"]]
        there = {i: {p["who"] for p in s["people"] if p.get("who")} | {letters[n - 1] for _, people in sightings.get(i, []) for p in people if (n := named([p["who"]], names))}
                 - s.get("gone", set()) for i, s in enumerate(shots)}
        for i, seen in sightings.items():   # "drumsticks, no people visible" is an answer too
            if not there[i] and not shots[i]["people"] and not any(people for _, people in seen):
                there[i] = None
        act(clip, shots, letters, spine, model, checks, aspect, there, sightings)
        seen_as = {c: seen_as[c] or [(s, p) for s in shots for p in s["people"] if p.get("who") == c] for c in letters}
    cast = [c for c in letters if seen_as[c]]

    say(f"4. designing {len(cast)} characters and {len(places)} places")
    words = " ".join([about, spine["spine"], *spine["must"], *(part for who in spine["cast"] for part in who)]).lower()
    data = {"duration": meta["duration"], "chair": bool(re.search(r"\b(?:arm)?chairs?\b", words) or re.search(r"\b(?:sits?|sitting|seated)\b", words) and not re.search(r"\b(?:car|couch|sofa|bed|bench|floor|ground|horse|motorcycle|bike|toilet|throne|drums?|piano|grass|stairs?|steps)\b", words)), "silver": bool(re.search(r"\b(?:silver|chrome|nickel|shiny|steel)\b[\w\s-]{0,20}\b(?:gun|pistol|revolver|handgun)", words)), "width": meta["width"], "height": meta["height"], "shots": [
        {**{k: s[k] for k in ("start", "end", "wide", "set", "camera")}, "effects": s.get("effects", []), "thing": s.get("thing"), "front": s.get("front"), "night": s["night"], "fires": [f for f in spine.get("fires", []) if s["start"] <= f["t"] < s["end"]],
         "people": [{"who": p.get("who"), "plain": p.get("plain") or {}, "legs": p.get("legs", True), "body": bool(p.get("body")), "keys": p["keys"], **({"beats": p["beats"]} if p.get("beats") else {})} for p in s["people"]]} for s in shots]}
    data = json.loads(json.dumps(data), parse_float=lambda text: round(float(text), 4))
    if acting.loose_sticks(data["shots"]):
        say("  the drumsticks are in the hands, not loose")
    if bodies:
        from . import arms
        arms.apply(clip, out, data, MODELS)
    (page / "movie.js").write_text("export const movie = " + json.dumps(data, separators=(",", ":")) + ";\n")
    ffmpeg("-i", clip, "-vn", "-c:a", "aac", "-b:a", "160k", page / "sound.m4a") if has_sound(clip) else None
    maker = open_page(model, clip, page, checks)

    for letter in cast:
        ranked = sorted(seen_as[letter], key=lambda sp: (middle_key(sp[1]).get("act") or {}).get("faces") != "away" and sp[1]["tall"] * (1 if whole(*sp) else 2.5), reverse=True)
        picks = [(s, p, middle_key(p) if whole(s, p) else best_key(p)) for s, p in ranked[:2]]
        if len(picks) == 1:
            shot, person, _ = picks[0]
            picks.append((shot, person, person["keys"][len(person["keys"]) // 5]))
        stills = [grab(clip, k["t"], checks / f"look-{letter}-{i}.jpg", head_and_chest(k["box"], aspect) if whole(s, p) else around(k["box"], 3.4, aspect), (440, 440))
                  for i, (s, p, k) in enumerate(picks)]
        name, look, doing = spine["cast"][letters.index(letter)]
        known = f"The one meant is {name}: {look}. In the scene: {doing}. Where the stills are too small or dark to tell, go by this.\n"
        notes = noted(model, sheet(stills, checks / f"look-{letter}.jpg", 2), known + LOOK, page / "cast" / f"{letter}.txt", f"{name}: {look}")
        maker.design("cast", letter, TOY.format(notes=f"{name}: {look}. In the scene: {doing}. This must be plain at first sight.\n{notes}"))
    for n, group in enumerate(places, 1):
        before = [i for i in group if shots[i].get("front") and not shots[i]["front"].get("behind")]
        i = max(before or group, key=lambda i: shots[i]["end"] - shots[i]["start"])
        front = shots[i].get("front") if before else None
        notes = noted(model, grab(clip, middle[i], checks / f"look-S{n}.jpg", size=(672, round(672 / aspect / 2) * 2)), SEE,
                      page / "sets" / f"S{n}.txt", "The place where this happens: " + spine["spine"])
        width = 10 * aspect
        maker.design("sets", f"S{n}", set_task(notes + reminder(spine, f"S{n}"), width, front, shots[i]["night"]))

    data = rehearse(clip, out, model, maker, data, spine)
    keep_designs(out)
    say("5. rendering")
    finish(clip, out, model, maker, data, spine, final, fps)
    say(f"done in {(time.time() - began) / 60:.0f} min: {final}")


def moments_to_check(shots, checks):
    """Up to 12 moments that differ, more than one per shot where somebody acts: one still cannot show that somebody runs and is lifted."""
    chosen = [shots[i] for i in sorted(set(distinct([tiny(checks / f"scene-{n}.jpg") for n in range(len(shots))])))]
    several = max(1, 9 // len(chosen))
    return [min(s["end"] - .05, s["start"] + (s["end"] - s["start"]) * ((k + .6) / count))
            for s in chosen for count in [several if any(p.get("beats") for p in s["people"]) else 1] for k in range(count)]


def judged(model, stills, spine, checks, name):
    """What the model says about each thing that must be seen, and which of them are missing: (text, [must])."""
    (checks / f"{name}.txt").unlink(missing_ok=True)
    text = noted(model, sheet(stills, checks / f"{name}.jpg", 3), CHECK.format(spine=spine["spine"], must="\n".join(f"{n}. {m}" for n, m in enumerate(spine["must"], 1))),
                 checks / f"{name}.txt", "nobody looked: the model gave no answer").strip()
    return text, missing(text, spine["must"])


def missing(text, must):
    """[(must, what is missing)] from lines such as "2. **No** - she stands"."""
    found = []
    for n, rest in re.findall(r"^[\s*\-]*(\d+)[.):*]+[\s*]*(.+)$", text, re.M):
        said = re.search(r"\b(yes|no)\b\W*", rest, re.I)   # now and then the numbers of the stills come first: "2. 5, 10 - no: he stands"
        if said and said.group(1).lower() == "no" and 1 <= int(n) <= len(must):
            found.append((must[int(n) - 1], rest[said.end():].strip(" *")))
    return found


def rehearse(clip, out, model, maker, movie, spine):
    """Look at stills of the remake before the long rendering, and repair once what does not come across. A repair that does not help is dropped."""
    from . import feedback
    if not spine["must"]:
        return movie
    page, checks, shots, aspect = maker.page, maker.checks, movie["shots"], movie["width"] / movie["height"]
    times = [(s["start"] + s["end"]) / 2 for s in shots]
    wanted = moments_to_check(shots, checks)

    def stills(name):
        every = times + wanted
        maker.bench.shoot("stills", 640, round(640 / aspect / 2) * 2, ",".join(f"{t:.3f}" for t in every))
        for i in range(len(every)):
            maker.bench.fetch(f"still-{i}.jpg", checks / f"{name}-{i}.jpg")
        return [checks / f"{name}-{i}.jpg" for i in range(len(every))]
    try:
        say("  a first look at stills, before the long rendering")
        now = stills("try")
        text, lacks = judged(model, now[len(times):], spine, checks, "try")
        say("  " + " / ".join(text.splitlines()))
        if not lacks:
            return movie
        words = "These things do not come across yet: " + "; ".join(f"{m} (missing: {why or 'not to be seen'})" for m, why in lacks) + ". Change only what brings them across."
        before = json.dumps(movie), {p: p.read_text() for part in ("cast", "sets") for p in (page / part).glob("*.js")}
        found = feedback.work_out(clip, movie, now[:len(times)], spine, model, page, checks, words)
        done = feedback.carry_out(clip, movie, found, spine, model, maker, words)
        if not done:
            return movie
        feedback.save(page, movie)
        maker.bench.push(page / "movie.js")
        text, still = judged(model, stills("retry")[len(times):], spine, checks, "retry")
        say(f"  after the repair: {len(spine['must']) - len(still)} of {len(spine['must'])} come across, before {len(spine['must']) - len(lacks)}")
        if len(still) < len(lacks):
            return movie
        say("  that did not help; going back")
        movie = json.loads(before[0])
        for path, code_before in before[1].items():
            path.write_text(code_before)
        feedback.save(page, movie)
        maker.bench.push(page / "movie.js")
        for path in before[1]:
            maker.bench.push(path)
    except (RuntimeError, OSError) as error:   # an extra look must not cost the film
        say(f"  the look at stills failed ({str(error)[:200]}); going on")
    return movie


def finish(clip, out, model, maker, movie, spine, final, fps=24):
    """Render the page, make the comparison videos, ask whether the idea comes across, and clear the model machine."""
    page, checks, shots, aspect = maker.page, maker.checks, movie["shots"], movie["width"] / movie["height"]
    height = round(1280 / aspect / 2) * 2
    info = json.loads(maker.bench.shoot("movie", 1280, height, fps, maker.bench.workers).splitlines()[-1])
    for fault in info["faults"]:
        say("  replaced by a plain stand-in: " + fault)
    if not maker.bench.fetch("movie.mp4", final):
        raise RuntimeError("the rendered video is missing")
    side_by_side(clip, 0, final)
    from .showcase import four_panes
    four_panes(clip, 0, final, shots, MODELS)
    stills = [grab(final, t, checks / f"check-{i}.jpg", size=(480, round(480 / aspect / 2) * 2)) for i, t in enumerate(moments_to_check(shots, checks))]
    verdict = judged(model, stills, spine, checks, "check")[0] if spine["must"] else ""
    if spine["must"]:
        (out / "assets" / "check.txt").write_text(verdict + "\n")
        say("  does the idea come across? " + " / ".join(verdict.splitlines()))
    maker.bench.clear()


def has_sound(clip):
    return bool(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0",
                                str(clip)], capture_output=True, text=True).stdout.strip())
