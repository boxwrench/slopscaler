"""Clip in, toy-cartoon remake out. Before the first time: slopscaler setup. To look everything over: slopscaler check."""

import argparse
import base64
import json
import re
import select
import shlex
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

from . import __version__
from .feedback import back, change, real_arms
from .motion import pack
from .server import Model, say, settings
from .movie import has_sound, keep_measured, make, side_by_side, forget_plan

ROOT = Path(__file__).resolve().parent.parent

LOOK = """Describe this film still so a 3D artist who cannot see it can rebuild it as a cartoon that people recognise instantly.
One short line each, with a hex colour wherever it applies, measured as the thing's own colour, not the shadow on it:
subject and age; head shape; hair (where it starts, volume, direction, length); eyebrows; eyes; nose; mouth and teeth;
facial hair (exactly which areas it covers) or none; skin; glasses, hat or other accessories; each piece of clothing and
its neckline; expression in plain words; pose; background objects and where they sit; lighting.
Then a line PROPORTIONS: going from the top of the head (0) to the bottom of the chin or beard (1), the heights of the
hairline, eyebrows, eyes, nose tip and mouth; the head width divided by the head height; the gap between the eye centres,
the mouth width and the nose width, each as a fraction of the head width.
Then a line FRAMING: how much of the frame height the head fills, and what the shoulders cover.
Then a line SIGNATURE: the three features that make this subject recognisable. Do not name any real person."""

JUDGE = """Left: the original film still. Right: our 3D cartoon remake of the same moment. The remake is meant to look like a chunky,
smooth, slightly shiny toy with a big head, so do not complain about realism or skin texture. It must be recognisable at a
glance as the same character, clothes, expression, framing and place.
Line 1 must be exactly: SCORE: n   (n from 0 to 10 for recognisability)
Then list up to 5 faults, worst first, one line each: what is wrong, then "Fix:" with one concrete change to shape, size,
position or colour. Report anything detached, floating, hidden, too dark to see or out of frame."""

DUEL = """Left: the original film still. Middle: remake A. Right: remake B. Both are chunky toy-style 3D cartoons of the original.
Which one would people more easily recognise as the original character and scene, with fewer broken, detached or hidden parts?
Answer with one line only: BETTER: A   or   BETTER: B"""

BUILD = """Use the installed meme-gif-maker skill's parts and scripts, but follow THIS brief where it differs from the skill. Work only in the current folder. Do not open images or call any model API; another step reviews the pictures.

Goal: a 3D toy-cartoon remake of the clip that people recognise INSTANTLY: same subject, same clothes, same place, same expression, rebuilt from chunky smooth shapes with a big head. Exaggerate the features the subject really has. Do not invent a different character, creature, colours or costume.

look-notes.txt describes stills from the clip: read it first and build every item in it, with its colours and proportions. summary.md has the measured beats. The motion is already measured in motion.js. Read only its first 6 lines, never the data line. In index.html:
  import * as M from './motion.js';
  face.set(M.faceAt(t));  const h = M.headAt(t);  head.rotation.set(h.pitch, h.yaw, h.roll, 'YXZ');
  M.spotAt(t) gives where the face sits in the frame and how big it is; use it to place, size and bob the head. Move the neck and shoulders a little with it so they stay joined. Keep the chin inside the frame.
Do not write your own head or expression keyframes.

Build: copy the skill's assets/template.html to index.html, and assets/caption.js, assets/kit.js and assets/vendor/ beside it. Set duration to M.duration. Captions blank.
- One head group holds skull, hair, ears, nose, facial hair, face, teeth and glasses, so everything turns together.
- Seat every feature ON the skull: a helper raycasts along -z onto the skull at rest and returns the surface z at (x,y). Sink each piece slightly into the surface and curve wide pieces back at their ends. Nothing may hover.
- Hair is a few big overlapping K.blob volumes with real thickness that wrap the skull and follow the described hairline. Never thin lines, tubes or stripes on a bare scalp. Beards are the same: one continuous volume wrapping the jaw.
- The kit mouth has no teeth. If teeth show in the clip, hide the kit mouth and make your own with a dark inside, a tooth row and thin lips; smile must lift the corners clearly up into the cheeks.
- M.faceAt already sets how far the eyelids close. Use its lid values unchanged, never lower or scale them, and make the eyes big enough that the whites and pupils read clearly.
- When the head dips, the chin and mouth pass IN FRONT of the collar and chest: keep the head group far enough forward in z that clothes never cover the mouth.
- The nose never covers the eyes. Glasses are solid and dark if the notes say sunglasses.
- Clothes: wide shoulders that fill the bottom of the frame, the collar meeting the neck. Dark clothes on a dark background still need a visible edge: lighten them and add rim light.
- Light the subject brightly enough to read at thumbnail size. Skin must look like the described colour in the final render, so keep the key light close to white.

Then run the skill's scripts/check.py . until it passes, and scripts/render.py . --gif meme.gif --mp4 meme.mp4. Take the first tool action now."""

FIX = """The 3D meme in this folder (index.html) was rendered and compared with the original clip. The review is in review.txt; look-notes.txt describes the original. Work only in the current folder. Do not open images or call any model API.

Read review.txt, then the parts of index.html it concerns, and fix every fault it lists, worst first. Rebuild a feature from scratch if a small tweak will not do. Keep what the review does not mention, keep motion.js and the way it drives the head and face, and do not redesign the character.
Do not swap one fault for its opposite: change sizes by about a third at a time. If the eyes look closed, enlarge the eyes; never lower or scale the lid values from M.faceAt.
Hair and beards must be thick, connected K.blob volumes wrapping the skull, never stripes or separate pads, and the hair at the sides must join the hair at the back; clothes never cover the mouth; every feature stays seated on the skull; the subject stays bright enough to read.
Then run the meme-gif-maker skill's scripts/check.py . until it passes, and scripts/render.py . --gif meme.gif --mp4 meme.mp4. Take the first tool action now."""


def run(command, **options):
    return subprocess.run(command, check=True, **options)


def still(source, seconds, target, width=448):
    # step back from the very end so a frame always exists
    for at in (seconds, max(0, seconds - 0.2), 0):
        done = subprocess.run(["ffmpeg", "-v", "error", "-y", "-threads", "2", "-ss", f"{at:.3f}", "-i", str(source),
                               "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "3", str(target)],
                              stderr=subprocess.DEVNULL)
        if done.returncode == 0 and target.exists():
            return target
    raise RuntimeError(f"no frame at {seconds:.2f}s in {source}")


def add_sound(clip, start, video):
    """Put the clip's own sound, from the remade part, on a silent render."""
    if not has_sound(clip):
        return False
    voiced = video.with_name("voiced.mp4")
    run(["ffmpeg", "-v", "error", "-y", "-threads", "2", "-i", str(video), "-ss", f"{start:.3f}", "-i", str(clip),
         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", str(voiced)])
    voiced.replace(video)
    return True


def work(model, folder, prompt, label, minutes):
    model.ready()
    command = (f"cd {shlex.quote(folder)} && timeout --kill-after=30s {minutes}m "
               f"\"$HOME/.hermes/hermes-agent/venv/bin/hermes\" --in \"$PWD\" --provider {shlex.quote(model.provider)} "
               f"--model {shlex.quote(model.name)} --reasoning low --toolsets terminal,file,skills --skills meme-gif-maker "
               f"--usage-file \"$PWD/usage-{label}.json\" --oneshot \"$(cat)\" > hermes-{label}.log 2>&1")
    # Watch the server meanwhile: restarted quickly, it is back before hermes runs out of its own retries.
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(model.ssh, command, input=prompt)
        while not wait([job], timeout=5).done:
            model.check()
        return job.result().returncode


def judge(model, clip, result, moments, start, folder, label):
    """Compare clip and render side by side at the key moments. Returns (mean score, review text)."""
    scores, reviews = [], []
    for index, moment in enumerate(moments):
        a = still(clip, moment, folder / f"{label}-{index}-clip.jpg")
        b = still(result, moment - start, folder / f"{label}-{index}-ours.jpg")
        pair = folder / f"{label}-{index}.jpg"
        run(["ffmpeg", "-v", "error", "-y", "-i", str(a), "-i", str(b), "-filter_complex",
             "[1][0]scale2ref=iw:ih[r][l];[l][r]hstack", "-q:v", "3", str(pair)])
        text = model.look(pair, JUDGE)
        found = re.search(r"SCORE:\**\s*(\d+(?:\.\d+)?)", text)
        scores.append(float(found.group(1)) if found else 0.0)
        reviews.append(f"At {moment - start:.2f}s:\n{text}")
    return sum(scores) / len(scores), "\n\n".join(reviews)


def beats(model, clip, new, old, moment, start, folder, label):
    """True if the model prefers the new render to the old one with the pictures in either order."""
    views = [still(clip, moment, folder / f"{label}-duel-clip.jpg", 360),
             still(new, moment - start, folder / f"{label}-duel-new.jpg", 360),
             still(old, moment - start, folder / f"{label}-duel-old.jpg", 360)]
    for order, winner in (((0, 1, 2), "A"), ((0, 2, 1), "B")):
        sheet = folder / f"{label}-duel-{winner}.jpg"
        inputs = [part for index in order for part in ("-i", str(views[index]))]
        run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex",
             "[0]scale=360:276[a];[1]scale=360:276[b];[2]scale=360:276[c];[a][b][c]hstack=3", "-q:v", "3", str(sheet)])
        found = re.search(r"BETTER:\**\s*([AB])", model.look(sheet, DUEL))
        if not found or found.group(1) != winner:
            return False
    return True


def agree(spine, patience=120):
    """Show the plan and wait a moment for a correction; without an answer it goes on."""
    print(f"Is that right? Press Enter, or type what is wrong. It goes on by itself in {patience // 60} minutes. > ", end="", flush=True)
    ready, _, _ = select.select([sys.stdin], [], [], patience)
    print()
    return sys.stdin.readline().strip() if ready else ""


NEEDED = ('a description of the clip is needed. Ask the owner, do not make it up: who is who, what happens in which order, who holds what, and which joke or '
          'threat must come across. Then: slopscaler CLIP --about "THEIR WORDS"')


def final_exists(options):
    out = (options.out or ROOT / "projects" / options.clip.stem).resolve()
    return (out / "final" / f"{options.clip.stem}-remake.mp4").exists() and (out / "assets" / "page" / "movie.js").exists()


def described(assets):
    return (assets / "about.txt").exists() and bool((assets / "about.txt").read_text().strip())


def main():
    if sys.argv[1:2] in (["setup"], ["check"]):
        from .setup import main as prepare
        raise SystemExit(prepare(sys.argv[1:]))
    parser = argparse.ArgumentParser(prog="slopscaler", description=__doc__)
    parser.add_argument("clip", type=Path, help="MP4, WebM or GIF")
    parser.add_argument("-o", "--out", type=Path, help="project folder (default: projects/<clip name>)")
    parser.add_argument("--rounds", type=int, default=0, help=argparse.SUPPRESS)
    parser.add_argument("--good", type=float, default=8, help=argparse.SUPPRESS)
    kept = settings()
    parser.add_argument("--url", default=kept["url"], help="address of an OpenAI-compatible model server, up to /v1 (now %(default)s)")
    parser.add_argument("--model", default=kept["model"], help="the model's name there; it must be able to see pictures (now %(default)s)")
    parser.add_argument("--key-env", default=kept["key_env"], help="name of the environment variable that holds the API key, if one is needed")
    parser.add_argument("--together", type=int, default=kept["together"], help="questions your model server answers at the same time (default: 1)")
    parser.add_argument("--workers", type=int, default=kept["workers"], help="browsers that render at the same time (default: up to 4)")
    parser.add_argument("--host", default=kept["host"], help="instead of --url: a second machine, reached with ssh, that runs the model and renders")
    parser.add_argument("--port", type=int, default=kept["port"], help="with --host: the model's port there")
    parser.add_argument("--service", default=kept["service"], help="with --host: user service to restart if the model has crashed")
    parser.add_argument("--provider", default=kept["provider"], help=argparse.SUPPRESS)   # an agent on that machine builds short clips of one shot
    parser.add_argument("--version", action="version", version=f"slopscaler {__version__}")
    parser.add_argument("--about", default="", help="needed: in a sentence or two, what the clip is about and what must come across; kept for --resume")
    parser.add_argument("--plan", action="store_true", help="stop after the plan, to look it over; go on with --resume")
    parser.add_argument("--resume", action="store_true", help="finish an interrupted run of a clip with cuts, keeping what it made")
    parser.add_argument("--change", default="", help="what to change about a finished remake, in your own words; only that is redone")
    parser.add_argument("--bodies", action="store_true", help="real arms from a second body tracker instead of stock moves; also for a finished remake, without the model. Fetches 83 MB the first time")
    parser.add_argument("--undo", action="store_true", help="go back to the version before the last change")
    options = parser.parse_args()
    if not options.clip.is_file():
        parser.error(f"there is no clip at {options.clip}")
    redress = options.bodies and final_exists(options)
    if not options.model and not options.undo and not redress:
        parser.error("no model chosen yet: run `slopscaler setup`, or give --url and --model")
    clip = options.clip.resolve()
    out = (options.out or ROOT / "projects" / clip.stem).resolve()
    assets = out / "assets"
    page, checks, measured = assets / "page", assets / "checks", assets / "measured"
    final = out / "final" / f"{clip.stem}-remake.mp4"
    if redress and not (options.change.strip() or options.undo or options.resume):
        if not real_arms(clip, out, Model(options)):
            say("nothing was changed")
        return
    if options.change.strip() or options.undo:
        if not final.exists() or not (page / "movie.js").exists():
            parser.error(f"{out} has no finished remake of a scene to change")
        if options.undo:
            say("back to the version before" if back(out, final) else "there is no earlier version")
        if options.change.strip():
            change(clip, out, Model(options), options.change)
        return
    if (assets.exists() or final.exists()) and not options.resume:
        parser.error(f"{out} already has a remake; choose another -o, or --resume to finish an interrupted one")
    if not options.about.strip() and not described(assets):   # asked before anything is made: left alone, models miss the point of a scene
        if sys.stdin.isatty():
            print("What is this clip about, and what has to come across? Who is who, who holds what, what is the joke or the threat?")
            options.about = input("(one or two sentences) > ")
        if not options.about.strip():
            parser.error(NEEDED)
    (page / "source").mkdir(parents=True, exist_ok=True)
    for folder in (checks, out / "input", final.parent, out / "draft"):
        folder.mkdir(exist_ok=True)
    if clip.parent != out / "input":
        shutil.copy(clip, out / "input")
    if options.about.strip():
        kept = assets / "about.txt"
        if not kept.exists() or kept.read_text().strip() != options.about.strip():   # the same words again change nothing
            forget_plan(out)
        kept.write_text(options.about.strip() + "\n")
    about = (assets / "about.txt").read_text() if (assets / "about.txt").exists() else ""
    model = Model(options)
    began = time.time()

    say("1. measuring the motion")
    if not (measured / "scene.json").exists():
        run([sys.executable, "-m", "slopscaler", str(clip), "-o", str(measured)], cwd=ROOT,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    scene = json.loads((measured / "scene.json").read_text())
    keep_measured(out)
    if len(scene["shots"]) > 1 or scene["clip"]["duration"] > 8 or not (options.host and options.provider):   # the other route needs an agent
        make(clip, scene, out, model, about=about, bodies=options.bodies, confirm=(lambda spine: None) if options.plan else agree if sys.stdin.isatty() else None)
        while sys.stdin.isatty() and not options.plan and (words := input("Watch it. What should change? (just Enter when it is good) > ").strip()):
            change(clip, out, model, words)
        return
    motion, info, moments = pack(scene)
    (page / "motion.js").write_text(motion)
    (page / "source" / "info.json").write_text(json.dumps(info))
    shutil.copy(ROOT / "slopscaler.js", page)
    shutil.copy(measured / "summary.md", page)
    start = scene["shots"][0]["start"]

    say("2. looking at the clip")
    notes = [f"STILL AT {t - start:.2f}s\n" + model.look(still(clip, t, checks / f"look-{i}.jpg"), LOOK)
             for i, t in enumerate(moments)]
    (page / "look-notes.txt").write_text("\n\n".join(notes) + "\n")

    remote = f"memes/qs-{clip.stem}-{time.strftime('%m%d-%H%M%S')}"
    made = model.ssh(f"mkdir {shlex.quote(remote)}")
    if made.returncode:
        raise RuntimeError(made.stderr.strip())
    run(["scp", "-q", "-r", "-o", "BatchMode=yes", f"{page}/.", f"{options.host}:{remote}/"])

    best, score, review = None, 0.0, None
    for number in range(options.rounds + 1):
        label = f"round{number}"
        say("3. building the scene" if best is None else f"4. fixing it, round {number} of {options.rounds}")
        result = out / "draft" / label
        result.mkdir()
        for attempt in range(3):   # a crash repeats the same round with the same instructions
            model.ssh(f"cd {shlex.quote(remote)} && rm -f meme.gif meme.mp4")   # only this run's own renders
            code = work(model, remote, BUILD if best is None else FIX, f"{label}-{attempt}", 40 if best is None else 20)
            for name in ("meme.mp4", "meme.gif", "index.html"):
                subprocess.run(["scp", "-q", "-o", "BatchMode=yes", f"{options.host}:{remote}/{name}", str(result)],
                               stderr=subprocess.DEVNULL)
            if (result / "meme.mp4").exists():
                break
            say(f"  interrupted (exit {code}); doing this round again")
        else:
            break
        if best and (result / "index.html").read_bytes() == (best / "index.html").read_bytes():
            say("  nothing was changed")
            continue
        new_score, new_review = judge(model, clip, result / "meme.mp4", moments, start, checks, label)
        (result / "review.txt").write_text(new_review + "\n")
        if best is None or beats(model, clip, result / "meme.mp4", best / "meme.mp4", moments[0], start, checks, label):
            best, score, review = result, new_score, new_review
            say(f"  keeping this one; it scores itself {score:g}/10")
        else:
            say(f"  not better ({new_score:g}/10); going back to {best.name}")
            run(["scp", "-q", "-o", "BatchMode=yes", str(best / "index.html"), f"{options.host}:{remote}/index.html"])
            review = ((best / "review.txt").read_text() + "\nAn earlier attempt at these fixes made the picture worse and was "
                      "undone. Its own faults were:\n" + new_review + "\nTake a different, more careful approach.")
        if score >= options.good:
            break
        model.ssh(f"cat > {shlex.quote(remote + '/review.txt')}", input=review + "\n")
    if best is None:
        parser.exit(1, "No video was produced.\n")
    for name in ("meme.mp4", "meme.gif"):
        if (best / name).exists():
            shutil.copy(best / name, final.with_suffix(Path(name).suffix))
    if add_sound(clip, start, final):
        say("  added the clip's own sound")
    side_by_side(clip, start, final)
    from .showcase import four_panes
    four_panes(clip, start, final, [], ROOT / "models")
    say(f"done in {(time.time() - began) / 60:.0f} min: {final} (from {best.name}, {score:g}/10)")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, KeyboardInterrupt) as error:
        raise SystemExit(f"slopscaler stopped: {error or 'interrupted'}\nWhat is finished is kept; add --resume to go on.")
