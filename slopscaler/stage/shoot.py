"""Runs beside the model: test one design module, or render frames of the movie with several browsers at once.
  shoot.py part cast/A out.png          -> prints {"ok":..., "faults":[...]}
  shoot.py movie WIDTH HEIGHT FPS WORKERS -> movie.mp4 (with sound.m4a if present)
  shoot.py stills WIDTH HEIGHT T1,T2,...  -> still-0.jpg ..."""
import base64, json, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import _chrome as C


class Page:
    def __init__(self, port, path, width, height):
        self.tmp = tempfile.mkdtemp(prefix="stage-"); self.chrome, ws = C.launch_chrome(C.find_chrome(), self.tmp); self.cdp = C.CDP(ws)
        t = self.cdp.send("Target.createTarget", {"url": "about:blank"})
        self.s = self.cdp.send("Target.attachToTarget", {"targetId": t["targetId"], "flatten": True})["sessionId"]
        for d in ("Page", "Runtime"): self.cdp.send(d + ".enable", {}, self.s)
        self.cdp.send("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False}, self.s)
        self.cdp.send("Page.navigate", {"url": f"http://127.0.0.1:{port}/{path}"}, self.s)

    def ev(self, code): return C.evaluate(self.cdp, self.s, code)

    def wait(self, code, seconds=90):
        end = time.time() + seconds
        while time.time() < end:
            value = self.ev(code)
            if value: return value
            time.sleep(.3)
        return None

    def shot(self, path):
        r = self.cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 95}, self.s); Path(path).write_bytes(base64.b64decode(r["data"]))

    def close(self): self.cdp.close(); C.kill_chrome(self.chrome); shutil.rmtree(self.tmp, ignore_errors=True)


server = C.start_server("."); port = server.server_address[1]; mode = sys.argv[1]
if mode == "part":
    page = Page(port, f"index.html?part={sys.argv[2]}", 960, 540)
    try:
        # a syntax error in the module arrives as a failed import, so it is reported like any other fault
        result = page.wait("window.__result ? JSON.stringify(window.__result) : ''", 45)
        print(result or json.dumps({"ok": False, "faults": ["the page never finished: is there an endless loop?"]}))
        if result: page.shot(sys.argv[3])
    finally: page.close()
else:
    width, height = int(sys.argv[2]), int(sys.argv[3])

    def load():
        page = Page(port, "index.html?still=1", width, height)
        state = page.wait("window.__error || (window.__loop ? 'ok ' + JSON.stringify(window.__loop) : '')", 180) or "timed out"
        if not state.startswith("ok "): page.close(); raise SystemExit("the movie page failed: " + state)
        return page, json.loads(state[3:])

    if mode == "stills":
        page, info = load(); print(json.dumps(info))
        for i, t in enumerate(sys.argv[4].split(",")): page.ev(f"(window.__loop.seek({t}), true)"); page.shot(f"still-{i}.jpg")
        page.close()
    else:
        fps, workers = float(sys.argv[4]), int(sys.argv[5]); frames = Path(tempfile.mkdtemp(prefix="frames-")); counts = {}

        def work(k):
            page, info = load(); n = round(info["duration"] * fps); counts["n"] = n
            try:
                for i in range(k, n, workers): page.ev(f"(window.__loop.seek({i / fps:.5f}), true)"); page.shot(frames / f"{i:05d}.jpg")
            finally: page.close()
            return info
        with ThreadPoolExecutor(workers) as pool: info = list(pool.map(work, range(workers)))[0]
        sound = ["-i", "sound.m4a", "-c:a", "aac", "-shortest"] if Path("sound.m4a").exists() else []
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(fps), "-i", str(frames / "%05d.jpg"), *sound,
                        "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "movie.mp4"], check=True)
        shutil.rmtree(frames); print(json.dumps({"frames": counts["n"], **info}))
server.shutdown()
