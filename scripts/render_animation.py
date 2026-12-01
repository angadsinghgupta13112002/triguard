"""Capture presentation/animation/attack_story.html frame by frame with headless Chrome.

    .venv/bin/python scripts/render_animation.py OUT_DIR [--fps 30] [--still 5,12,30]
        [--audio-json cues.json]

The page draws second t with render(t). This drives one headless Chrome over its DevTools pipe
(no extra packages), calls render(t) for each frame and saves frame_00000.jpg, ... into OUT_DIR.
With --still it saves only those seconds as PNGs, for checking. --audio-json saves the page's
soundtrack cues for scripts/make_soundtrack.py; scripts/frames_to_mp4.swift then encodes the
frames (and the soundtrack) to an H.264 MP4.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "presentation" / "animation" / "attack_story.html"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


class Chrome:
    """Headless Chrome spoken to over --remote-debugging-pipe (fd 3 in, fd 4 out)."""

    def __init__(self) -> None:
        to_chrome_r, self._w = os.pipe()
        self._r, from_chrome_w = os.pipe()

        def child() -> None:  # move both ends out of the way first, so neither clobbers the other
            hi_r, hi_w = os.dup(to_chrome_r), os.dup(from_chrome_w)
            os.dup2(hi_r, 3)
            os.dup2(hi_w, 4)
            os.set_inheritable(3, True)
            os.set_inheritable(4, True)

        self._profile = tempfile.mkdtemp()
        self.proc = subprocess.Popen(
            [CHROME, "--headless=new", "--remote-debugging-pipe", "--no-first-run",
             "--hide-scrollbars", "--disable-gpu", f"--user-data-dir={self._profile}",
             "about:blank"],
            close_fds=False, preexec_fn=child,  # keep the remapped fds 3 and 4 open
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(to_chrome_r)
        os.close(from_chrome_w)
        self._buf = b""
        self._id = 0
        self.session: str | None = None

    def send(self, method: str, params: dict | None = None, session: bool = True) -> dict:
        self._id += 1
        msg = {"id": self._id, "method": method, "params": params or {}}
        if session and self.session:
            msg["sessionId"] = self.session
        os.write(self._w, json.dumps(msg).encode() + b"\0")
        while True:
            while b"\0" not in self._buf:
                chunk = os.read(self._r, 1 << 20)
                if not chunk:
                    raise RuntimeError("Chrome closed the pipe")
                self._buf += chunk
            raw, self._buf = self._buf.split(b"\0", 1)
            reply = json.loads(raw)
            if reply.get("id") == self._id:
                if "error" in reply:
                    raise RuntimeError(f"{method}: {reply['error']}")
                return reply.get("result", {})

    def open(self, url: str, width: int, height: int) -> None:
        target = self.send("Target.createTarget", {"url": "about:blank"}, session=False)
        self.session = self.send("Target.attachToTarget",
                                 {"targetId": target["targetId"], "flatten": True},
                                 session=False)["sessionId"]
        self.send("Emulation.setDeviceMetricsOverride",
                  {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False})
        self.send("Page.enable")
        self.send("Page.navigate", {"url": url})
        for _ in range(100):
            ok = self.send("Runtime.evaluate",
                           {"expression": "typeof window.render === 'function'",
                            "returnByValue": True})
            if ok.get("result", {}).get("value"):
                return
            time.sleep(0.1)
        raise RuntimeError("the page never defined render()")

    def shot(self, t: float, fmt: str) -> bytes:
        self.send("Runtime.evaluate", {"expression": f"render({t:.5f})"})
        params = {"format": fmt}
        if fmt == "jpeg":
            params["quality"] = 94
        return base64.b64decode(self.send("Page.captureScreenshot", params)["data"])

    def close(self) -> None:
        self.proc.terminate()
        self.proc.wait(timeout=10)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", type=Path)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--still", default="", help="comma-separated seconds; PNGs only")
    p.add_argument("--audio-json", type=Path, help="also write the page's window.AUDIO cues here")
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    chrome = Chrome()
    try:
        chrome.open(PAGE.as_uri() + "?still=0", 1920, 1080)
        if args.audio_json:
            cues = chrome.send("Runtime.evaluate", {"expression": "JSON.stringify(window.AUDIO)",
                                                    "returnByValue": True})["result"]["value"]
            args.audio_json.write_text(cues)
        if args.still:
            for s in args.still.split(","):
                (args.out / f"still_{float(s):05.1f}.png").write_bytes(chrome.shot(float(s), "png"))
            return 0
        duration = chrome.send("Runtime.evaluate", {"expression": "window.DURATION",
                                                    "returnByValue": True})["result"]["value"]
        n = round(duration * args.fps)
        start = time.time()
        for i in range(n):
            (args.out / f"frame_{i:05d}.jpg").write_bytes(chrome.shot(i / args.fps, "jpeg"))
            if i % 150 == 0:
                print(f"frame {i}/{n} ({time.time() - start:.0f} s)", flush=True)
        print(f"{n} frames in {time.time() - start:.0f} s")
    finally:
        chrome.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
