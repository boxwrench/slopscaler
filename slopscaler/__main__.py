"""Command-line entry point."""
import argparse
import json
import subprocess
from pathlib import Path
from time import perf_counter

import cv2
import mediapipe as mp

from .camera import (Camera, background, camera_summary, prominent_face, punch_in, subject_step,
                     weak_background_reframe)
from .depth import Depth, analyze, sample_indices, save_preview
from .measure import detect, inference_rgb
from .objects import summarize_objects
from .summary import make_summary
from .tracking import Tracker, confirmed_ids, fuse, object_boxes
from .video import difference, difference_cut, read_clip, signature
from .visuals import Overlay, draw_overlay, plot


def base(model):
    return mp.tasks.BaseOptions(model_asset_path=str(model), delegate=mp.tasks.BaseOptions.Delegate.CPU)


def measure_clip(clip, models):
    vision = mp.tasks.vision
    face_options = vision.FaceLandmarkerOptions(
        base_options=base(models / "face_landmarker.task"),
        num_faces=2, output_face_blendshapes=True, output_facial_transformation_matrixes=True,
    )
    pose_options = vision.PoseLandmarkerOptions(
        base_options=base(models / "pose_landmarker_full.task"), num_poses=2)
    object_options = vision.ObjectDetectorOptions(
        base_options=base(models / "efficientdet_lite0.tflite"), score_threshold=.34, max_results=15)
    frames, observed, cuts = [], [], [("start", 0, "start")]
    elapsed, previous, recent = 0., None, []
    prior_step = prior_face = None
    tracker, camera = Tracker(), Camera()
    with (vision.FaceLandmarker.create_from_options(face_options) as faces,
          vision.PoseLandmarker.create_from_options(pose_options) as poses,
          vision.ObjectDetector.create_from_options(object_options) as detector):
        for i, (rgb, delay) in enumerate(read_clip(clip)):
            t = round(elapsed, 6)
            end = round(elapsed + delay, 6)
            elapsed += delay
            thumb = signature(rgb)
            diff = difference(previous, thumb) if previous else (0, 1, 0, False)
            previous = thumb
            image = mp.Image(image_format=mp.ImageFormat.SRGB, data=inference_rgb(rgb))
            boxes = object_boxes(image, detector)
            detections = fuse(detect(rgb, faces, poses), [b for b in boxes if b["label"] == "person"])
            masked = background(rgb, detections)
            step = camera.step(masked, diff)
            transition, evidence = difference_cut(diff, recent), "frame difference"
            recent = [*recent[-7:], diff[0]] if i else []
            face = prominent_face(detections)
            if i and not diff[3] and punch_in(step):
                transition, evidence = "punch-in/out", "background zoom jump"
            elif not transition and weak_background_reframe(step, prior_step, diff, prior_face, face):
                transition, evidence = "punch-in/out", "subject reframe with weak background"
            if transition:
                cuts.append((transition, i, evidence))
            subject = None
            if i and not transition and (step is None or step[1] < 26) and (masked[1] > 0).mean() < .10:
                subject = subject_step(camera.previous, masked, prior_face, face)
            motion = camera.update(masked, step, bool(transition), t)
            observed.append(tracker.update(detections, rgb, t, bool(transition)))
            frames.append({"t": t, "dt": round(end - t, 6), "shot": len(cuts) - 1,
                           "camera": motion, "_subject_step": subject,
                           "objects": [b for b in boxes if b["label"] != "person"]})
            prior_face, prior_step = face, step
    if not frames:
        raise ValueError("clip has no frames")
    duration = round(elapsed, 6)
    height, width = rgb.shape[:2]
    return frames, observed, cuts, duration, width, height


def finish_shots(frames, cuts, duration):
    shots = []
    for shot, ((kind, start, evidence), (_, end, _)) in enumerate(zip(cuts, [*cuts[1:], ("", len(frames), "")])):
        shots.append({"id": shot, "start_frame": start, "end_frame": end, "start": frames[start]["t"],
                      "end": frames[end]["t"] if end < len(frames) else duration, "transition": kind,
                      "camera_summary": camera_summary(frames[start:end]), "cut_evidence": evidence,
                      "objects": summarize_objects(frames, start, end), "depth_samples": [], "depth_preview": None})
    return shots


def render_clip(clip, out, frames, observed, shots, names, dimensions, fps, models):
    depth = Depth(models / "depth_anything_v2_small.onnx")
    overlay = Overlay(out, *dimensions, fps)
    samples, previews = set(), set()
    known = {name: {} for name in names.values()}
    for shot in shots:
        indices = sample_indices(frames, shot)
        samples.update(indices)
        middle = indices[len(indices) // 2]
        with_subject = [i for i in indices if any(person in names for person in observed[i])]
        previews.add(min(with_subject, key=lambda i: abs(i - middle)) if with_subject else middle)
    try:
        for i, (rgb, _) in enumerate(read_clip(clip)):
            frame = frames[i]
            t, shot_id = frame["t"], frame["shot"]
            tracked = {names[person]: data for person, data in observed[i].items() if person in names}
            people = dict.fromkeys(known)
            for person, detection in tracked.items():
                known[person].setdefault("first_frame", i)
                known[person]["last_frame"] = i
                face = detection["face"]
                people[person] = {"pose": detection["pose"], "face": face["data"] if face else None,
                                  "box": detection["box"], "box_source": detection["box_source"],
                                  "score": detection["score"]}
            frame["people"] = people
            overlay.add(draw_overlay(rgb, tracked, t, shot_id), t, t + frame["dt"])
            if i in samples:
                shot = shots[shot_id]
                inverse = depth.predict(rgb)
                _, mask, _ = background(rgb, observed[i].values())
                shot["depth_samples"].append(analyze(inverse, tracked, mask, i, t))
                if i in previews:
                    preview = f"depth-shot-{shot_id + 1:02d}.png"
                    save_preview(rgb, inverse, t, out / preview)
                    shot["depth_preview"] = preview
    finally:
        overlay.video.release()
    overlay.finish()
    return known


def analysis(clip, out, models):
    start = perf_counter()
    frames, observed, cuts, duration, width, height = measure_clip(clip, models)
    fps = len(frames) / duration
    names = confirmed_ids(observed, [frame["t"] for frame in frames], duration)
    shots = finish_shots(frames, cuts, duration)
    for frame in frames:
        del frame["_subject_step"]
    out.mkdir(parents=True, exist_ok=True)
    known = render_clip(clip, out, frames, observed, shots, names, (width, height), fps, models)
    scene = {
        "version": 2,
        "clip": {"file": clip.name, "width": width, "height": height, "fps": round(fps, 6),
                 "frame_count": len(frames), "duration": duration},
        "shots": shots, "people": known, "frames": frames,
    }
    with (out / "scene.json").open("w") as file:
        json.dump(scene, file, separators=(",", ":"), allow_nan=False)
        file.write("\n")
    for preview in out.glob("depth-shot-*.png"):
        if preview.name not in {shot["depth_preview"] for shot in shots}:
            preview.unlink()
    plot(scene, out / "curves.png")
    (out / "summary.md").write_text(make_summary(scene), encoding="utf-8")
    print(f"{clip.name}: {width}x{height}, {len(frames)} frames, {duration:.3f}s, "
          f"{len(shots)} shots, {len(known)} IDs, {perf_counter() - start:.2f}s CPU pipeline", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clip", type=Path)
    parser.add_argument("-o", "--out", required=True, type=Path)
    parser.add_argument("--models", type=Path, default=Path(__file__).resolve().parents[1] / "models")
    args = parser.parse_args()
    cv2.setNumThreads(1)
    try:
        analysis(args.clip, args.out, args.models)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"slopscaler: {error}\n")


if __name__ == "__main__":
    main()
