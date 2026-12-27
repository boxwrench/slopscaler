"""Decode display frames and detect shot boundaries."""
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageSequence


def read_clip(path: Path):
    suffix = path.suffix.lower()
    if suffix == ".gif":
        with Image.open(path) as source:
            for frame in ImageSequence.Iterator(source):
                # A missing or zero GIF delay needs a display policy.
                yield np.array(frame.convert("RGB")), (frame.info.get("duration") or 100) / 1000
        return
    if suffix not in {".mp4", ".webm"}:
        raise ValueError("expected a GIF, MP4 or WebM clip")
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_frames",
         "-show_streams", "-show_entries",
         "stream=avg_frame_rate,duration,start_time:frame=best_effort_timestamp_time,duration_time,pkt_duration_time",
         "-of", "json", str(path)],
        check=True, capture_output=True, text=True, timeout=60,
    )
    metadata = json.loads(probe.stdout)
    stamps = metadata.get("frames", [])
    if not stamps:
        raise ValueError("video has no timestamped frames")
    times = [float(frame["best_effort_timestamp_time"]) for frame in stamps]
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("video frame timestamps must strictly increase")
    tail = stamps[-1]
    last = float(tail.get("duration_time", tail.get("pkt_duration_time", 0)))
    if last <= 0 and "duration" in metadata["streams"][0]:
        stream = metadata["streams"][0]
        last = float(stream["duration"]) + float(stream.get("start_time", times[0])) - times[-1]
    if last <= 0:
        rate = metadata["streams"][0]["avg_frame_rate"].split("/")
        last = (times[-1] - times[-2]) if len(times) > 1 else int(rate[1]) / max(1, int(rate[0]))
    capture = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [
        cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_NONE, cv2.CAP_PROP_N_THREADS, 1,
    ])
    try:
        for delay in [*(b - a for a, b in zip(times, times[1:])), last]:
            ok, bgr = capture.read()
            if not ok:
                raise ValueError("video decoder ended before the probed frame count")
            yield cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), delay
        if capture.read()[0]:
            raise ValueError("video decoder returned more frames than the timestamp probe")
    finally:
        capture.release()


def signature(rgb):
    small = cv2.resize(rgb, (96, 64), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY).astype(np.float32)
    structural = cv2.GaussianBlur(gray, (5, 5), 0)
    return small, structural


def correlation(a, b):
    return float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0])


def difference(previous, current):
    rgb_a, gray_a = previous
    rgb_b, gray_b = current
    delta = float(np.mean(cv2.absdiff(rgb_a, rgb_b))) / 255
    similarity = correlation(gray_a, gray_b)
    zoom = 0.0
    if delta >= .075 and similarity < .94:
        for wide, tight in ((gray_a, gray_b), (gray_b, gray_a)):
            for scale in (.87, .76, .65):
                shape = (round(96 * scale), round(64 * scale))
                scaled = cv2.resize(tight, shape, interpolation=cv2.INTER_AREA)
                zoom = max(zoom, float(cv2.matchTemplate(wide, scaled, cv2.TM_CCOEFF_NORMED).max()))
    brightness_change = rgb_b.max(axis=2).astype(np.int16) - rgb_a.max(axis=2)
    flash = max(np.mean(brightness_change > 6), np.mean(brightness_change < -6)) >= .84
    return delta, similarity, zoom, flash


def shots_for(diffs, times, duration):
    cuts = []
    for i, (delta, similarity, zoom, flash) in enumerate(diffs[1:], 1):
        kind = difference_cut((delta, similarity, zoom, flash), [d[0] for d in diffs[max(1, i - 8):i]])
        if not kind:
            continue
        # A sustained transition can produce several nearly adjacent peaks.
        score = delta * (1 - similarity)
        if cuts and times[i] - times[cuts[-1][0]] < .085:
            if score > cuts[-1][2]:
                cuts.pop()
            else:
                continue
        cuts.append((i, kind, score))
    starts = [(0, "start", 0), *cuts]
    return [
        {"id": j, "start_frame": i, "end_frame": end, "start": times[i],
         "end": times[end] if end < len(times) else duration, "transition": kind}
        for j, ((i, kind, _), (end, _, _)) in enumerate(zip(starts, [*starts[1:], (len(times), "", 0)]))
    ]


def difference_cut(diff, before=()):
    """before: how much each of the last few frames changed. In a dark scene even a cut changes little, but it is still a
    sudden jump: on eight clips real cuts were over 5 times the usual change, and movement under 4."""
    delta, similarity, zoom, flash = diff
    if flash:
        return None
    if delta >= .095 and zoom >= .84 and zoom - similarity >= .18:
        return "punch-in/out"
    if delta >= .12 and similarity < .64:
        return "hard cut"
    if len(before) >= 3 and delta >= .05 and similarity < .64 and delta >= 5 * max(.01, float(np.median(before))):
        return "hard cut"
    return None
