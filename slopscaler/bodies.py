"""Everybody in a wide shot: who is there, how they stand or sit, and how they move.

The first measuring pass tracks one or two bodies in the whole picture. Here every person is tracked inside their own box,
and the local model adds people the detector missed and says who has their back to the camera."""

import json
import re
from pathlib import Path

import cv2
import numpy as np

SPOT = """This is one frame of a film. List every person whose body is at least a fifth of the picture height, biggest first, 8 at most.
Include children and people seen from behind or partly hidden. One line of JSON per person and nothing else:
{"box": [left, top, right, bottom], "who": "a few words", "pose": "stand" or "sit" or "crouch" or "lie", "faces": "left" or "right" or "viewer" or "away", "glasses": true or false, "legs": true or false, "head": true or false}
The box is in fractions of the picture from 0 to 1. "faces" is where the face points: "away" means we see the back of the head.
"legs" is true only if the knees and feet can be seen in the picture, false if a table, another person or the edge of the picture hides them.
"head" is false if the head is outside the picture, so that only a shoulder, an arm or a leg shows.
Answer at once: rough boxes are fine, do not measure or check them twice, do not weigh who is who at length."""


def overlap(a, b):
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0
    return w * h / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h)


def spotted(text, size=(896, 504)):
    """The model's list of people; lines that make no sense are dropped."""
    found = []
    for line in re.findall(r"\{[^{}]*\}", text):
        try:
            row = json.loads(line)
            box = [float(v) for v in row["box"]]
            if max(box) > 2:   # now and then it answers in pixels of the picture it was shown
                box = [v / size[k % 2] for k, v in enumerate(box)]
            box = [min(1.0, max(0.0, v)) for v in box]
        except (ValueError, KeyError, TypeError):
            continue
        if len(box) == 4 and box[2] - box[0] > .02 and box[3] - box[1] >= .18 and not re.search(r"\bno (?:people|person|one)\b|\bnobody\b", str(row.get("who")).lower()):
            found.append({"box": box, "who": str(row.get("who") or "")[:60], "pose": row.get("pose") if row.get("pose") in ("sit", "crouch", "lie") else "stand",
                          "faces": row.get("faces") if row.get("faces") in ("left", "right", "away") else "viewer",
                          "glasses": row.get("glasses") if isinstance(row.get("glasses"), bool) else None,
                          "legs": row.get("legs") if isinstance(row.get("legs"), bool) else None, "head": row.get("head") is not False})
    return found[:8]


def looks(start, end):
    """The moments at which the model looks at a shot: one, or two if it is long enough for people to move about."""
    span = end - start
    return [start + span / 2] if span < 4 else [start + span * .15, start + span * .75]


def owner(face, people):
    """Which of the people in a look has this face: the box that begins about where the face does and has it inside."""
    x, y, tall = (face[0] + face[2]) / 2, (face[1] + face[3]) / 2, face[3] - face[1]
    near = [(abs(p["box"][1] - face[1]) / tall + .3 * abs((p["box"][0] + p["box"][2]) / 2 - x), n) for n, p in enumerate(people)
            if p["box"][0] <= x <= p["box"][2] and p["box"][1] <= y <= p["box"][3]]
    return people[min(near)[1]] if near and min(near)[0] < 1.5 else None


def relink(frames, patience=2.5):
    """The tracker now and then hands one number from body to body when people overlap. Follow each body by where it is instead: a
    track goes on only with a box that covers its last one. frames are changed in place."""
    last, names = {}, set()   # track: (time, box)
    for frame in frames:
        boxed = {pid: p for pid, p in frame["people"].items() if p and p.get("box")}
        rest = {pid: p for pid, p in frame["people"].items() if pid not in boxed}
        pairs = sorted(((overlap(box, p["box"]) - .05 * (frame["t"] - t) + .05 * (track == pid), track, pid) for track, (t, box) in last.items()
                        if frame["t"] - t <= patience for pid, p in boxed.items()), reverse=True)
        linked, taken = {}, set()
        for score, track, pid in pairs:
            if score > .3 and track not in linked and pid not in taken:
                linked[track] = boxed[pid]
                taken.add(pid)
        for pid in boxed:
            if pid not in taken:
                name = next(n for n in [pid, *(f"{pid}-{k}" for k in range(2, 10000))] if n not in names)
                linked[name] = boxed[pid]
                names.add(name)
        last.update({track: (frame["t"], p["box"]) for track, p in linked.items()})
        frame["people"] = {**{pid: p for pid, p in rest.items() if pid not in linked}, **linked}


def merge(frames, sightings):
    """Attach the model's sightings [(t, people)] to the tracks of one shot; a person without a track gets one.
    frames: scene frames of the shot, changed in place. Returns {pid: [(t, sighting)]}."""
    relink(frames)
    tracks, notes = {}, {}
    for frame in frames:
        for pid, person in frame["people"].items():
            if person and person.get("box"):
                tracks.setdefault(pid, []).append((frame["t"], person["box"]))
    for number, (t, people) in enumerate(sightings):
        pairs = sorted(((overlap(near[1], p["box"]) - .1 * min(2, abs(near[0] - t)), pid, i)
                        for pid, seen in tracks.items() for near in [min(seen, key=lambda s: abs(s[0] - t))]
                        for i, p in enumerate(people)), reverse=True)
        used, placed = set(), set()
        for score, pid, i in pairs:
            if score > .3 and pid not in used and i not in placed:
                used.add(pid), placed.add(i)
                notes.setdefault(pid, []).append((t, people[i]))
        for i, p in enumerate(people):
            if i not in placed:
                pid = f"m{number}-{i}"
                tracks[pid] = [(t, p["box"])]
                notes[pid] = [(t, p)]
    begin, end = frames[0]["t"], frames[-1]["t"]
    for pid, seen in tracks.items():
        known = sorted(seen + [(t, p["box"]) for t, p in notes.get(pid, []) if all(abs(t - s[0]) > .3 for s in seen)])
        times = [t for t, _ in known]
        sighted = len(seen) == 1 and pid.startswith("m")
        # the model saw one moment; someone it saw alone is taken to be there until its next look, or for the whole shot
        others = [t for t, _ in sightings if t != times[0]]
        low = begin if times[0] - begin <= 1 or (sighted and not any(t < times[0] for t in others)) else times[0]
        high = end if end - times[-1] <= 1 or (sighted and not any(t > times[-1] for t in others)) else times[-1]
        if sighted and any(t > times[-1] for t in others):
            high = min(t for t in others if t > times[-1]) - .01
        # seen at the first or last look: nothing says they came later or left before the cut, the tracker just lost them
        if sightings and any(t == sightings[0][0] for t, _ in notes.get(pid, [])):
            low = begin
        if sightings and any(t == sightings[-1][0] for t, _ in notes.get(pid, [])):
            high = end
        if len(seen) < 3 and not notes.get(pid):
            continue
        for frame in frames:
            if low <= frame["t"] <= high and not (frame["people"].get(pid) or {}).get("box"):
                box = [float(np.interp(frame["t"], times, [b[k] for _, b in known])) for k in range(4)]
                frame["people"][pid] = {"box": box, "face": None, "pose": None}
    return notes


def crop_pose(rgb, box, task):
    """Joints of the person in one box, in fractions of the whole picture, or None if they do not fit the box."""
    import mediapipe as mp
    h, w = rgb.shape[:2]
    bw, bh = box[2] - box[0], box[3] - box[1]
    x0, y0 = max(0, int((box[0] - .12 * bw) * w)), max(0, int((box[1] - .12 * bh) * h))
    x1, y1 = min(w, int((box[2] + .12 * bw) * w)), min(h, int((box[3] + .12 * bh) * h))
    crop = rgb[y0:y1, x0:x1]
    if min(crop.shape[:2]) < 16:
        return None
    zoom = 384 / crop.shape[0]
    crop = np.ascontiguousarray(cv2.resize(crop, None, fx=zoom, fy=zoom))
    found = task.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=crop)).pose_landmarks
    if not found:
        return None
    joints = [[(x0 + p.x * (x1 - x0)) / w, (y0 + p.y * (y1 - y0)) / h, p.visibility] for p in found[0]]
    return joints if fits(joints, box) else None


def fits(joints, box):
    """A skeleton that is far too small for the box, or sits beside it, belongs to somebody else or to nobody."""
    neck = [(joints[11][k] + joints[12][k]) / 2 for k in (0, 1)]
    hips = [(joints[23][k] + joints[24][k]) / 2 for k in (0, 1)]
    bw, bh = box[2] - box[0], box[3] - box[1]
    return (np.mean([j[2] for j in joints[:25]]) > .5 and hips[1] - neck[1] > .18 * bh
            and box[0] - .1 * bw < neck[0] < box[2] + .1 * bw and box[1] - .05 * bh < neck[1] < box[1] + .6 * bh)


def fill(rows):
    """Bridge moments without a skeleton with the nearest one, if most have one; otherwise use none, so nothing flickers."""
    have = [i for i, row in enumerate(rows) if row]
    if len(have) < .5 * len(rows) or not have:
        return [None] * len(rows)
    return [rows[min(have, key=lambda i: abs(i - n))] for n in range(len(rows))]


def nearness(depth, person):
    """How near a person is: the depth at the torso, or at the head if that is further, because then the torso is hidden
    behind somebody nearer. A head reading of nearly nothing has missed the head and hit the background."""
    from .depth import patch
    box, joints = person["box"], (person.get("pose") or {}).get("joints")
    middle, height = (box[0] + box[2]) / 2, box[3] - box[1]
    torso = [sum(joints[i][k] for i in (11, 12, 23, 24)) / 4 for k in (0, 1)] if joints else [middle, box[1] + .45 * height]
    head = joints[0][:2] if joints else [middle, box[1] + .12 * height]
    a, b = (patch(depth, [min(.99, max(.01, v)) for v in point], 6) for point in (torso, head))
    return b if .5 * a < b < a else a


def covered(depth, person):
    """How much nearer the picture gets right below somebody than they are: a table or a person in front of them makes it jump."""
    h, w = depth.shape
    left, _, right, low = person["box"]
    if low > .95:
        return None
    x0, x1 = int((left + .2 * (right - left)) * w), int((right - .2 * (right - left)) * w)
    reach = .12 * (low - person["box"][1])
    strip = depth[int(low * h):max(int(min(1, low + reach) * h), int(low * h) + 3), x0:max(x1, x0 + 3)]
    return float(np.median(strip)) - nearness(depth, person)


def backbone(depth, box):
    """The line of the back read off a person's outline in the depth map, for people without a skeleton (seen from behind).
    Returns [head x, head y, neck x, neck y, lean] in fractions of the picture, lean being sideways per downwards, or None."""
    h, w = depth.shape
    x0, x1 = max(0, int((box[0] - .03) * w)), min(w, int((box[2] + .03) * w))
    y0, y1 = max(0, int(box[1] * h)), min(h, int(box[3] * h))
    part = depth[y0:y1, x0:x1]
    if min(part.shape) < 24:
        return None
    flat = np.clip((part - part.min()) / max(float(np.ptp(part)), 1e-6) * 255, 0, 255).astype(np.uint8)
    level, mask = cv2.threshold(flat, 0, 1, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    count, names = cv2.connectedComponents(mask)
    if count < 2:
        return None
    mask = names == 1 + int(np.argmax([np.sum(names == n) for n in range(1, count)]))
    tall = len(mask)
    wide = np.convolve(np.pad(mask.sum(1), 2, mode="edge"), np.ones(5) / 5, "valid")
    rows = np.flatnonzero(wide > .08 * mask.shape[1])
    if len(rows) < .7 * tall or not .15 < mask.mean() < .85 or rows[0] > .2 * tall:
        return None
    middle = np.array([np.flatnonzero(row).mean() if row.any() else np.nan for row in mask])
    top = rows[0]
    a, b = top + int(.12 * tall), top + int(.42 * tall)
    neck = a + int(np.argmin(wide[a:b]))
    if wide[neck] > .92 * wide[top:neck].max() or wide[neck] > .8 * wide[neck:].max():
        return None   # no neck to be seen: not the outline of one person
    chest = np.arange(neck + int(.08 * tall), min(tall, neck + int(.55 * tall)))
    chest = chest[np.isfinite(middle[chest])]
    if len(chest) < 8:
        return None
    slope, start = np.polyfit(chest, middle[chest], 1)
    head = np.nanmean(middle[top:neck])
    spot = lambda x, y: [(x0 + x) / w, (y0 + y) / h]
    return [float(v) for v in (*spot(head, (top + neck) / 2), *spot(slope * neck + start, neck), np.clip(slope * h / w, -1, 1))]


def layers(frames):
    """Give each person person["z"]: who stands in front of whom at that moment, eased so nobody jumps through anybody."""
    seen = {}
    for n, frame in enumerate(frames):
        for pid, person in frame["people"].items():
            if person and person.get("near") is not None:
                seen.setdefault(pid, []).append((n, person["near"]))
    order = []
    for n, frame in enumerate(frames):
        here = {pid: p for pid, p in frame["people"].items() if p and p.get("box") and pid in seen}
        # too close to call: the one lower in the picture, or the shorter one, is in front
        score = {pid: float(np.interp(n, *zip(*seen[pid]))) + .04 * p["box"][3] + .04 * p["box"][1] for pid, p in here.items()}
        order = [pid for pid in order if pid in score] + sorted((pid for pid in score if pid not in order), key=score.get)
        for _ in order:   # swap neighbours only on a clear difference: when one covers the other, both readings land on the same person
            for i in range(len(order) - 1):
                if score[order[i]] > score[order[i + 1]] + .08:
                    order[i], order[i + 1] = order[i + 1], order[i]
        for rank, pid in enumerate(order):
            here[pid]["rank"] = rank
    for n, frame in enumerate(frames):
        for pid, person in frame["people"].items():
            if person and "rank" in person:
                near = [f["people"][pid]["rank"] for f in frames[max(0, n - 3):n + 4] if (f["people"].get(pid) or {}).get("rank") is not None]
                person["z"] = round(1.6 * sum(near) / len(near) - 1, 3)


def follow(clip, scene, sightings, models):
    """Track every person of every wide shot in their own box. sightings: {shot index: [(t, people)]}. Changes scene."""
    import mediapipe as mp
    from .depth import Depth
    from .video import read_clip
    depth = Depth(Path(models) / "depth_anything_v2_small.onnx")
    vision = mp.tasks.vision
    notes, wanted = {}, {}
    for index, seen in sightings.items():
        frames = [f for f in scene["frames"] if f["shot"] == index]
        notes[index] = merge(frames, seen)
        for frame in frames:
            for pid, person in frame["people"].items():
                if person and person.get("box") and person["box"][3] - person["box"][1] >= .1:
                    said = notes[index].get(pid)
                    person["act"] = {k: min(said, key=lambda s: abs(s[0] - frame["t"]))[1][k] for k in ("pose", "faces", "glasses", "legs")} if said else None
                    person["notes"] = [s[1]["who"] for s in said or []]
                    person["note"] = max(said, key=lambda s: len(s[1]["who"]))[1]["who"] if said else ""
                    wanted.setdefault(id(frame), []).append(person)
    options = vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(Path(models) / "pose_landmarker_full.task"),
                                          delegate=mp.tasks.BaseOptions.Delegate.CPU),
        num_poses=1, min_pose_detection_confidence=.3, min_pose_presence_confidence=.3)
    looked = 0
    with vision.PoseLandmarker.create_from_options(options) as task:
        for (rgb, _), frame in zip(read_clip(Path(clip)), scene["frames"]):
            people = wanted.get(id(frame), [])
            for person in people:
                away = (person.get("act") or {}).get("faces") == "away"   # seen from behind, it finds somebody else's body
                joints = None if away else crop_pose(rgb, person["box"], task)
                person["pose"] = {"joints": joints} if joints else None
            looked = looked + 1 if people else 0
            if people and looked % 6 == 1:   # four times a second is plenty for who is in front
                view = depth.predict(rgb, 700, (1, 99.5))
                for person in people:
                    person["near"] = nearness(view, person)
                    person["covered"] = covered(view, person)
                    person["spine"] = backbone(view, person["box"]) if not person["pose"] else None
    for index in sightings:
        layers([f for f in scene["frames"] if f["shot"] == index])
        runs = {}
        for frame in scene["frames"]:
            if frame["shot"] == index:
                for pid, person in frame["people"].items():
                    if person and person.get("box"):
                        away = (person.get("act") or {}).get("faces") == "away"
                        runs.setdefault((pid, away), []).append(person)
        for people in runs.values():
            for person, joints in zip(people, fill([(p.get("pose") or {}).get("joints") for p in people])):
                person["pose"] = {"joints": joints} if joints else None
                person["made_up"] = not joints
            times = [n for n, p in enumerate(people) if p.get("spine")]
            looks_taken = sum("spine" in p for p in people)
            steady = len(times) >= max(1, .5 * looks_taken)   # a line seen only now and then would jerk about
            known = [people[i]["spine"] for i in times]
            for n, person in enumerate(people):
                line = [float(np.interp(n, times, [k[v] for k in known])) for v in range(5)] if steady and person["made_up"] else None
                person["back"] = line
