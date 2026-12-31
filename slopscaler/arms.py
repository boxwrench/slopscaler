"""Real arms (--bodies): a second body tracker finds everybody in the picture at once, and its arms replace the stock ones.

The model still says who is who and what they do; the toys keep their place and size. Only elbows and wrists are taken over, measured in torsos from
the person's own shoulders, so that they fit a toy with a big head. Whoever the model did not name, such as people on a television, is left alone."""

import json
import zipfile
from pathlib import Path

import numpy as np

NAME, SIZE = "rtmo-m.onnx", 89269977
ZIP = ("https://download.openmmlab.com/mmpose/v1/projects/rtmo/onnx_sdk/rtmo-m_16xb16-600e_body7-640x640-39e78cc4_20231211.zip", 82659451,
       "6b9d3be1323cc030444f731bbe593ea61f59b9481e23da2f8b60cb4b72136e16")
STOCK = ("swing", "aim", "fall", "lie", "lifted", "carried", "lifting", "hurt")   # these must read at first sight, or the body is not upright
RATE = 10   # looks per second


def fetch(models):
    """The tracker's file, downloaded the first time it is wanted."""
    target = Path(models) / NAME
    if not target.exists() or target.stat().st_size != SIZE:
        from .server import say
        from .setup import fetch as get
        say(f"  fetching the body tracker once, {ZIP[1] / 1e6:.0f} MB")
        packed = target.with_suffix(".zip")
        get(ZIP[0], packed, *ZIP[1:])
        with zipfile.ZipFile(packed) as box:
            part = target.with_suffix(".part")
            part.write_bytes(box.read("end2end.onnx"))
        part.replace(target)
        packed.unlink()
    return target


def spot(session, rgb):
    """Everybody in one picture: [{"box", "score", "joints": 17 x (x, y, score)}], in fractions of the picture."""
    import cv2
    h, w = rgb.shape[:2]
    s = 640 / max(h, w)
    small = cv2.resize(rgb, (round(w * s), round(h * s)))[:, :, ::-1]
    canvas = np.full((640, 640, 3), 114, np.float32)
    canvas[:small.shape[0], :small.shape[1]] = small
    dets, joints = (out[0] for out in session.run(None, {"input": canvas.transpose(2, 0, 1)[None]}))
    return single([{"box": (d[:4] / s / [w, h, w, h]).round(4).tolist(), "score": round(float(d[4]), 3),
                    "joints": np.c_[j[:, :2] / s / [w, h], j[:, 2]].round(4).tolist()} for d, j in zip(dets.reshape(len(dets), -1), joints) if d[4] > .3])


def single(found):
    """It likes to find the same person twice, in a small box and a big one: the surer one stays."""
    kept = []
    for one in sorted(found, key=lambda p: -p["score"]):
        a, tall = np.array(one["joints"]), one["box"][3] - one["box"][1]
        def same(other):
            b = np.array(other["joints"])
            both = (a[:, 2] > .3) & (b[:, 2] > .3)
            return both.sum() >= 2 and np.median(np.hypot(*(a[both, :2] - b[both, :2]).T)) < .12 * tall
        if not any(same(other) for other in kept):
            kept.append(one)
    return kept


def watch(clip, models, kept):
    """[(t, people)] ten times a second, kept in a file."""
    if kept.exists():
        return json.loads(kept.read_text())
    import onnxruntime
    from .video import read_clip
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 4
    session = onnxruntime.InferenceSession(str(fetch(models)), options, providers=["CPUExecutionProvider"])
    rows, t, due = [], 0.0, 0.0
    for rgb, delay in read_clip(Path(clip)):
        if t >= due - 1e-6:
            rows.append([round(t, 3), spot(session, rgb)])
            due = t + 1 / RATE - delay / 2
        t += delay
    kept.write_text(json.dumps(rows, separators=(",", ":")))
    return rows


def cost(key, one):
    """How badly a found body fits a person of the scene; None if it cannot be the same."""
    from .bodies import overlap
    box = key["box"]
    if key.get("kit") and key.get("head") and not key.get("act"):   # a close shot: the box is only the face
        face = [j for j in one["joints"][:5] if j[2] > .3]
        if not face:
            return None
        x, y = np.mean([j[:2] for j in face], axis=0)
        off = max(abs(x - (box[0] + box[2]) / 2) / (box[2] - box[0]), abs(y - (box[1] + box[3]) / 2) / (box[3] - box[1]))
        return off if off < .7 else None
    inside = [min(1, max(0, v)) for v in box]
    same = overlap(inside, one["box"]) if inside[2] > inside[0] and inside[3] > inside[1] else 0
    return 1 - same if same > .25 else None


def pair(keys, found):
    """{who: body} for one moment, the best fits first."""
    fits = sorted((c, who, n) for who, key in keys.items() for n, one in enumerate(found) if (c := cost(key, one)) is not None)
    out, used = {}, set()
    for _, who, n in fits:
        if who not in out and n not in used:
            out[who] = found[n]
            used.add(n)
    return out


def track(seen, aspect):
    """seen: [(t, joints)] of one person in one shot. Returns (left arm, right arm) as they lie in the picture, each None or (times, values), with
    values of elbow and wrist, right and up from the shoulder, in torsos."""
    J = np.array([j for _, j in seen], float)
    times = np.array([t for t, _ in seen])
    at = J[:, :, :2] * [aspect, 1]
    sure = J[:, :, 2]
    chest = sure[:, 5:7].min(axis=1) > .4
    whole = chest & (sure[:, 11:13].min(axis=1) > .4)
    long = np.hypot(*(at[:, 5:7].mean(axis=1) - at[:, 11:13].mean(axis=1)).T)
    broad = np.hypot(*(at[:, 5] - at[:, 6]).T) * 1.35
    torso = float(np.median(long[whole])) if whole.sum() >= .3 * len(J) else float(np.median(broad[chest])) if chest.any() else 0
    if torso < .03:
        return None, None
    turned = np.median(at[chest, 5, 0] - at[chest, 6, 0]) < 0   # usually somebody's left shoulder is on the right of the picture
    arms = []
    for side in ((0, 1) if turned else (1, 0)):
        s, e, w = 5 + side, 7 + side, 9 + side
        good = (sure[:, s] > .4) & (sure[:, e] > .4) & (sure[:, w] > .35) & (J[:, w, 1] < 1.02)
        if good.sum() < max(3, .6 * len(J)):   # an arm seen only now and then would jump about
            arms.append(None)
            continue
        v = np.c_[at[good, e] - at[good, s], at[good, w] - at[good, s]] * [1, -1, 1, -1] / torso
        for a in (0, 2):   # an arm is not longer than an arm
            reach = np.hypot(v[:, a], v[:, a + 1]) / (.85 if a == 0 else 1.6)
            v[:, a:a + 2] /= np.maximum(1, reach)[:, None]
        padded = np.vstack([v[:1], v, v[-1:]])
        v = np.median(np.stack([padded[:-2], padded[1:-1], padded[2:]]), axis=0)   # one wild moment does not count
        arms.append((times[good], v))
    return tuple(arms)


def dress(movie, rows):
    """Put the arms into the scene. Returns {shot number: [who]}."""
    aspect, done = movie["width"] / movie["height"], {}
    for number, shot in enumerate(movie["shots"], 1):
        people = {n: p for n, p in enumerate(shot["people"]) if p["keys"] and not (shot.get("front") or {}).get("inside")}
        seen = {}
        for person in people.values():
            for key in person["keys"]:
                key.pop("arms", None)
        for t, found in rows:
            if not shot["start"] <= t < shot["end"]:
                continue
            near = {n: min(p["keys"], key=lambda k: abs(k["t"] - t)) for n, p in people.items()}
            for n, one in pair({n: k for n, k in near.items() if abs(k["t"] - t) < .3}, found).items():
                seen.setdefault(n, []).append((t, one["joints"]))
        for n, moments in seen.items():
            person, keys = people[n], people[n]["keys"]
            if len(moments) < max(3, .5 * RATE * (keys[-1]["t"] - keys[0]["t"])):
                continue
            arms, used = track(moments, aspect), False
            if not any(arms):
                continue
            for key in keys:
                if (key.get("act") or {}).get("pose") in STOCK or key.get("busy") in STOCK:
                    continue
                key["arms"] = [[round(float(np.interp(key["t"], a[0], a[1][:, v])), 3) for v in range(4)] if a else None for a in arms]
                used = True
            if used:
                done.setdefault(number, []).append(person.get("who") or "extra")
    return done


def apply(clip, out, movie, models):
    from .server import say
    say("  following everybody's arms with the second tracker")
    done = dress(movie, watch(clip, models, Path(out) / "assets" / "measured" / "bodies.json"))
    movie["bodies"] = True
    say("  real arms in " + (", ".join(f"shot {n}: {' '.join(who)}" for n, who in done.items()) or "no shot: nobody's arms can be seen well enough"))
    return done
