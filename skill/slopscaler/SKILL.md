---
name: slopscaler
description: Turn a film or video clip into a silly 3D toy-cartoon remake with its original sound, using the slopscaler command. Use when somebody hands over a clip and asks for a slopscaled, toy, cartoon or meme version, or wants changes to one already made.
---

# slopscaler

You run the command and talk to the owner. The command does the looking, designing and rendering; do not write scenes yourself.

`SLOP` below is the folder slopscaler was cloned into. Find it once (`ls -d ~/slopscaler ~/*/slopscaler`), or ask.

1. **First time only:** `SLOP/bin/slopscaler check`. If something is WRONG, say what, and run `SLOP/bin/slopscaler setup --url ... --model ...`.
2. **Ask for a description. This is required;** the command refuses to start without `--about`. Ask the owner, unless they already said it: who is
   who (by clothes), what happens in which order, who holds what (a sword, a gun, a cup), and what joke or threat must come across. One to three
   sentences. Wait for the answer. Do not make it up yourself; you may offer a guess for them to correct.
3. **Plan:** `SLOP/bin/slopscaler CLIP --about "THEIR WORDS" --plan`. Tell them the idea and the cast it found. If they correct it, run it again with
   `--resume --plan --about "BETTER WORDS"`.
4. **Make it:** `SLOP/bin/slopscaler CLIP --resume`. It takes 20 to 50 minutes on a small machine, so run it in the background and look at the output
   now and then. If it stops, run the same line again; finished pieces are kept.
5. **Hand over** `SLOP/projects/CLIPNAME/final/`: `CLIPNAME-remake.mp4`, or `side-by-side.mp4` to compare, or `four-panes.mp4` to see the tracking.
   Mistakes are part of the charm. Ask whether the idea comes across.
6. **Changes:** `SLOP/bin/slopscaler CLIP --change "THEIR WORDS"`, one call for all wishes. `--undo` goes back one version. Wishes about action work too: the remake is a moving
   cartoon, and people can run, jump, be lifted, hug, hit, fall, sit or lie. Pass on what the owner wants to see happen, in their words.
   Afterwards read the output: `cannot do` or `NOTHING WAS CHANGED` means just that. Say it plainly and do not make up a reason.

7. **Arms look stiff or wrong** (drumming, dancing, big gestures): `SLOP/bin/slopscaler CLIP --bodies` gives a finished remake the real arms from the film. It needs no
   answers from the model and takes about as long as the rendering. `--undo` takes it back.

Run one clip at a time. Do not post a result anywhere unless the owner asks.
