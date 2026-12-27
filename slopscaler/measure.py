"""Measure face and pose and map the landmarks to kit channels."""
from itertools import combinations, permutations
from math import asin, atan2, degrees, exp, hypot

import cv2
import mediapipe as mp
import numpy as np


def bounded(value, lower=-1, upper=1):
    return max(lower, min(upper, float(value)))


def head_rotation(matrix):
    # Remove the scale and recover a proper rotation before decomposing YXZ.
    u, _, vh = np.linalg.svd(matrix[:3, :3])
    if np.linalg.det(u @ vh) < 0:
        u[:, -1] *= -1
    r = u @ vh
    pitch = asin(bounded(-r[1, 2]))
    if abs(r[1, 2]) < .999999:
        yaw, roll = atan2(r[0, 2], r[2, 2]), atan2(r[1, 0], r[1, 1])
    else:
        yaw, roll = atan2(-r[2, 0], r[0, 0]), 0
    return {key: degrees(value) for key, value in zip(("yaw", "pitch", "roll"), (yaw, pitch, roll))}, r


def kit_controls(shapes):
    b = shapes.__getitem__
    gaze = {}
    for side, sign in (("Left", 1), ("Right", -1)):
        gaze[side.lower()] = [
            bounded(2 * sign * (b("eyeLookOut" + side) - b("eyeLookIn" + side))),
            bounded(2 * (b("eyeLookUp" + side) - b("eyeLookDown" + side))),
        ]
    look = [(a + c) / 2 for a, c in zip(gaze["left"], gaze["right"])]
    kit = {"look": look}
    corners = []
    # MediaPipe sides are anatomical. The kit names the negative-X side L.
    for kit_side, anatomical in (("L", "Right"), ("R", "Left")):
        low = bounded(1.35 * b("eyeSquint" + anatomical), 0)
        kit["low" + kit_side] = low
        kit["lid" + kit_side] = bounded(
            .86 + .3 * b("eyeWide" + anatomical) - b("eyeBlink" + anatomical) - .20 * low, 0
        )
        kit["brow" + kit_side] = bounded(
            .6 * b("browOuterUp" + anatomical) + .65 * b("browInnerUp") - b("browDown" + anatomical)
        )
        corners.append(b("mouthSmile" + anatomical) - b("mouthFrown" + anatomical))
    mean = lambda name: (b(name + "Left") + b(name + "Right")) / 2
    kit.update(
        browTilt=bounded(mean("browOuterUp") - b("browInnerUp") + .6 * mean("browDown")),
        smile=bounded(1.4 * sum(corners) / 2),
        asym=bounded(1.6 * (corners[1] - corners[0])),
        press=bounded(mean("mouthPress"), 0),
        open=bounded(1.4 * b("jawOpen"), 0),
        mouthW=bounded(1 + .28 * mean("mouthStretch") + .2 * mean("mouthSmile")
                       - .28 * b("mouthPucker") - .2 * b("mouthFunnel"), .55, 1.45),
    )
    return kit, gaze


def box(points):
    points = np.asarray(points)
    return np.clip(np.stack((points.min(axis=0), points.max(axis=0))), 0, 1).ravel().tolist()


def matches(left, right, cost, limit):
    """Maximum-cardinality gated assignment, then minimum total distance."""
    for count in range(min(len(left), len(right)), 0, -1):
        choices = []
        for a in combinations(range(len(left)), count):
            for b in permutations(range(len(right)), count):
                pairs = list(zip(a, b))
                costs = [cost(left[i], right[j]) for i, j in pairs]
                if max(costs) <= limit:
                    choices.append((sum(costs), pairs))
        if choices:
            return min(choices)[1]
    return []


def inference_rgb(rgb):
    # Strong single-channel lighting leaves little chroma for either model.
    # Reuse the best-exposed channel with conservative contrast normalization.
    small = rgb[::8, ::8]
    means = small.mean(axis=(0, 1))
    dominant = int(means.argmax())
    if means[dominant] < 6 or sum(means) - means[dominant] > .09 * means[dominant]:
        return rgb
    lo, hi = np.percentile(small[:, :, dominant], (3, 99))
    if hi - lo < 18:
        return rgb
    channel = np.clip((rgb[:, :, dominant].astype(np.float32) - lo) * (230 / (hi - lo)) + 8, 0, 255)
    return cv2.cvtColor(channel.astype(np.uint8), cv2.COLOR_GRAY2RGB)


def detect(rgb, face_task, pose_task):
    h, w = rgb.shape[:2]
    scale = min(1, 640 / max(w, h))
    if scale < 1:
        rgb = cv2.resize(rgb, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
    image = mp.Image(image_format=mp.ImageFormat.SRGB, data=inference_rgb(rgb))
    poses = []
    for points in pose_task.detect(image).pose_landmarks:
        joints = [[p.x, p.y, p.visibility] for p in points]
        visible = [p[:2] for p in joints if p[2] >= .5]
        if visible:
            poses.append({"joints": joints, "box": box(visible)})
    result = face_task.detect(image)
    faces = []
    for points, categories, matrix in zip(
        result.face_landmarks, result.face_blendshapes, result.facial_transformation_matrixes
    ):
        blendshapes = {c.category_name: c.score for c in categories}
        head, axes = head_rotation(matrix)
        kit, gaze = kit_controls(blendshapes)
        faces.append({
            "points": [(p.x, p.y) for p in points], "axes": axes,
            "data": {"box": box([(p.x, p.y) for p in points]), "head": head,
                     "blendshapes": blendshapes, "gaze": gaze, "kit": kit},
        })
    pairs = dict(matches(
        poses, faces,
        lambda pose, face: hypot(*(np.array(pose["joints"][0][:2]) - face["points"][1])),
        .16,
    ))
    def duplicate(i, pose):
        if i in pairs:
            return False
        x, y, visibility = pose["joints"][0]
        return visibility >= .5 and any(
            hypot(x - poses[j]["joints"][0][0], y - poses[j]["joints"][0][1]) < .10
            and face["data"]["box"][0] <= x <= face["data"]["box"][2]
            and face["data"]["box"][1] <= y <= face["data"]["box"][3]
            for j, k in pairs.items() for face in (faces[k],)
        )

    detections = [
        {"pose": pose, "face": faces[pairs[i]] if i in pairs else None}
        for i, pose in enumerate(poses) if not duplicate(i, pose)
    ]
    detections += [{"pose": None, "face": face} for i, face in enumerate(faces) if i not in pairs.values()]
    # Prefer paired measurements, then face-only close-ups, then pose-only detections.
    detections.sort(key=lambda d: (d["face"] is None, d["pose"] is None))
    return detections[:2]


def soften(previous, current, dt, threshold):
    if isinstance(current, list):
        return [soften(a, b, dt, threshold) for a, b in zip(previous, current)]
    # Less filtering on large changes preserves blinks and sharp direction changes.
    lag = exp(-dt / .055) * max(0, 1 - abs(previous - current) / threshold)
    return current + lag * (previous - current)
