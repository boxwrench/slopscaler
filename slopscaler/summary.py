"""Extract compact movement cues from continuous measurements within a shot."""
from math import atan2, degrees
from statistics import median


def runs(samples):
    run = []
    for t, value in samples:
        if value is None:
            if run:
                yield run
                run = []
        else:
            run.append((t, value))
    if run:
        yield run


def cycles(samples, threshold):
    """Peak-to-trough swings from a hysteresis detector, in degrees."""
    swings = []
    crest_times = []
    for run in runs(samples):
        if len(run) < 4:
            continue
        direction = 0
        extreme = run[0]
        peaks = [extreme]
        for point in run[1:]:
            change = point[1] - extreme[1]
            if direction == 0 and abs(change) >= threshold:
                direction = 1 if change > 0 else -1
                extreme = point
            elif direction and direction * change >= 0:
                extreme = point
            elif direction and direction * change <= -threshold:
                peaks.append(extreme)
                extreme = point
                direction = -direction
        if extreme != peaks[-1]:
            peaks.append(extreme)
        for a, b, c in zip(peaks, peaks[1:], peaks[2:]):
            if b[1] - a[1] >= threshold and b[1] - c[1] >= threshold:
                crest_times.append(b[0])
        for a, b, c in zip(peaks[1:], peaks[2:], peaks[3:]):
            if a[1] < b[1] or c[1] < b[1]:
                continue
            period = c[0] - a[0]
            if .18 <= period <= 2.5:
                swings.append((a[0], c[0], period, (abs(a[1] - b[1]) + abs(c[1] - b[1])) / 2))
    return swings, crest_times


def body_channels(frame, person, aspect):
    sample = frame["people"][person]
    pose = sample and sample["pose"]
    if pose is None:
        return {}
    joints = pose["joints"]

    def visible(*indices):
        return all(joints[i][2] >= .55 for i in indices)

    if not visible(11, 12):
        return {}
    left, right = joints[11], joints[12]
    x, y = (left[0] + right[0]) / 2, (left[1] + right[1]) / 2
    channels = {"shoulder travel (image width)": x}
    if visible(0):
        channels["shoulder-to-nose lift (image height)"] = joints[0][1] - y
    if visible(23, 24):
        hip_x = (joints[23][0] + joints[24][0]) / 2
        hip_y = (joints[23][1] + joints[24][1]) / 2
        if hip_y > y:
            channels["torso lean (image-plane degrees)"] = degrees(atan2((x - hip_x) * aspect, hip_y - y))
    for side, shoulder, wrist in (("left", 11, 15), ("right", 12, 16)):
        if visible(wrist):
            channels[f"{side} hand lift (image height)"] = joints[shoulder][1] - joints[wrist][1]
    if visible(15, 16):
        channels["hands-apart span (image width)"] = abs(joints[15][0] - joints[16][0])
        channels["both hands lift (image height)"] = (
            channels["left hand lift (image height)"] + channels["right hand lift (image height)"]
        ) / 2
    return channels


def strongest_change(samples, max_window=1.35, rising=False):
    best = (0, 0, 0, 0, 0)
    for run in runs(samples):
        for i, (t, value) in enumerate(run):
            for end, target in run[i + 1:]:
                if end - t > max_window:
                    break
                change = target - value if rising else abs(target - value)
                if end - t >= .08 and change > best[0]:
                    best = change, t, end, value, target
    return best


def angle(value, positive, negative):
    return f"{abs(value):.0f}° {positive if value >= 0 else negative}"


def depth_cue(shot):
    samples = shot["depth_samples"]
    hands = []
    for sample in samples:
        for person, depth in sample["people"].items():
            if len(depth["hands"]) == 2 and all(hand["relation"] == "in_front" for hand in depth["hands"].values()):
                hands.append((sample["t"], person))
    for person in dict.fromkeys(person for _, person in hands):
        times = [t for t, p in hands if p == person]
        if len(times) >= 2:
            span = f"{times[0]:.2f}–{times[-1]:.2f}s"
            return f"Depth places both hands of {person} in front of the torso in {len(times)} samples over {span}."
    ordered = []
    for sample in samples:
        people = sample["people"]
        order = sample["near_to_far"]
        if len(order) >= 2 and people[order[0]]["near"] - people[order[1]]["near"] >= .12:
            ordered.append(order[0])
    if len(ordered) >= 2 and len(set(ordered)) == 1:
        return f"Depth puts {ordered[0]} nearest in {len(ordered)} samples with a clear subject separation."
    floor = [sample["ground_candidate"]["down_image"] for sample in samples if sample["ground_candidate"]]
    if len(floor) >= 2:
        return f"Possible floor plane, nearer toward the bottom (relative depth gradient {median(floor):.2f} per image height)."
    for person in dict.fromkeys(person for sample in samples for person in sample["people"]):
        gaps = [sample["people"][person]["background_delta"] for sample in samples if person in sample["people"]]
        gaps = [gap for gap in gaps if gap is not None]
        if len(gaps) >= max(2, .5 * len(samples)) and median(gaps) >= .35:
            return f"Background sits behind {person} by about {median(gaps):.2f} of the sampled inverse-depth range."
    return None


def side_differences(frames, faces, measured, threshold=.12):
    """Per-shot left/right differences in kit sides (L = local -X, screen-left when front-facing).
    Squint, lids and brows come from the kit channels; upper-lip lift, which the kit has no channel for, from the
    anatomical blendshapes (anatomical Right maps to kit L, as in measure.kit_controls)."""
    if len(measured) < 3:
        return []
    out = []
    channels = (
        ("squint", lambda f: f["kit"]["lowL"], lambda f: f["kit"]["lowR"]),
        ("lid closure", lambda f: 1 - f["kit"]["lidL"], lambda f: 1 - f["kit"]["lidR"]),
        ("brow lowered", lambda f: -f["kit"]["browL"], lambda f: -f["kit"]["browR"]),
        ("upper-lip lift", lambda f: f["blendshapes"]["mouthUpperUpRight"] + .5 * f["blendshapes"]["noseSneerRight"],
                           lambda f: f["blendshapes"]["mouthUpperUpLeft"] + .5 * f["blendshapes"]["noseSneerLeft"]),
    )
    for name, left, right in channels:
        try:
            pairs = [(frame["t"], left(face), right(face)) for frame, face in zip(frames, faces) if face]
        except KeyError:
            continue
        diffs = [a - b for _, a, b in pairs]
        typical = median(diffs)
        t, a, b = max(pairs, key=lambda x: abs(x[1] - x[2]))
        if abs(typical) >= threshold or abs(a - b) >= 2 * threshold:
            side = "L" if (typical if abs(typical) >= threshold else a - b) > 0 else "R"
            out.append(f"{name} stronger on {side}: typical L {median(x[1] for x in pairs):.2f} vs R "
                       f"{median(x[2] for x in pairs):.2f}, biggest gap L {a:.2f} vs R {b:.2f} at {t:.2f}s")
    return out


def make_summary(scene):
    clip = scene["clip"]
    aspect = clip["width"] / clip["height"]
    lines = [f"# {clip['file']}", "", f"Loop **{clip['duration']:.3f}s**, {clip['frame_count']} source frames.",
             "Times are seconds from clip start. Head values are degrees. Use the helper for per-frame playback.",
             "Face values are measured on a real face. A cartoon kit face needs them pushed further to read: exaggerate "
             "squints, lid and brow differences and one-sided lip lifts about 1.5-2x, and check them in a close-up render."]
    for shot in scene["shots"]:
        frames = scene["frames"][shot["start_frame"]:shot["end_frame"]]
        transition = shot["transition"]
        if shot["cut_evidence"] == "subject reframe with weak background":
            transition = "possible reframe"
        lines.extend(["", f"## Shot {shot['id'] + 1} · {shot['start']:.3f}–{shot['end']:.3f}s · {transition}", ""])
        if shot["camera_summary"]:
            lines.append(shot["camera_summary"])
        if depth := depth_cue(shot):
            lines.append(f"{depth} [Depth preview]({shot['depth_preview']})")
        if shot["objects"]:
            labels = dict.fromkeys(obj["label"] for obj in shot["objects"])
            lines.append("Persistent objects · " + ", ".join(labels) + ".")
        found = False
        sparse = []
        for person in scene["people"]:
            samples = [frame["people"][person] for frame in frames]
            if not any(samples):
                continue
            found = True
            faces = [sample and sample["face"] for sample in samples]
            measured = [face for face in faces if face is not None]
            count_pose = sum(bool(sample and sample["pose"]) for sample in samples)
            if not measured and not count_pose:
                sparse.append(f"{person} ({sum(bool(s) for s in samples)} box-only)")
                continue
            if len(frames) >= 30 and max(len(measured), count_pose) <= 3:
                counts = f"{person} ({sum(bool(s) for s in samples)} visible, {len(measured)} face, {count_pose} pose"
                if measured:
                    angles = tuple(median(face["head"][axis] for face in measured) for axis in ("yaw", "pitch", "roll"))
                    counts += ", yaw/pitch/roll " + "/".join(f"{value:+.0f}°" for value in angles)
                sparse.append(counts + ")")
                continue
            lines.append(f"**{person}** · face {len(measured)}/{len(frames)}, pose "
                         f"{count_pose}/{len(frames)} frames.")
            if measured:
                yaw, pitch, roll = (median(face["head"][axis] for face in measured) for axis in ("yaw", "pitch", "roll"))
                lines.append(f"- Typical head {angle(yaw, 'screen-right', 'screen-left')}, "
                             f"{angle(pitch, 'down', 'up')}, {angle(roll, 'counterclockwise', 'clockwise')} roll. "
                             f"Copy signed yaw/pitch/roll **{yaw:+.0f}, {pitch:+.0f}, {roll:+.0f}**.")
                for axis, name in (("pitch", "nod"), ("yaw", "shake")):
                    wave = [(f["t"], face["head"][axis] if face else None) for f, face in zip(frames, faces)]
                    detected, crests = cycles(wave, 9 if axis == "pitch" else 13)
                    if detected:
                        period = median(s[2] for s in detected)
                        swing = median(s[3] for s in detected)
                        times = ", ".join(f"{beat:.2f}s" for beat in crests[:8])
                        label = "downbeat" if axis == "pitch" else "rightward peak"
                        lines.append(f"- {len(crests)} possible {name} {label}(s) at {times}. "
                                     f"Median period {period:.2f}s ({1 / period:.1f} Hz), swing {swing:.0f}° peak-to-trough.")
                    else:
                        change, start, end, a, b = strongest_change(wave)
                        if change >= 15:
                            lines.append(f"- {axis.title()} sweep {a:+.0f}° → {b:+.0f}° at {start:.2f}–{end:.2f}s.")
                changes = []
                for key, extract in (
                    ("squint", lambda k: (k["lowL"] + k["lowR"]) / 2),
                    ("brows", lambda k: (k["browL"] + k["browR"]) / 2),
                    ("smile", lambda k: k["smile"]),
                    ("mouth open", lambda k: k["open"]),
                ):
                    peak = strongest_change([(f["t"], extract(face["kit"]) if face else None)
                                             for f, face in zip(frames, faces)], .85)
                    values = [extract(face["kit"]) for face in measured]
                    if peak[0] >= .15:
                        _, a, b, low, high = peak
                        changes.append((peak[0], f"{key} {low:.2f} → {high:.2f} at {a:.2f}–{b:.2f}s"))
                    elif abs(median(values)) >= .30 or (key == "brows" and median(values) <= -.15):
                        held = median(values)
                        word = f"held {key} lowered" if key == "brows" and held < 0 else f"held {key}"
                        changes.append((.15 + abs(held) / 10, f"{word} ≈{held:+.2f}"))
                if changes:
                    lines.append("- Face beats " + " / ".join(label for _, label in sorted(changes, reverse=True)[:3]) + ".")
                sides = side_differences(frames, faces, measured)
                if sides:
                    lines.append("- One-sided (kit sides: L = screen-left when facing camera) " + " / ".join(sides) + ".")
                if count_pose * 2 < len(measured):
                    travel = [(frame["t"], (face["box"][0] + face["box"][2]) / 2 if face else None)
                              for frame, face in zip(frames, faces)]
                    amount, a, b, old, new = strongest_change(travel)
                    if amount >= .05:
                        lines.append(f"- Face center moves across the image from x={old:.2f} to {new:.2f} "
                                     f"at {a:.2f}–{b:.2f}s. Use as a screen-space cue.")
            body = [(frame["t"], body_channels(frame, person, aspect)) for frame in frames]
            both = "both hands lift (image height)"
            span = "hands-apart span (image width)"
            lift, rise_start, rise_end, _, _ = strongest_change([(t, values.get(both)) for t, values in body], rising=True)
            if lift >= .10:
                up = [(t, v) for t, v in body if rise_end <= t <= rise_end + 1.4 and span in v]
                spread = strongest_change([(t, v[span]) for t, v in up], rising=True)
                if spread[0] >= .1:
                    _, a, b, narrow, wide = spread
                    lines.append(f"- Both wrists rise {lift:.2f} image heights at {rise_start:.2f}–{rise_end:.2f}s, "
                                 f"then spread {narrow:.2f} → {wide:.2f} image widths at {a:.2f}–{b:.2f}s. Possible shrug.")
            changes = []
            for key in dict.fromkeys(key for _, values in body for key in values):
                threshold = 7 if "degrees" in key else .035
                amount, a, b, old, new = strongest_change([(t, values.get(key)) for t, values in body])
                if amount >= threshold:
                    changes.append((amount / threshold, f"{key} {old:+.2f} → {new:+.2f} at {a:.2f}–{b:.2f}s"))
            if changes:
                lines.append("- Body beats " + " / ".join(label for _, label in sorted(changes, reverse=True)[:3]) + ".")
        if not found:
            lines.append("No person measurements.")
        if sparse:
            lines.append("Sparse tracks, measured frames only · " + " / ".join(sparse) + ".")
    return "\n".join(lines) + "\n"
