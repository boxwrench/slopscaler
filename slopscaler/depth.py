"""Sparse monocular inverse-depth samples and image-space comparisons."""
import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageDraw

from .tracking import torso


class Depth:
    def __init__(self, model):
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name

    def predict(self, rgb, size=336, clip=(5, 95)):
        """Inverse depth, 0 far to 1 near. 336 is enough for close-ups; people in wide shots need about 700."""
        height, width = rgb.shape[:2]
        scale = size / max(height, width)
        dimensions = tuple(max(28, round(n * scale / 14) * 14) for n in (width, height))
        image = cv2.resize(rgb, dimensions, interpolation=cv2.INTER_CUBIC)
        mean = np.array([.485, .456, .406], dtype=np.float32)
        std = np.array([.229, .224, .225], dtype=np.float32)
        tensor = ((image.astype(np.float32) / 255 - mean) / std).transpose(2, 0, 1)[None]
        depth = self.session.run(None, {self.input: np.ascontiguousarray(tensor)})[0][0]
        low, high = np.percentile(depth, clip)
        inverse = (depth - low) / max(float(high - low), 1e-6)
        return cv2.resize(inverse, (width, height), interpolation=cv2.INTER_LINEAR)


def sample_indices(frames, shot):
    start, end = shot["start_frame"], shot["end_frame"]
    count = min(7, max(1, int((shot["end"] - shot["start"]) / .38) + 1))
    targets = np.linspace(shot["start"], shot["end"], count + 2)[1:-1]
    times = np.array([frame["t"] for frame in frames[start:end]])
    return sorted({start + int(np.argmin(abs(times - target))) for target in targets})


def patch(depth, point, radius):
    height, width = depth.shape
    x, y = round(point[0] * (width - 1)), round(point[1] * (height - 1))
    if not (0 <= x < width and 0 <= y < height):
        return None
    values = depth[max(0, y - radius):y + radius + 1, max(0, x - radius):x + radius + 1]
    return float(np.median(values))


def body_regions(depth, detection):
    pose = detection["pose"]
    radius = max(2, round(min(depth.shape) * .014))
    if pose:
        joints = np.asarray(pose["joints"])
        shoulders = joints[[11, 12]]
        if min(shoulders[:, 2]) >= .55:
            mid = shoulders[:, :2].mean(axis=0)
            hips = joints[[23, 24]]
            down = hips[:, :2].mean(axis=0) - mid if min(hips[:, 2]) >= .55 else [0, .21]
            core = patch(depth, mid + .38 * np.asarray(down), radius * 2)
            if core is not None:
                hands = {}
                for name, indices in (("left", (15, 17, 19, 21)), ("right", (16, 18, 20, 22))):
                    values = [patch(depth, joints[i], radius) for i in indices if joints[i, 2] >= .55]
                    values = [v for v in values if v is not None]
                    if len(values) >= 2:
                        hands[name] = float(np.median(values))
                return core, "torso", hands
    bounds = torso(detection) or detection["box"]
    point = [(bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2]
    return patch(depth, point, radius * 2), "face" if detection["box_source"] == "face" else "box", {}


def ground(depth, background, detections):
    """A floor candidate requires visible feet and a coherent lower depth gradient."""
    h, w = depth.shape
    feet = []
    for detection in detections.values():
        pose = detection["pose"]
        if pose:
            feet.extend(y for x, y, visibility in pose["joints"][27:33]
                        if visibility >= .65 and .55 < y < .93 and 0 < x < 1)
    if not feet:
        return None
    top = max(.62, float(np.median(feet)) - .18)
    yy, xx = np.mgrid[:h:6, :w:6]
    keep = (yy >= top * h) & background[yy, xx]
    x, y = xx[keep] / w, yy[keep] / h
    z = depth[yy[keep], xx[keep]]
    if len(z) < 70 or np.ptp(y) < .15 or np.ptp(x) < .30:
        return None
    design = np.column_stack((x, y, np.ones_like(x)))
    fit = np.linalg.lstsq(design, z, rcond=None)[0]
    residual = z - design @ fit
    agreement = 1 - np.var(residual) / max(1e-6, np.var(z))
    if agreement < .72 or fit[1] < .25 or abs(fit[0]) > .75 * fit[1]:
        return None
    return {"across_image": round(float(fit[0]), 3), "down_image": round(float(fit[1]), 3),
            "agreement": round(float(agreement), 3)}


def analyze(depth, tracked, mask, i, t):
    h, w = depth.shape
    background = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST) > 0
    far = float(np.median(depth[background])) if background.mean() >= .12 else None
    people = {}
    for person, detection in tracked.items():
        core, region, hands = body_regions(depth, detection)
        if core is None:
            continue
        hand_data = {}
        for name, value in hands.items():
            delta = value - core
            hand_data[name] = {"torso_delta": round(delta, 3),
                               "relation": "in_front" if delta > .07 else "behind" if delta < -.07 else "unclear"}
        people[person] = {"near": round(core, 3), "region": region, "hands": hand_data,
                          "background_delta": None if far is None else round(core - far, 3)}
    order = sorted(people, key=lambda p: people[p]["near"], reverse=True)
    return {"frame": i, "t": t, "people": people, "near_to_far": order,
            "background_near": None if far is None else round(far, 3),
            "ground_candidate": ground(depth, background, tracked)}


def save_preview(rgb, depth, t, path):
    scale = min(1, 240 / max(depth.shape))
    size = tuple(max(1, round(n * scale)) for n in depth.shape[::-1])
    heat = cv2.applyColorMap(np.uint8(np.clip(depth, 0, 1) * 255), cv2.COLORMAP_MAGMA)[:, :, ::-1]
    image = Image.new("RGB", (2 * size[0], size[1] + 20))
    for i, data in enumerate((rgb, heat)):
        image.paste(Image.fromarray(data).resize(size), (i * size[0], 20))
    ImageDraw.Draw(image).text((5, 3), f"{t:.2f}s  |  brighter is nearer", fill="white")
    image.save(path)
