"""Where every shot happens, found by looking at every shot, and what each place really holds.

This comes before the summary of the clip is trusted: a summary written after a quick look mixes places up, and whatever it
says is then built big and obvious where it does not belong."""

import re
from concurrent.futures import ThreadPoolExecutor

from .spine import parse

WHERE = """The tiles with a LETTER show the places of one film scene; a letter may have several tiles of the same place, seen from different sides. The tiles with a NUMBER are other
shots of the scene. Ignore the people. For each numbered tile: in which place is it? Look at walls, windows, floor and furniture, not at how light or
dark the tile is. The same room seen from another side, closer or further away is the same place. A close-up of a thing belongs to the place where that
thing stands. A room has several sides: a window, a wall with shelves and a door may all belong to it, so go by what the tiles have in common, such as the colour and
kind of the walls, wood and curtains. Say new only if the surroundings clearly belong to none of the lettered places, such as a staircase or a street.
Do not think at length. One line per numbered tile and nothing else:
TILE 1: A
TILE 2: new"""

FRONT = """These numbered tiles are shots of one film scene. {big}For each tile look at the lower part: is there a piece of furniture or scenery, seen clearly
with its own surface, that stands nearer to the camera than the main people and hides their legs, lap or chest? Such as furniture they sit behind, a
counter, a fence, a car door, an instrument they play. In most tiles there is none, and the people are simply cut off by the edge of the picture: that is
none. Clothes, arms, other people, chairs behind them and things a person lies in are none too. Answer at once, one line per tile and nothing else:
TILE 1: none
TILE 2: table, solid, top=0.7
TILE 3: fence, open, top=0.6
TILE 5: inside car, glass=0.1,0.2,0.9,0.6, paint=#d03020, stripe=none
{behind}Say inside if the main people sit in a car, truck or other vehicle and are seen from outside through its windscreen. glass is the windscreen: its left, top, right and
bottom edge in the tile, paint the colour of the bonnet, stripe the colour of a stripe along it. If the camera is in the vehicle with them, it is not inside but none.
top is how far down the tile its upper edge is, from 0 at the top to 1 at the bottom. Say open if people can be seen through or between its parts, as
with a fence, a bicycle, a drum kit or a music stand, and solid if not."""

TRUE = """{told}{heard}{hands}Somebody looked at a film clip in a hurry and wrote this summary for a crude toy-cartoon remake:

{first}

Now you see the clip properly: {pictures}
The number on a tile is the number of its shot; shots run in order of time. Things may be wrong in the summary: things put into a place where they are not, or
two places mixed into one, or somebody doing what another person does, or holding what another person holds. Compare every line with the tiles. Tell people apart by clothes and hair. Check each
time WHO it is, WHAT can really be seen, and in WHICH place. Keep the main idea if it is right, and correct what is not.
Do not think at length. Write the whole summary again in exactly this form, and end every MUST line with the place or places where it can be seen:
SPINE: one sentence
MUST: one visible thing | {example}
FREE: one thing that may be wrong without harm
WHO: name | how they look | what they do in the scene
Keep the same people with the same names in the same order: {names}. 3 to 5 MUST lines, most important first."""


def fronts(text, count, big=""):
    """{tile index: {"name", "top", "open"} or {"name", "behind"}} from the TILE lines about what stands before people."""
    found = {}
    for number, rest in re.findall(r"TILE\s*(\d+)[\s*]*:[\s*]*([^\n]+)", text):
        i, top = int(number) - 1, re.search(r"top\s*=\s*([\d.]*\d)", rest)
        name = re.sub(r"\W+$", "", rest.split(",")[0]).strip()[:40]
        if not 0 <= i < count or name.lower() == "none":
            continue
        if inside := re.match(r"\W*inside\s+(?:an?\s+|the\s+)?([\w -]+)", rest, re.I):
            glass = re.search(r"glass\s*=\W*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)", rest)
            edges = [min(1, float(v.strip(".") or 0)) for v in glass.groups()] if glass else [.1, .2, .9, .6]
            if edges[2] - edges[0] < .2 or edges[3] - edges[1] < .1:
                edges = [.1, .2, .9, .6]
            ink = {k: m.group(1) if (m := re.search(k + r"\s*=\s*(#[0-9a-fA-F]{6})\b", rest)) else None for k in ("paint", "stripe")}
            found[i] = {"name": inside.group(1).strip()[:40], "inside": True, "glass": edges, "top": edges[3], "open": False, "paint": ink["paint"] or "#8a96a0", "stripe": ink["stripe"]}
        elif big and name.lower() == "behind":
            found[i] = {"name": big, "behind": True}
        elif top and float(top.group(1)) < .97 and (re.search(r"\bopen\b", rest) or float(top.group(1)) >= .3):
            found[i] = {"name": name, "top": float(top.group(1)), "open": bool(re.search(r"\bopen\b", rest))}
    return found


def at_home(before, found):
    """A thing has a home: seen in most shots of one place and only now and then in another, it was a mistake there, like drums in the living room."""
    share = lambda name, group: sum(before.get(i, {}).get("name") == name for i in group) / len(group)
    lost = set()
    for name in {thing["name"] for thing in before.values()}:
        most = max(share(name, group) for group in found)
        lost |= {i for group in found if share(name, group) < min(.5, most) and most >= .5 for i in group if before.get(i, {}).get("name") == name}
    return {i: thing for i, thing in before.items() if i not in lost}


def assigned(text, count, letters):
    """The place letter of each numbered tile; "new" for none of them, None if there was no answer."""
    found = {int(n) - 1: who for n, who in re.findall(r"TILE\s*(\d+)[\s*]*:[\s*]*(new|[A-Z])\b", text)}
    return [found.get(i) if found.get(i) in [*letters, "new"] else None for i in range(count)]


def pages(items, size):
    return [items[i:i + size] for i in range(0, len(items), size)]


def settle(clip, shots, model, checks, aspect):
    """[{"set": "S1", "front": {...} or None}] for every shot, by looking at every shot."""
    from .movie import BACKDROPS, SAME, distinct, grab, groups, noted, say, sheet, tiny
    size = (320, round(320 / aspect / 2) * 2)
    views = [grab(clip, (s["start"] + s["end"]) / 2, checks / f"shot-{i}.jpg", size=size) for i, s in enumerate(shots)]
    stands = distinct([tiny(v) for v in views])
    shown = sorted(set(stands))
    text = noted(model, sheet([views[i] for i in shown], checks / "backdrops.jpg", 4), SAME.format(what="shots", same="can share one painted backdrop", hint=BACKDROPS),
                 checks / "backdrops.txt", "GROUP: " + ", ".join(str(n) for n in range(1, len(shown) + 1))) if len(shots) > 1 else "GROUP: 1"
    found = [[shown[i] for i in group] for group in groups(text, len(shown))]
    big = re.search(r"BIG THING[\s*]*:[\s*]*([^,;:\n—–(-]+)", text)
    big = big.group(1).strip(" *.")[:40] if big and "none" not in big.group(1).lower() else ""
    crew = lambda asks: list(ThreadPoolExecutor(max(1, int(getattr(model, "together", 1) or 1))).map(lambda a: noted(model, *a), asks))

    rest = [i for i in range(len(shots)) if i not in shown]
    if rest:   # the others are compared with the places, eight at a time: colours alone put a staircase into a bedroom
        say(f"  {len(shots)} shots; {len(found)} places in the {len(shown)} that differ most, now placing the other {len(rest)}")
        letters = [chr(65 + n) for n in range(len(found))][:12]
        sides = [[group[i] for i in sorted(set(distinct([tiny(views[i]) for i in group], 4)))] for group in found]   # each place from its different sides
        asks = []
        for n, part in enumerate(pages(rest, 8)):
            known = [(c, i) for c, group in zip(letters, sides) for i in group]
            board = sheet([views[i] for _, i in known] + [views[i] for i in part], checks / f"where-{n}.jpg", 5, [c for c, _ in known] + list(range(1, len(part) + 1)))
            asks.append((board, WHERE, checks / f"where-{n}.txt", ""))
        answers = [a for text, part in zip(crew(asks), pages(rest, 8)) for a in assigned(text, len(part), letters)]
        new, alike = [], {i: next(n for n, group in enumerate(found) if stands[i] in group) for i in rest}
        for i, answer in zip(rest, answers):
            if answer == "new":
                new.append(i)
            else:
                found[letters.index(answer) if answer else alike[i]].append(i)
        for part in pages(new, 12)[:1]:
            text = noted(model, sheet([views[i] for i in part], checks / "where-new.jpg", 4), SAME.format(what="shots", same="can share one painted backdrop", hint=BACKDROPS),
                         checks / "where-new.txt", "") if len(part) > 1 else "GROUP: 1"
            found += [[part[i] for i in group] for group in groups(text, len(part))]
        for i in new[12:]:
            found[alike[i]].append(i)
    ask = FRONT.format(big=f"The big thing the scene plays at is: {big}. " if big else "", behind=f"TILE 4: behind\nSay behind if the {big} can be seen in the tile, but beside or behind the people.\n" if big else "")
    parts = pages(list(range(len(shots))), 12)
    before = {}
    if len(shots) > 1:
        asks = [(sheet([views[i] for i in part], checks / f"front-{n}.jpg", 4), ask, checks / f"front-{n}.txt", "") for n, part in enumerate(parts)]
        for part, text in zip(parts, crew(asks)):
            before.update({part[i]: thing for i, thing in fronts(text, len(part), big).items()})
    sits = lambda i: bool(before.get(i, {}).get("inside"))   # the vehicle people sit in stands before them, so its place is what lies around it: never one with a shot where it stands about
    found = [part for group in found for part in ([i for i in group if sits(i)], [i for i in group if not sits(i)]) if part]
    before = at_home(before, found)
    placed = [{"set": "S1", "front": None} for _ in shots]
    for n, group in enumerate(found, 1):
        for i in group:
            placed[i] = {"set": f"S{n}", "front": before.get(i)}
        say(f"  place S{n}: shot {', '.join(str(i + 1) for i in sorted(group))}")
    for name in dict.fromkeys(thing["name"] for thing in before.values()):
        at = lambda behind: ", ".join(str(i + 1) for i, thing in sorted(before.items()) if thing["name"] == name and bool(thing.get("behind")) == behind)
        say(f"  {name}: " + "; ".join(filter(None, [f"in front of the people in shot {at(False)}" if at(False) else "", f"behind them in shot {at(True)}" if at(True) else ""])))
    return placed


def corrected(clip, shots, placed, spine, first, model, notes, checks, aspect, told="", heard="", hands=""):
    """The summary compared with the shots, place by place. People keep their names and letters. Falls back to the first one."""
    from .movie import noted, say, sheet
    names, boards = list(dict.fromkeys(p["set"] for p in placed)), []
    names.sort(key=lambda s: int(s[1:]))
    most = {s: sorted((i for i, p in enumerate(placed) if p["set"] == s), key=lambda i: shots[i]["start"] - shots[i]["end"]) for s in names}
    names = sorted(names, key=lambda s: -sum(shots[i]["end"] - shots[i]["start"] for i in most[s]))[:4]
    for s in names:
        some = sorted(most[s][:12])   # the longest shots of the place, in order of time
        boards.append(sheet([checks / f"scene-{i}.jpg" for i in some], checks / f"place-{s}.jpg", 3, [i + 1 for i in some]))
    text = noted(model, boards, TRUE.format(told=told, heard=heard, hands=hands, first=first.strip(), example=names[0], names=", ".join(name for name, _, _ in spine["cast"]) or "nobody",
                 pictures="; ".join(f"picture {n} is place {s}" for n, s in enumerate(names, 1)) + "."), checks / "spine-true.txt", "")
    better = parse(text)
    if not better["spine"] or not better["must"]:
        return spine
    looks = {name.lower(): (look, doing) for name, look, doing in better["cast"]}
    cast = [[name, looks.get(name.lower(), (look, doing))[0] or look, looks.get(name.lower(), (look, doing))[1] or doing] for name, look, doing in spine["cast"]]
    better = {**better, "cast": cast, "free": better["free"] or spine["free"]}
    known = {p["set"] for p in placed}
    better["where"] = [[s for s in where if s in known] for where in better["where"]]
    (notes / "spine-first.txt").write_text(first)
    (notes / "spine.txt").write_text("\n".join([f"SPINE: {better['spine']}", *(f"MUST: {m}" + (f" | {', '.join(w)}" if w else "") for m, w in zip(better["must"], better["where"])),
                                                *(f"FREE: {f}" for f in better["free"]), *("WHO: " + " | ".join(c) for c in cast)]) + "\n")
    if better["spine"] != spine["spine"]:
        say(f"  compared with every place, the idea is: {better['spine']}")
    for m, w in zip(better["must"], better["where"]):
        say(f"  must be seen{' in ' + ', '.join(w) if w else ''}: {m}")
    return better
