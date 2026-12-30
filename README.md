# slopscaler

Hand it a film clip and a sentence about it. A vision model you choose, small and local if you like, remakes it as a silly 3D toy
cartoon, cut for cut, **with the original sound**.

**[Watch the examples](https://boxwrench.github.io/slopscaler/)** · **[Six famous scenes](https://boxwrench.github.io/slopscaler/clips.html)** · version 0.1 · [MIT license](LICENSE)

![His Girl Friday, 1940, beside its remake](docs/media/restaurant.jpg)
![Charade, 1963, beside its remake](docs/media/funeral.jpg)

This is an early version. The remake gets things wrong, and that is part of the charm. The aim is that people recognise the scene and that
its main idea survives.

**Contents:** [What you need](#what-you-need) · [Install](#install) · [Your first clip](#your-first-clip) ·
[Writing a good summary](#writing-a-good-summary) · [Giving feedback](#giving-feedback) · [All options](#all-options) ·
[What you get](#what-you-get) · [How it works](#how-it-works) · [Choosing a model](#choosing-a-model) · [How long it takes](#how-long-it-takes) ·
[Weak spots](#known-weak-spots) · [Trouble](#when-something-goes-wrong) · [Privacy](#privacy-and-safety) · [With an agent](#with-an-agent) ·
[Second machine](#the-model-on-a-second-machine) · [For developers](#for-developers)

## What you need

| | |
|---|---|
| System | Linux. macOS may work but has not been tried. Windows has not been tried either; WSL is the likely way. |
| Programs | [uv](https://docs.astral.sh/uv/) (brings its own Python 3.12), `ffmpeg`, Chrome or Chromium |
| Disk | about 1.2 GB: 900 MB of Python packages, 270 MB of small measuring models |
| Graphics card | not needed by slopscaler. Your model may need one. |
| A model | one that can **see pictures and write JavaScript**, behind an OpenAI-compatible address. See [Choosing a model](#choosing-a-model). |

## Install

```bash
git clone https://github.com/boxwrench/slopscaler
cd slopscaler
bin/slopscaler setup
```

Setup does four things and says `ok` or `WRONG` for each:

1. makes a private Python environment in `.venv/` and installs the packages in it;
2. checks `ffmpeg` and starts Chrome once;
3. downloads the measuring models and compares their checksums ([list and sources](models/MODELS.md));
4. asks for your model's address and name, then shows it a picture of a red ball to make sure it can see.

To skip the questions, give the answers:

```bash
bin/slopscaler setup --url http://127.0.0.1:8080/v1 --model my-model
```

For an API that wants a key, put the key in an environment variable and tell slopscaler the variable's *name*. The key itself is never
written to disk:

```bash
export MY_API_KEY=...
bin/slopscaler setup --url https://api.example.com/v1 --model some-vision-model --key-env MY_API_KEY
```

The answers are kept in `settings.json`. Run setup again to change them. `bin/slopscaler check` looks everything over without changing it.

## Your first clip

Pick 10 to 30 seconds with one to three people, faces or upper bodies in view, and lines people know. MP4, WebM and GIF work as input;
a GIF has no sound.

```bash
bin/slopscaler movie.mp4 --about "Johnny teases his nervous sister in a graveyard. He is joking, but a real zombie comes up behind them."
```

It prints each step as it goes. When you run it in a terminal, it shows its plan first and waits two minutes for a correction; press Enter
if the plan is right. The result is in `projects/movie/final/`.

To see the plan before spending time on the rest:

```bash
bin/slopscaler movie.mp4 --about "..." --plan
bin/slopscaler movie.mp4 --resume                              # happy with it: go on
bin/slopscaler movie.mp4 --resume --plan --about "better words" # not happy: plan again
```

No clip in mind? [Scenes to try](IDEAS.md) lists famous ones from old films in the public domain, with descriptions to start from.

To cut a piece out of a longer film first:

```bash
ffmpeg -ss 00:12:30 -t 25 -i film.mp4 -c:v libx264 -c:a aac movie.mp4
```

## Writing a good summary

A summary is required, and it matters more than any setting. Left alone, models miss the point of a scene or take a sword for a whip. Say:

- **who is who**, with something to tell them by: "the editor in the light suit", "her meek fiancé in the dark one";
- **what happens**, in order;
- **who holds what**, if it matters: a sword, a gun, a whip;
- **what must come across**: the joke, the threat, the trick.

| Weak | Better |
|---|---|
| "a funeral scene" | "Strange men the widow has never seen march in one by one to check that her husband is really dead. A bald man with glasses sneezes on the body. Solemn but absurd." |
| "two people talking in a restaurant" | "A newspaper editor in a light suit sneaks off to the head waiter to set up a fake phone call, then comes back all smiles. The fiancé in the dark suit suspects nothing, the ex-wife in the hat does." |

## Giving feedback

Say what you think in your own words. slopscaler works out which part it touches and redoes only that, then renders again:

```bash
bin/slopscaler movie.mp4 --change "the zombie should be scarier and bigger, and the man in shot 3 should be Johnny"
bin/slopscaler movie.mp4 --undo      # back to the version before
```

It can redesign a character or a place, change who somebody is, make somebody bigger or smaller, put somebody in front, take a person
out, or stop an effect such as rain. It cannot add an action that was not tracked. It says so when it cannot do something. Every
version is kept in `draft/versions/`.

## All options

| Option | What it does |
|---|---|
| `--about "..."` | needed: what the clip is about. Kept for later runs of the same project. New words mean a new plan and new characters. |
| `--plan` | stop after the plan |
| `--resume` | finish an interrupted run, keeping every answer and design it already has |
| `--change "..."` | change a finished remake |
| `--undo` | go back one version |
| `-o folder` | project folder; default `projects/<clip name>/` |
| `--url`, `--model`, `--key-env` | use another model this once, instead of the one in `settings.json` |
| `--together N` | how many questions your model server answers at the same time; default 1 |
| `--workers N` | how many browsers render at once; default half your processor cores, 4 at most |
| `--host`, `--port`, `--service` | [the model on a second machine](#the-model-on-a-second-machine) |
| `--version`, `--help` | |

`slopscaler setup` and `slopscaler check` are described under [Install](#install).

## What you get

Everything for one clip is in one folder, `projects/<clip name>/`:

| Folder | What is in it |
|---|---|
| `input/` | the clip |
| `final/` | `<clip>-remake.mp4`, `side-by-side.mp4` with the film next to it, and `four-panes.mp4`, which adds the tracking and the depth map |
| `draft/` | the in-between pictures: traced faces and bodies, depth maps, portraits of the characters and places, earlier versions |
| `assets/` | what the remake is made from: the plan (`spine.txt`), what the model was shown and said (`checks/`), the measurements (`measured/`), and the scene itself (`page/`) |

The scene is a live web page as well. To play it in the browser:

```bash
python3 -m http.server -d projects/movie/assets/page     # then open http://localhost:8000
```

## How it works

![Film, remake, tracking and depth map](docs/media/how.jpg)

1. **Measure.** On your processor: where the cuts are, faces with their expressions, body joints, depth, camera movement
   ([MediaPipe](https://github.com/google-ai-edge/mediapipe) and [Depth Anything V2 Small](https://github.com/DepthAnything/Depth-Anything-V2)).
   [Whisper](https://github.com/SYSTRAN/faster-whisper) writes down what is said, in English.
2. **Plan.** The model gets stills, the dialogue and your summary, and writes down the main idea, what must be there, what may go wrong,
   and a cast of up to six. It also names the one object the scene turns on, if there is one.
3. **Look.** Every shot is placed first: which room or street it is in, and what is really there. The plan is corrected against that, so
   that something from one place does not turn up in another. The model also checks what people hold and when a gun is fired. For each shot the model lists who is where, how they stand or sit, which way they face, and whether their legs can
   be seen. The tracker then follows everybody in their own box. The depth map decides who stands in front of whom. If somebody
   suddenly wears different clothes, the model is asked to look again.
4. **Design.** The model writes one small three.js module per character and per place, from a kit of toy parts with a face that can act. Each
   is tried in a browser at once; if it does not run or hides the face, the model gets one chance to fix it. If that fails too, a
   plain stand-in takes its place.
   Before the long rendering the model judges a few stills and gets one repair.
5. **Render.** slopscaler, not the model, does the cuts, framing, expressions, gestures and timing, from the measurements. Headless
   browsers draw 24 pictures a second at 1280 pixels wide, and the clip's own sound goes underneath.
6. **Check.** The model looks at stills of the result and says which points of the plan come across. This is only a report and not a
   reliable one; your eye is better.

The model decides what things look like and what they mean. The measurements decide how things move. That split is why a small
model is enough.

## Choosing a model

It must accept pictures and be decent at writing JavaScript. It gets up to about a dozen stills in one picture at a time, and its answers can run to
16,000 tokens including its thinking, so give it 32,000 tokens of context or more.

**Tried so far:** one model, NemoChonk Nano (Mistral 5 Nano, a CROWN build), on a mini PC and on a desktop graphics card. Everything else is untested, and reports
are welcome.

slopscaler talks plain `POST /chat/completions` with pictures as `image_url` data, one request at a time unless you set `--together`. If a server does not know
`reasoning_effort`, `temperature` or `max_tokens`, it is asked again without them. Usual addresses:

| Server | Address |
|---|---|
| llama.cpp `llama-server` | `http://127.0.0.1:8080/v1` |
| Ollama | `http://127.0.0.1:11434/v1` |
| LM Studio | `http://127.0.0.1:1234/v1` |
| vLLM | `http://127.0.0.1:8000/v1` |

## How long it takes

Measured with NemoChonk Nano on a mini PC, each clip from start to finish. Most of it is the model looking and designing, so your model's
speed decides.

| Clip | Shots | Time |
|---|---:|---:|
| 20 s | 2 | 18 min |
| 50 s | 4 | 37 min |
| 60 s | 11 | 40 min |
| 90 s | 13 | 47 min |

With the model on a desktop graphics card and `--together 3`, a clip of 133 seconds with 50 shots took about 40 minutes, in two parts
because that run was interrupted once.

A `--change` with one redesign took about 4 minutes for a 30-second clip, and 10 minutes for the one of 133 seconds. Expect to want one round of it.

## Known weak spots

- **Who is who.** The model sometimes gives one person two names, or two people one, above all when they dress alike.
- **Actions with things.** Swords, guns and drumsticks are drawn in the hand, but may float beside it for a moment. A sneeze, a phone call or
  a handed-over ring often does not read.
- **Mouths** move only as far as the tracker sees them, so small or dark faces talk with closed mouths.
- **People in a car** sit behind its windscreen, but the street does not move.
- **Somebody missing.** Now and then a person is absent from a shot, or appears a second time, much too small.
- **Colours of clothes** can come out wrong, for example a light suit as a dark one.
- **High camera angles.** People seen from above may hover.
- **Big crowds.** Only people who matter get their own design; small people in the background are left out.
- **Speech** is understood in English only. Other languages still play, but the model does not get the words.
- **Clips of a single short shot** have hardly been tried with this version.

## When something goes wrong

| What you see | What to do |
|---|---|
| anything at all | `bin/slopscaler check` first |
| `no model chosen yet` | `bin/slopscaler setup` |
| `it answers, but does not seem to see pictures` | the model or the server has no vision support; llama.cpp, for one, also needs the model's `mmproj` file |
| `refused (401)` or `(403)` | the key is wrong, or the variable named by `--key-env` holds something else |
| `refused (404)` | the address should end in `/v1`, and the model name must be exactly the server's |
| `gave no answer ... asking again without thinking` | the model got lost in thought; it is asked again by itself, and most questions can be skipped if that fails too |
| `the model server did not answer` | the server is down or busy; it is asked again a few times |
| Chrome cannot start | set `CHROME_PATH`. In a container without user namespaces, `SLOPSCALER_NO_SANDBOX=1` turns off the browser's sandbox; mind the note below. |
| it stopped halfway | run the same command with `--resume` |
| `already has a remake` | choose another folder with `-o`, or use `--change` or `--resume` |
| somebody should run, jump, be lifted, hug or fall, and does not | `--change "she runs to him and he lifts her up"`: the app follows them through the original again |
| the wrong person got the wrong face | `--change "the man on the left in shot 3 is the waiter"` |
| the point of the scene is missed | `--resume --about "..."` with a clearer summary |

## Privacy and safety

- **With a hosted API, still pictures from your clip and its dialogue are sent to that service.** With a local model nothing leaves your
  network after setup.
- **The characters are code that the model wrote.** It runs only in a sandboxed browser page that is not allowed to load anything from the
  internet. Keep the sandbox on unless you have a reason.
- **Rights.** Remaking a film does not give you rights to it, and the sound is the original. Mind that before you post. The examples in this README
  and on the front page come from films in the public domain in the United States. The [clips page](https://boxwrench.github.io/slopscaler/clips.html)
  is fan-made from films that are not; the MIT license does not cover those clips, and they come down if an owner asks.

## With an agent

[`skill/slopscaler/`](skill/slopscaler/SKILL.md) is a small skill for agents that load `SKILL.md` folders, such as Hermes. Copy the folder to where your agent
keeps its skills. It teaches the agent to ask you what the clip is about, show you the plan, run slopscaler in the background and pass
on your feedback. It is new and has not been tried much.

## The model on a second machine

If the model's port can be reached over the network, just use its address. If you only have ssh:

```bash
bin/slopscaler setup --host mybox --model my-model
```

The model is then asked on `127.0.0.1:8097` of that machine (`--port` changes it) and the rendering happens there too, in a temporary
folder that is removed afterwards. It needs key-based ssh, Python 3, `ffmpeg` and Chrome there. With `--service name.service`, a systemd user
service is restarted when the model has crashed.

## For developers

```bash
.venv/bin/python -m unittest discover -s tests     # no model needed
bin/slopscaler-measure clip.mp4 -o folder          # the measurements alone
```

| File | What it does |
|---|---|
| `slopscaler/meme.py` | the command |
| `slopscaler/setup.py`, `server.py` | setup and check; the connection to the model and the place to render |
| `slopscaler/spine.py` | the plan: idea, cast, effects, key object |
| `slopscaler/movie.py` | the run from plan to video, with most of the prompts |
| `slopscaler/bodies.py` | everybody in a wide shot: boxes, joints, depth order |
| `slopscaler/places.py` | which shot is in which place, what stands in front of people, and the summary checked against all of it |
| `slopscaler/acting.py` | action: who runs, jumps, lifts, drums or fights, and when |
| `slopscaler/feedback.py` | `--change` and `--undo` |
| `slopscaler/stage/` | the web page that plays a remake, and the script that renders it |
| `slopscaler.js`, [`SCHEMA.md`](SCHEMA.md) | use the measurements in your own three.js scene |

Bug reports are most useful with the printed output, the model's name, and the files in `assets/` named `spine.txt` and `checks/*.txt`. They
describe your clip, so look them over before you post them.

## Credits

[three.js](https://threejs.org) (MIT, bundled) · [MediaPipe](https://github.com/google-ai-edge/mediapipe) ·
[Depth Anything V2 Small](https://github.com/DepthAnything/Depth-Anything-V2) (Apache-2.0) ·
[faster-whisper](https://github.com/SYSTRAN/faster-whisper) and OpenAI's Whisper
