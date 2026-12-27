"""Estimate background similarity transforms in source image coordinates."""
from math import atan2, degrees, hypot

import cv2
import numpy as np


def background(rgb, detections):
    height, width = rgb.shape[:2]
    scale = min(1, 640 / max(width, height))
    gray = cv2.cvtColor(cv2.resize(rgb, (round(width * scale), round(height * scale))),
                        cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    mask = np.full_like(gray, 255)
    for detection in detections:
        left, top, right, bottom = detection["box"]
        pad = .025
        face = detection["face"]
        if face and (right - left > .50 or detection["box_source"] == "face"):
            # A close-up detector rectangle can cover the whole image. Keep
            # the exterior corners around the head and shoulder silhouette.
            points = np.asarray(face["points"])
            x1, y1, x2, y2 = face["data"]["box"]
            center = np.array([(x1 + x2) / 2, (y1 + y2) / 2])
            expanded = center + (points - center) * [1.38, 1.35] - [0, .045 * (y2 - y1)]
            cv2.fillConvexPoly(mask, cv2.convexHull(np.int32(expanded * [w, h])), 0)
            span = x2 - x1
            shoulder = y2 - .18 * (y2 - y1)
            lower_left = min(x1 - .45 * span, left) if detection["box_source"] == "detector" else x1 - .45 * span
            lower_right = max(x2 + .45 * span, right) if detection["box_source"] == "detector" else x2 + .45 * span
            polygon = [[x1 + .03 * span, shoulder], [x2 - .03 * span, shoulder],
                       [lower_right, 1], [lower_left, 1]]
            cv2.fillConvexPoly(mask, np.int32(np.asarray(polygon) * [w, h]), 0)
        else:
            cv2.rectangle(mask, (round((left - pad) * w), round((top - pad) * h)),
                          (round((right + pad) * w), round((bottom + pad) * h)), 0, -1)
    return gray, mask, scale


def fit(a, b, shape, minimum=8):
    if len(a) < minimum:
        return None
    matrix, inliers = cv2.estimateAffinePartial2D(
        np.ascontiguousarray(a), np.ascontiguousarray(b), method=cv2.RANSAC, ransacReprojThreshold=2, maxIters=800, confidence=.99)
    if matrix is None:
        return None
    inside = inliers.ravel().astype(bool)
    h, w = shape
    support = a[inside].reshape(-1, 2)
    spread = np.ptp(support, axis=0)
    if len(support) < minimum or inside.mean() < .5 or min(spread) < 10 or max(spread / [w, h]) < .12:
        return None
    zoom = hypot(*matrix[:, 0])
    if not .45 < zoom < 2.2:
        return None
    return np.vstack((matrix, [0, 0, 1])), int(inside.sum())


def flow(previous, current):
    old, mask, _ = previous
    new, target_mask, _ = current
    points = cv2.goodFeaturesToTrack(old, 260, .008, 7, mask=mask, blockSize=5)
    if points is None:
        return None
    options = dict(winSize=(19, 19), maxLevel=3)
    moved, forward, _ = cv2.calcOpticalFlowPyrLK(old, new, points, None, **options)
    back, backward, _ = cv2.calcOpticalFlowPyrLK(new, old, moved, None, **options)
    keep = (forward.ravel() > 0) & (backward.ravel() > 0)
    keep &= np.linalg.norm(back[:, 0] - points[:, 0], axis=1) < 1.25
    x, y = moved[:, 0].round().astype(int).T
    h, w = new.shape
    keep &= (x >= 3) & (y >= 3) & (x < w - 3) & (y < h - 3)
    keep &= target_mask[y.clip(0, h - 1), x.clip(0, w - 1)] > 0
    return fit(points[keep], moved[keep], new.shape)


def supported(step, image):
    if step is None:
        return None
    mask = image[1]
    if step[1] < 15 and cv2.countNonZero(mask) < .035 * mask.size:
        return None
    return step


def prominent_face(detections):
    faces = [d["face"] for d in detections if d["face"] is not None]
    return faces[0] if len(faces) == 1 else None


def subject_step(previous, current, old_face, face):
    if old_face is None or face is None:
        return None
    if any(abs(face["data"]["head"][axis] - old_face["data"]["head"][axis]) > 6 for axis in ("yaw", "pitch", "roll")):
        return None
    features = []
    for image, person in ((previous, old_face), (current, face)):
        gray, _, scale = image
        h, w = gray.shape
        mask = np.zeros_like(gray)
        points = np.int32(np.asarray(person["points"]) * [w, h])
        cv2.fillConvexPoly(mask, cv2.convexHull(points), 255)
        features.append((gray, mask, scale))
    step = flow(*features)
    if step is None or step[1] < 20:
        return None
    return hypot(*step[0][:2, 0])


def weak_background_reframe(step, earlier_step, diff, old_face, face):
    """Flag a framing discontinuity even when the background solve fails."""
    delta, similarity, _, flash = diff
    if flash or step is not None or earlier_step is None or earlier_step[1] > 25:
        return False
    if not (.05 <= delta < .12 and similarity < .92 and old_face and face):
        return False
    a, b = old_face["data"]["box"], face["data"]["box"]
    if min(a[2] - a[0], b[2] - b[0]) < .25:
        return False
    vertical_change = abs(np.log((b[3] - b[1]) / (a[3] - a[1])))
    horizontal_change = abs(np.log((b[2] - b[0]) / (a[2] - a[0])))
    return min(vertical_change, horizontal_change) >= .045


class Camera:
    def __init__(self):
        self.previous = self.reference = None
        self.path = np.eye(3)
        self.last_step = None
        self.anchored = True
        self.sift = cv2.SIFT_create(nfeatures=450, contrastThreshold=.021)
        self.matcher = cv2.BFMatcher()

    def feature_match(self, previous, current):
        a, ad = self.sift.detectAndCompute(previous[0], previous[1])
        b, bd = self.sift.detectAndCompute(current[0], current[1])
        if ad is None or bd is None or min(len(ad), len(bd)) < 2:
            return None
        reverse = {m.queryIdx: m.trainIdx for m in self.matcher.match(bd, ad)}
        matches = []
        for first, second in self.matcher.knnMatch(ad, bd, k=2):
            if first.distance < .73 * second.distance and reverse[first.trainIdx] == first.queryIdx:
                matches.append((a[first.queryIdx].pt, b[first.trainIdx].pt))
        if not matches:
            return None
        x, y = np.asarray(matches, dtype=np.float32).transpose(1, 0, 2)
        return fit(x, y, current[0].shape, minimum=7)

    def step(self, image, diff):
        if self.previous is None:
            return None
        delta, similarity, _, flash = diff
        if flash or (delta > .06 and similarity < .94):
            wide = supported(self.feature_match(self.previous, image), image)
            if wide is not None:
                return wide
        return supported(flow(self.previous, image), image)

    def update(self, image, step, cut, t):
        gray, _, scale = image
        center = np.array([gray.shape[1] / 2, gray.shape[0] / 2, 1])
        first = self.previous is None
        self.previous = image
        if first or cut:
            self.path = np.eye(3)
            self.reference = image, self.path, t, 0
            self.last_step = None
            self.anchored = True
            return self.sample(center, scale, 0, None)

        reference, origin, when, missed = self.reference
        # Bridge isolated flashes with a direct background match to the last
        # measured reference. After a long gap the missing displacement is unknown.
        direct = None
        if t - when <= .35 and (missed or step is None):
            direct = supported(flow(reference, image), image)
        if direct is not None:
            matrix, count = direct
            self.path = matrix @ origin
        elif step is not None:
            matrix, count = step
            self.path = matrix @ self.path
            if missed:
                self.anchored = False
        else:
            self.reference = reference, origin, when, missed + 1
            self.last_step = None
            return None
        shake = None
        if self.last_step is not None and step is not None and not missed:
            shake = float(np.linalg.norm((matrix - self.last_step) @ center) / (2 * scale))
        self.last_step = matrix if not missed else None
        self.reference = image, self.path, t, 0
        return self.sample(center, scale, count, shake)

    def sample(self, center, scale, count, shake):
        shift = (self.path @ center - center)[:2] / scale
        return {"pan_x": round(float(shift[0]), 3), "pan_y": round(float(shift[1]), 3),
                "zoom": round(hypot(*self.path[:2, 0]), 6),
                "roll": round(degrees(atan2(self.path[1, 0], self.path[0, 0])), 4),
                "shake": None if shake is None else round(shake, 3), "inliers": count,
                "anchored": self.anchored}


def punch_in(step):
    if step is None:
        return False
    matrix, support = step
    zoom = hypot(*matrix[:2, 0])
    return support >= 10 and abs(np.log(zoom)) >= .13


def camera_summary(frames):
    measured = [f for f in frames if f["camera"] is not None and f["camera"]["anchored"]]
    if len(measured) < 4:
        return None
    # Find a sustained run of directional zoom, allowing small reversals
    # from feature noise. Trim the stable lead-in and tail.
    segments = []
    for direction in (1, -1):
        start = end = None
        for a, b in zip(measured, measured[1:]):
            speed = direction * np.log(b["camera"]["zoom"] / a["camera"]["zoom"]) / (b["t"] - a["t"])
            if speed >= .035 and b["t"] - a["t"] <= .25:
                if start is None or a["t"] - end["t"] > .16:
                    start = a
                end = b
                change = direction * np.log(end["camera"]["zoom"] / start["camera"]["zoom"])
                if end["t"] - start["t"] >= .35:
                    segments.append((change, start, end, direction))
    if segments:
        change, start, end, direction = max(segments, key=lambda segment: segment[0])
        if change >= .075:
            name = "push-in" if direction > 0 else "pull-out"
            zoom, finish, basis = end["camera"]["zoom"], end["t"], "background"
            if change >= .24:
                for frame in frames:
                    if frame["t"] <= finish:
                        continue
                    ratio = frame["_subject_step"]
                    if ratio is None or direction * np.log(ratio) < .004:
                        break
                    zoom, finish, basis = zoom * ratio, frame["t"], "background then subject scale"
            cue = f"Camera {name}, zoom {start['camera']['zoom']:.2f} → {zoom:.2f} over {start['t']:.2f}–{finish:.2f}s"
            if basis != "background":
                cue += f" (background through {end['t']:.2f}s, then estimated from subject scale)"
            return cue + "."
    if len(measured) < .65 * len(frames):
        return None
    camera = [f["camera"] for f in measured]
    shake = [c["shake"] for c in camera if c["shake"] is not None]
    jitter = float(np.percentile(shake, 75)) if shake else 0
    if jitter >= 1.2:
        return f"Camera shake, about {jitter:.1f} px between frames."
    span = np.ptp([[c["pan_x"], c["pan_y"]] for c in camera], axis=0)
    if max(span) >= 8:
        return f"Camera drift spans {span[0]:.0f} px horizontally and {span[1]:.0f} px vertically."
    if max(span) <= 3 and np.ptp([c["zoom"] for c in camera]) < .025 and np.ptp([c["roll"] for c in camera]) < 1:
        return "Camera static."
    return None
