"""Pack one shot of a scene.json into a small offline motion.js that a meme page can import."""

import json

HEADER = """// Measured motion of the clip. Do not edit or read the data line; just import and call:
//   faceAt(t)  -> pose for the kit face: face.set(faceAt(t))   (already exaggerated for a cartoon)
//   headAt(t)  -> {pitch, yaw, roll} radians: head.rotation.set(h.pitch, h.yaw, h.roll, 'YXZ')
//   spotAt(t)  -> {x, y, size}: face centre as a fraction of the frame (x right, y DOWN) and face height / frame height
import { createPlayer } from './slopscaler.js';
"""
BODY = """
const player = createPlayer(scene); export const duration = player.duration;
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const apart = (a, b, g) => { const m = (a + b) / 2; return [m + (a - m) * g, m + (b - m) * g]; };
// a squint narrows the eye but never shuts it; a real blink (below 0.3) still closes
const lid = v => { v = clamp(v, 0, 1); return v < .3 ? v * .7 / .3 : .7 + .25 * (v - .3) / .7; };
let lastFace = {}, lastHead = { pitch: 0, yaw: 0, roll: 0 };
export function headAt(t) {
  const h = player.headAt(t); if (h) lastHead = { pitch: h.pitch * 1.5, yaw: h.yaw * 1.5, roll: h.roll * 1.5 };
  return { ...lastHead };
}
export function faceAt(t) {
  const f = player.faceAt(t); if (!f) return { ...lastFace }; const g = 1.7;
  [f.browL, f.browR] = apart(f.browL, f.browR, g).map(v => clamp(v * g, -1.6, 1.8));
  [f.lidL, f.lidR] = apart(f.lidL, f.lidR, g).map(lid);
  [f.lowL, f.lowR] = apart(f.lowL, f.lowR, g).map(v => .4 * clamp(v, 0, 1));
  f.look = [clamp(f.look[0], -1, 1), clamp(headAt(t).pitch, -1, 1)];   // measured vertical gaze is unreliable
  f.asym = clamp(f.asym * g, -1, 1); f.open = clamp(f.open * 2.5, 0, 1); return lastFace = f;
}
const boxes = scene.frames.filter(f => f.people.p?.face).map(f => [f.t, f.people.p.face.box]);
export function spotAt(t) {
  const u = ((t % duration) + duration) % duration; let i = 0;
  while (i + 1 < boxes.length && boxes[i + 1][0] <= u) i++;
  const [ta, a] = boxes[i], [tb, b] = boxes[i + 1] ?? boxes[i], w = tb > ta ? clamp((u - ta) / (tb - ta), 0, 1) : 0;
  const m = a.map((v, k) => v + (b[k] - v) * w);
  return { x: (m[0] + m[2]) / 2, y: (m[1] + m[3]) / 2, size: m[3] - m[1] };
}
"""


def main_person(frames):
    count = {}
    for frame in frames:
        for pid, person in frame["people"].items():
            if person and person.get("face"):
                count[pid] = count.get(pid, 0) + 1
    if not count:
        raise ValueError("no face was measured in this shot")
    return max(count, key=count.get)


def pack(scene, shot=0):
    """Return (motion.js text, info dict, key moments in clip seconds) for the main person of one shot."""
    spec = scene["shots"][shot]
    start, duration = spec["start"], spec["end"] - spec["start"]
    frames = [f for f in scene["frames"] if f["shot"] == shot]
    pid = main_person(frames)
    kept, pitches = [], []
    for frame in frames:
        face = (frame["people"].get(pid) or {}).get("face")
        if face:
            pitches.append((face["head"]["pitch"], frame["t"]))
        person = {"face": {key: face[key] for key in ("kit", "head", "box")}} if face else None
        kept.append({"t": frame["t"] - start, "shot": 0, "people": {"p": person}})
    clip = {**scene["clip"], "duration": duration, "frame_count": len(kept)}
    data = {"version": scene["version"], "clip": clip, "people": {"p": {}}, "frames": kept}
    data = json.loads(json.dumps(data), parse_float=lambda text: round(float(text), 4))
    text = HEADER + "const scene = " + json.dumps(data, separators=(",", ":")) + ";" + BODY
    info = {"duration_s": duration, "width": clip["width"], "height": clip["height"],
            "fps": clip["fps"], "frames": len(kept)}
    # the most upright and the most tilted moments show the look and the action
    return text, info, [max(0.0, t) for t in (min(pitches)[1], max(pitches)[1])]
