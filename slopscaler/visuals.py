"""Render the measurement overlay and a shared timeline plot."""
from math import ceil

import cv2
import numpy as np
from PIL import Image, ImageDraw


POSE_EDGES = (
    (11, 12), (11, 13), (13, 15), (12, 14), (14, 16),
    (15, 17), (15, 19), (15, 21), (16, 18), (16, 20), (16, 22),
    (11, 23), (12, 24), (23, 24), (23, 25), (25, 27), (24, 26), (26, 28),
    (27, 29), (29, 31), (28, 30), (30, 32),
)
COLORS = ((75, 224, 250), (255, 188, 85), (180, 156, 255), (118, 237, 157))


def color(person):
    return COLORS[(int(person[1:]) - 1) % len(COLORS)]


def draw_overlay(rgb, tracked, t, shot):
    rgb = rgb.copy()
    h, w = rgb.shape[:2]

    def pixel(point):
        return round(point[0] * w), round(point[1] * h)

    def label(text, point, ink):
        cv2.putText(rgb, text, point, cv2.FONT_HERSHEY_SIMPLEX, .43, (18, 18, 18), 3, cv2.LINE_AA)
        cv2.putText(rgb, text, point, cv2.FONT_HERSHEY_SIMPLEX, .43, ink, 1, cv2.LINE_AA)

    label(f"{t:.3f}s  |  shot {shot + 1}", (8, 17), (255, 255, 255))
    for person, detection in tracked.items():
        pose, face = detection["pose"], detection["face"]
        ink = color(person)
        left, top, right, bottom = detection["box"]
        if detection["box_source"] == "detector":
            cv2.rectangle(rgb, pixel((left, top)), pixel((right, bottom)), ink, 1, cv2.LINE_AA)
        if pose:
            pts = pose["joints"]
            for i, j in POSE_EDGES:
                if min(pts[i][2], pts[j][2]) >= .5:
                    cv2.line(rgb, pixel(pts[i]), pixel(pts[j]), ink, 2, cv2.LINE_AA)
            for x, y, visibility in pts:
                if visibility >= .5:
                    cv2.circle(rgb, pixel((x, y)), 2, ink, -1, cv2.LINE_AA)
        if face:
            data = face["data"]
            for point in face["points"]:
                cv2.circle(rgb, pixel(point), 1, ink, -1)
            x, y = pixel(face["points"][1])
            length = max(12, .35 * w * (data["box"][2] - data["box"][0]))
            for axis, axis_color in zip(face["axes"].T, ((255, 80, 80), (95, 255, 95), (90, 150, 255))):
                endpoint = round(x + length * axis[0]), round(y - length * axis[1])
                cv2.arrowedLine(rgb, (x, y), endpoint, axis_color, 2, cv2.LINE_AA, tipLength=.25)
            head = data["head"]
            text = f"{person}  Y {head['yaw']:+.0f}  P {head['pitch']:+.0f}  R {head['roll']:+.0f}"
            left, top = pixel(data["box"][:2])
            text_width = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, .43, 1)[0][0]
            label(text, (max(2, min(left, w - text_width - 3)), max(34, top - 5)), ink)
        else:
            x, y = pixel((left, top))
            label(f"{person}  {"face gap" if pose else "box only"}", (max(2, min(x, w - 90)), max(34, y - 5)), ink)
    return rgb


class Overlay:
    def __init__(self, out, width, height, fps):
        scale = min(1, 320 / max(width, height))
        self.preview_size = max(1, round(width * scale)), max(1, round(height * scale))
        self.size = (width + width % 2, height + height % 2)
        self.fps = min(60, max(1, ceil(fps)))
        self.video = cv2.VideoWriter(str(out / "overlay.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), self.fps, self.size)
        if not self.video.isOpened():
            raise ValueError("cannot open MP4 overlay writer")
        self.out = out
        self.count = 0
        self.previews = []
        self.preview_delays = []

    def add(self, rgb, start, end):
        height, width = rgb.shape[:2]
        if self.size != (width, height):
            rgb = cv2.copyMakeBorder(rgb, 0, self.size[1] - height, 0, self.size[0] - width, cv2.BORDER_REPLICATE)
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        while self.count / self.fps < end - 1e-8:
            self.video.write(bgr)
            self.count += 1
        if not self.previews or start >= self.preview_start + 1 / 12 - 1e-8:
            self.previews.append(Image.fromarray(cv2.resize(rgb[:height, :width], self.preview_size, interpolation=cv2.INTER_AREA)))
            self.preview_delays.append(0)
            self.preview_start = start
        self.preview_delays[-1] += round(end * 100) * 10 - round(start * 100) * 10

    def finish(self):
        self.video.release()
        self.previews[0].save(self.out / "overlay.gif", save_all=True, append_images=self.previews[1:],
                              duration=self.preview_delays, loop=0, disposal=2, optimize=True)


def plot(scene, path):
    width, left, right, row = 1120, 148, 24, 112
    specs = [
        ("Yaw (deg)", "head", "yaw", -90, 90), ("Pitch (deg)", "head", "pitch", -60, 60),
        ("Roll (deg)", "head", "roll", -60, 60), ("Lower-lid squint", "kit", "lowL", 0, 1),
        ("Smile", "kit", "smile", -1, 1), ("Mouth open", "kit", "open", 0, 1),
    ]
    image = Image.new("RGB", (width, 55 + row * len(specs)), "#101922")
    draw = ImageDraw.Draw(image)
    draw.text((16, 12), f"{scene['clip']['file']} / face curves", fill="white")
    duration = scene["clip"]["duration"]
    timeline_width = width - left - right
    for j, person in enumerate(scene["people"]):
        draw.text((left + j * 50, 30), person, fill=color(person))
    for i, (label, field, channel, minimum, maximum) in enumerate(specs):
        top = 50 + i * row
        bottom = top + row - 17
        draw.text((12, top + 36), label, fill="white")
        for value in (minimum, (minimum + maximum) / 2, maximum):
            y = bottom - (value - minimum) / (maximum - minimum) * (bottom - top)
            draw.line((left, y, width - right, y), fill="#344656")
            draw.text((115, y - 6), f"{value:g}", fill="#b0bfca")
        for shot in scene["shots"][1:]:
            x = left + shot["start"] / duration * timeline_width
            draw.line((x, top, x, bottom), fill="#ee8c80")
        for person in scene["people"]:
            previous = None
            for frame in scene["frames"]:
                sample = frame["people"].get(person)
                face = sample and sample["face"]
                if not face:
                    previous = None
                    continue
                ratio = np.clip((face[field][channel] - minimum) / (maximum - minimum), 0, 1)
                point = (left + frame["t"] / duration * timeline_width, bottom - ratio * (bottom - top))
                if previous and previous[0] == frame["shot"]:
                    draw.line((previous[1], point), fill=color(person), width=2)
                else:
                    draw.ellipse((point[0] - 2, point[1] - 2, point[0] + 2, point[1] + 2), fill=color(person))
                previous = frame["shot"], point
    for i in range(9):
        draw.text((left + i * timeline_width / 8 - 9, image.height - 12), f"{duration * i / 8:.2f}", fill="white")
    image.save(path)
