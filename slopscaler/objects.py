"""Link repeated object boxes within each shot and measure display-time coverage."""
from statistics import median

from .tracking import overlap, track_assignment


def summarize_objects(frames, start, end):
    tracks = []
    duration = sum(frame["dt"] for frame in frames[start:end])
    for i in range(start, end):
        frame = frames[i]
        detections = frame["objects"]
        active = [track for track in tracks if frame["t"] - track["time"] <= .4]
        assigned = track_assignment([
            [1 - overlap(d["box"], track["last"]) if d["label"] == track["label"] else 2
             for track in active] for d in detections
        ], .75)
        for j, detection in enumerate(detections):
            if j in assigned:
                track = active[assigned[j]]
            else:
                track = dict(label=detection["label"], frames=[], display=0., scores=[])
                tracks.append(track)
            track["frames"].append(i)
            track["display"] += frame["dt"]
            track["scores"].append(detection["score"])
            track["last"], track["time"] = detection["box"], frame["t"]
            if detection["score"] == max(track["scores"]):
                track["box"] = detection["box"]
    return [
        dict(label=track["label"], box=track["box"], first_frame=track["frames"][0],
             last_frame=track["frames"][-1], coverage=round(track["display"] / duration, 4),
             median_score=round(median(track["scores"]), 4))
        for track in tracks
        if len(track["frames"]) >= 2 and track["display"] / duration >= .40 and median(track["scores"]) >= .55
    ]
