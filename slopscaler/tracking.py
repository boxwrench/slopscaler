"""Fuse person measurements and link visible observations across brief gaps."""
from math import exp, hypot, log

import cv2
import numpy as np

from .measure import matches, soften


def geometry(box):
    left, top, right, bottom = box
    return np.array([(left + right) / 2, (top + bottom) / 2]), max(.015, right - left), max(.015, bottom - top)


def overlap(a, b):
    x, y = max(a[0], b[0]), max(a[1], b[1])
    w, h = max(0, min(a[2], b[2]) - x), max(0, min(a[3], b[3]) - y)
    intersection = w * h
    return intersection / max(1e-8, (a[2] - a[0]) * (a[3] - a[1])
                              + (b[2] - b[0]) * (b[3] - b[1]) - intersection)


def object_boxes(image, task):
    h, w = image.numpy_view().shape[:2]
    boxes = []
    for detection in task.detect(image).detections:
        category = detection.categories[0]
        b = detection.bounding_box
        coords = [b.origin_x / w, b.origin_y / h, (b.origin_x + b.width) / w, (b.origin_y + b.height) / h]
        bounds = np.clip(coords, 0, 1).tolist()
        if bounds[2] > bounds[0] and bounds[3] > bounds[1]:
            boxes.append({"label": category.category_name, "score": round(category.score, 4), "box": bounds})
    return boxes


def head(observation):
    if observation["face"]:
        p, w, h = geometry(observation["face"]["data"]["box"])
        return p, w, h
    if observation["pose"]:
        x, y, visibility = observation["pose"]["joints"][0]
        if visibility >= .55:
            return np.array([x, y]), None, None
    return None


def bounds_for(observation):
    if observation["pose"]:
        return observation["pose"]["box"], "pose"
    return observation["face"]["data"]["box"], "face"


def association_cost(observation, candidate):
    bounds, source = bounds_for(observation)
    center, width, height = geometry(candidate["box"])
    point = head(observation)
    left, top, right, bottom = candidate["box"]
    if point is not None:
        x, y = point[0]
        if x < left - .07 * width or x > right + .07 * width or y < top - .15 * height or y > bottom:
            return 2
        vertical = (y - top) / height
        close_up = point[2] is not None and point[2] >= .35 * height
        max_head_y = .72 if close_up else .53
        if vertical > max_head_y and top > .02:
            return 2
        return abs(x - center[0]) / width + .45 * max(0, vertical - .35) + .25 * (1 - overlap(bounds, candidate["box"]))
    if source == "pose":
        return 1 - overlap(bounds, candidate["box"])
    return 2


def fuse(landmarks, boxes):
    # The pose/face pass has at most two observations, so exhaustive pairing
    # is small even in the presence of many detector boxes.
    pairs = dict(matches(landmarks, boxes, association_cost, .71))
    result = []
    for i, observation in enumerate(landmarks):
        if i in pairs:
            candidate = boxes[pairs[i]]
            result.append(dict(observation, box=candidate["box"], box_source="detector", score=candidate["score"]))
        else:
            bounds, source = bounds_for(observation)
            result.append(dict(observation, box=bounds, box_source=source, score=None))
    for j, candidate in enumerate(boxes):
        if j not in pairs.values() and all(overlap(candidate["box"], item["box"]) < .58 for item in result):
            result.append(dict(face=None, pose=None, box=candidate["box"], box_source="detector", score=candidate["score"]))
    return result


def torso(observation):
    left, top, right, bottom = observation["box"]
    if observation["box_source"] != "face":
        w, h = right - left, bottom - top
        return left + .23 * w, top + .27 * h, right - .23 * w, top + .55 * h
    return None


def appearance(hsv, observation):
    bounds = torso(observation)
    if bounds is None:
        return None
    h, w = hsv.shape[:2]
    x1, y1, x2, y2 = [round(d * n) for d, n in zip(bounds, (w, h, w, h))]
    region = hsv[y1:y2, x1:x2]
    if region.size < 75 or np.percentile(region[:, :, 2], 75) < 40:
        return None
    # Chroma is misleading under strong single-channel illumination.
    chroma = cv2.inRange(region, (0, 40, 45), (179, 255, 255))
    chroma_fraction = np.mean(chroma > 0)
    if chroma_fraction < .13 or chroma_fraction > .92 and np.std(region[:, :, 0]) < 5:
        return None
    hist = cv2.calcHist([region], [0, 1], chroma, [12, 4], [0, 180, 0, 256])
    return hist / hist.sum()


def track_assignment(costs, limit):
    """Minimum-cost gated assignment with a dummy option for each observation."""
    rows, columns = len(costs), len(costs[0]) if costs else 0
    # Hungarian shortest augmenting paths. Dummy columns represent new tracks.
    prices = [0.] * (columns + rows + 1)
    potentials = [0.] * (rows + 1)
    owners = [0] * len(prices)
    links = [0] * len(prices)
    for row in range(1, rows + 1):
        owners[0] = row
        column = 0
        slack = [float("inf")] * len(prices)
        used = [False] * len(prices)
        while True:
            used[column] = True
            owner = owners[column]
            delta, target = float("inf"), 0
            for j in range(1, len(prices)):
                if used[j]:
                    continue
                cost = costs[owner - 1][j - 1] if j <= columns else limit
                reduced = cost - prices[j] - potentials[owner]
                if reduced < slack[j]:
                    slack[j], links[j] = reduced, column
                if slack[j] < delta:
                    delta, target = slack[j], j
            for j in range(len(prices)):
                if used[j]:
                    potentials[owners[j]] += delta
                    prices[j] -= delta
                else:
                    slack[j] -= delta
            column = target
            if owners[column] == 0:
                break
        while column:
            previous = links[column]
            owners[column] = owners[previous]
            column = previous
    return {owners[j] - 1: j - 1 for j in range(1, columns + 1) if owners[j]}


def tracking_point(observation):
    point, width, height = geometry(observation["box"])
    detected_head = head(observation)
    if observation["box_source"] == "face":
        return detected_head
    if detected_head is not None and detected_head[1] is not None:
        return detected_head
    # Approximate head position and size from the visible person extent.
    y = point[1] - .30 * height
    return (np.array([point[0], y]) if detected_head is None else detected_head[0],
            min(width, height * .47), height * .43)


def tracking_cost(state, observation, point, hist, t, cut):
    old = state["last"]
    old_point, old_w, old_h = state["point"]
    center, w, h = point
    dt = t - state["time"]
    shared_box = old["box_source"] == observation["box_source"] == "detector"
    shared_head = old["face"] is not None and observation["face"] is not None
    weak_light = observation["weak_light"] or state["last"]["weak_light"]
    if weak_light and not (observation["face"] or observation["pose"]):
        if t - state["last_landmark"] > .65:
            return 4
        previous_head = state["head"]
        if previous_head is not None:
            box_center, box_width, box_height = geometry(observation["box"])
            predicted_head = previous_head + state["velocity"] * min(.12, t - state["last_landmark"])
            if (abs(predicted_head[0] - box_center[0]) > .28 * box_width + .015
                    or not box_center[1] - .66 * box_height <= predicted_head[1] <= box_center[1] + .04 * box_height):
                return 4
    if shared_box and not shared_head:
        old_point, old_w, old_h = geometry(old["box"])
        center, w, h = geometry(observation["box"])
        velocity = state["box_velocity"]
    else:
        velocity = state["velocity"]
    predicted = old_point if cut else old_point + velocity * min(dt, .20)
    distance = hypot(*(predicted - center)) / max(.055, .55 * max(w, old_w) + .35 * max(h, old_h))
    size = abs(log(w / old_w)) + abs(log(h / old_h))
    color = cv2.compareHist(state["hist"], hist, cv2.HISTCMP_BHATTACHARYYA) if hist is not None and state["hist"] is not None else 0
    if cut:
        if not shared_head or distance > 1.8 or size > 1.45 or color > .78:
            return 4
        return .27 * distance + .21 * size + .35 * color
    gate = 1.65 if dt < .14 else 1.28
    if weak_light and not shared_head:
        gate = .95 if dt < .14 else .72
    if distance > gate or (dt > .20 and color > .79):
        return 4
    return (.43 * distance + (.19 if shared_box or shared_head else .08) * size
            + .42 * color + .23 * dt)


class Tracker:
    def __init__(self):
        self.active = {}
        self.next_id = 1

    def update(self, detections, rgb, t, cut):
        self.active = {i: s for i, s in self.active.items() if t - s["time"] <= .85}
        brightness = np.mean(rgb[::12, ::12], axis=(0, 1))
        weak_light = brightness.max() < 26 or brightness.max() > .84 * brightness.sum()
        if weak_light:
            # Very broad boxes under monochromatic strobes often enclose a
            # group. A landmark can still supply a narrower observation.
            narrow = []
            for detection in detections:
                left, _, right, _ = detection["box"]
                if right - left > .63:
                    if detection["pose"] or detection["face"]:
                        box, source = bounds_for(detection)
                        narrow.append(dict(detection, box=box, box_source=source, score=None))
                else:
                    narrow.append(detection)
            detections = narrow
        detections = [dict(detection, weak_light=weak_light) for detection in detections]
        available = list(self.active)
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        points = [tracking_point(detection) for detection in detections]
        histograms = [None if weak_light else appearance(hsv, detection) for detection in detections]
        costs = [[tracking_cost(self.active[person], detection, point, hist, t, cut)
                  for person in available] for detection, point, hist in zip(detections, points, histograms)]
        assignments = track_assignment(costs, .84)
        if cut:
            self.active = {available[j]: self.active[available[j]] for j in assignments.values()}
        people = {}
        for j, (detection, point, hist) in enumerate(zip(detections, points, histograms)):
            person = available[assignments[j]] if j in assignments else self.next_id
            if person == self.next_id:
                self.next_id += 1
            old = self.active.get(person)
            face = detection["face"]
            observed_head = head(detection)
            last_head = observed_head[0] if observed_head is not None else old["head"] if old and not cut else None
            last_landmark = (t if face or detection["pose"]
                             else old["last_landmark"] if old else float("inf"))
            velocity = box_velocity = np.zeros(2)
            if old and not cut:
                dt = t - old["time"]
                before = old["last"]
                same_head = bool(face) == bool(before["face"])
                if same_head and dt <= .20:
                    velocity = .5 * old["velocity"] + .5 * np.clip((point[0] - old["point"][0]) / dt, -2, 2)
                if before["box_source"] == detection["box_source"] == "detector" and dt <= .20:
                    shift = geometry(detection["box"])[0] - geometry(before["box"])[0]
                    box_velocity = .5 * old["box_velocity"] + .5 * np.clip(shift / dt, -2, 2)
                if face and before["face"] and old["adjacent"]:
                    for field, threshold in (("kit", .34), ("head", 14)):
                        current = face["data"][field]
                        prior = before["face"]["data"][field]
                        face["data"][field] = {k: soften(prior[k], v, dt, threshold) for k, v in current.items()}
                if old["hist"] is not None:
                    hist = old["hist"] if hist is None else .85 * old["hist"] + .15 * hist
            self.active[person] = dict(point=point, time=t, velocity=velocity, box_velocity=box_velocity,
                                       last=detection, hist=hist, adjacent=True, head=last_head,
                                       last_landmark=last_landmark)
            people[person] = detection
        for person in self.active.keys() - people.keys():
            self.active[person]["adjacent"] = False
        return people


def confirmed_ids(observations, times, duration):
    evidence = {}
    for i, tracked in enumerate(observations):
        seconds = (times[i + 1] if i + 1 < len(times) else duration) - times[i]
        for person, detection in tracked.items():
            record = evidence.setdefault(person, dict(count=0, seconds=0., clear=0., anchors=0, first=i,
                                                       last=i - 1, run=0., longest=0.))
            record["count"] += 1
            record["seconds"] += seconds
            if not detection["weak_light"]:
                record["clear"] += seconds
            record["anchors"] += bool(detection["face"] or detection["pose"])
            record["run"] = seconds + (record["run"] if i == record["last"] + 1 else 0.)
            record["longest"] = max(record["longest"], record["run"])
            record["last"] = i
    keep = []
    for person, record in evidence.items():
        if record["count"] == len(times):
            keep.append(person)
        elif record["seconds"] >= min(.18, duration * .5):
            anchor_minimum = 4 if record["clear"] < .5 * record["seconds"] else 2
            box_minimum = min(.65, duration * .7)
            box_support = max(record["clear"], record["longest"])
            if record["anchors"] >= anchor_minimum or box_support >= box_minimum:
                keep.append(person)
    if not keep and evidence:
        keep = [max(evidence, key=lambda person: (evidence[person]["anchors"], evidence[person]["longest"]))]
    keep.sort(key=lambda person: (evidence[person]["first"], -evidence[person]["anchors"]))
    return {person: f"p{i}" for i, person in enumerate(keep, 1)}
