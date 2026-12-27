"""Four pictures in one: the clip, the remake, the traced faces and bodies, and the depth map."""
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np

from .visuals import COLORS, POSE_EDGES

INK = (255, 255, 255)


def bodies_at(shots, t):
    """[(box, joints or None, back or None)] for the people the remake plays at time t."""
    shot = next((s for s in reversed(shots) if t >= s["start"] - 1e-6), None)
    out = []
    for person in shot["people"] if shot else []:
        key = min(person["keys"], key=lambda k: abs(k["t"] - t))
        if abs(key["t"] - t) < .25:
            out.append((key["box"], key.get("joints"), key.get("back")))
    return out


def trace(rgb, people, faces):
    """Draw body skeletons and full face meshes on a dimmed copy of the frame."""
    from mediapipe.tasks.python.vision import FaceLandmarksConnections as F
    out = (rgb * .55).astype(np.uint8)
    h, w = out.shape[:2]
    def at(p):
        return int(round(p[0] * w)), int(round(p[1] * h))
    for n, (box, joints, back) in enumerate(people):
        ink = COLORS[n % len(COLORS)]
        cv2.rectangle(out, at(box[:2]), at(box[2:]), ink, 1, cv2.LINE_AA)
        for i, j in POSE_EDGES if joints else []:
            if min(joints[i][2], joints[j][2]) >= .3:
                cv2.line(out, at(joints[i]), at(joints[j]), ink, 3, cv2.LINE_AA)
        if back:   # the line of the back, read off the depth map
            hx, hy, nx, ny, lean = back
            low = min(box[3], .97)
            cv2.polylines(out, [np.array([at((hx, hy)), at((nx, ny)), at((nx + lean * (low - ny), low))])], False, ink, 3, cv2.LINE_AA)
            cv2.circle(out, at((hx, hy)), 6, ink, -1, cv2.LINE_AA)
    for points in faces:
        for edges, ink in ((F.FACE_LANDMARKS_TESSELATION, (75, 224, 250)), (F.FACE_LANDMARKS_CONTOURS, INK)):
            for edge in edges:
                cv2.line(out, at(points[edge.start]), at(points[edge.end]), ink, 1, cv2.LINE_AA)
    return out


def four_panes(clip, start, video, shots, models, fps=24, height=540):
    """Write four-panes.mp4 beside the remake. shots: the shots of the remake with their people (may be empty)."""
    import mediapipe as mp
    from .depth import Depth
    from .measure import inference_rgb
    from .video import read_clip
    vision, target = mp.tasks.vision, video.with_name("four-panes.mp4")
    remake = cv2.VideoCapture(str(video), cv2.CAP_FFMPEG, [cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_NONE])
    count, rate = int(remake.get(cv2.CAP_PROP_FRAME_COUNT)), remake.get(cv2.CAP_PROP_FPS)
    width = round(height * remake.get(cv2.CAP_PROP_FRAME_WIDTH) / remake.get(cv2.CAP_PROP_FRAME_HEIGHT) / 2) * 2
    writer = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{2 * width}x{2 * height}", "-r", str(fps), "-i", "-",
         "-i", str(video), "-map", "0:v", "-map", "1:a?", "-c:v", "libx264", "-threads", "4", "-preset", "veryfast", "-crf", "19",
         "-pix_fmt", "yuv420p", "-c:a", "copy", "-shortest", "-movflags", "+faststart", str(target)], stdin=subprocess.PIPE)
    depth = Depth(Path(models) / "depth_anything_v2_small.onnx")
    options = vision.FaceLandmarkerOptions(base_options=mp.tasks.BaseOptions(
        model_asset_path=str(Path(models) / "face_landmarker.task"), delegate=mp.tasks.BaseOptions.Delegate.CPU), num_faces=2)

    def pane(image, label):
        image = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
        cv2.rectangle(image, (0, height - 34), (18 + 12 * len(label), height), (0, 0, 0), -1)
        cv2.putText(image, label, (9, height - 11), cv2.FONT_HERSHEY_SIMPLEX, .62, INK, 1, cv2.LINE_AA)
        return image

    def frames():   # the clip's frames with their start and end, counted from the start of the remake
        t = 0.0
        for rgb, delay in read_clip(Path(clip)):
            if t + delay > start + 1e-6:
                yield rgb, t - start, t + delay - start
            t += delay

    n, near, last_shot, ours, read, looked = 0, None, None, None, -1, 0
    with vision.FaceLandmarker.create_from_options(options) as task:
        for rgb, begin, end in frames():
            if n >= count * fps / rate:
                break
            if n / fps >= end:
                continue
            found = task.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=inference_rgb(rgb))).face_landmarks
            traced = trace(rgb, bodies_at(shots, max(0, begin)), [[(p.x, p.y) for p in face] for face in found])
            shot = sum(s["start"] <= begin + 1e-6 for s in shots)
            cut, looked = near is None or shot != last_shot, looked + 1
            if cut or looked % 2 == 0:   # every other frame saves half the time; blending keeps it steady, but never across a cut
                fresh = depth.predict(rgb, 560, (1, 99.5))
                near = fresh if cut else .4 * near + .6 * fresh
            last_shot = shot
            heat = cv2.applyColorMap(np.uint8(np.clip(near, 0, 1) * 255), cv2.COLORMAP_MAGMA)[:, :, ::-1].copy()
            film, traced, heat = pane(rgb, "original"), pane(traced, "face and body tracking"), pane(heat, "depth map: brighter is nearer")
            while n / fps < end and n < count * fps / rate:
                while read < int(n / fps * rate + 1e-6):
                    ok, image = remake.read()
                    read += 1
                    if ok:
                        ours = pane(cv2.cvtColor(image, cv2.COLOR_BGR2RGB), "slopscaled")
                writer.stdin.write(np.vstack([np.hstack([film, ours]), np.hstack([traced, heat])]).tobytes())
                n += 1
    writer.stdin.close()
    remake.release()
    if writer.wait():
        raise RuntimeError("could not write the four-pane video")
    return target


def played(page):
    """The shots of a finished remake, from its movie.js."""
    text = (Path(page) / "movie.js").read_text()
    return json.loads(text[text.index("{"):text.rindex(";")])["shots"]
