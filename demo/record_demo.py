#!/usr/bin/env python3
"""Record demo/index.html to a GIF with headless Chromium.

The demo is a scripted HTML/CSS/JS recreation of the Toren TUI. Each frame is
rendered by seeking the page's deterministic timeline, captured over the Chrome
DevTools Protocol, and assembled into a palette-optimized GIF with ffmpeg.

Developer dependencies (not needed to run the CLI itself):
    python3 -m pip install websockets imageio-ffmpeg
    chromium (or chromium-browser / google-chrome) on PATH

Usage:
    python3 demo/record_demo.py
    python3 demo/record_demo.py --width 1080 --fps 20 --keep-frames
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

try:
    from websockets.sync.client import connect
except ImportError:  # pragma: no cover - friendly developer hint
    connect = None

try:
    import imageio_ffmpeg
except ImportError:  # pragma: no cover
    imageio_ffmpeg = None


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
VIEW_WIDTH = 1160
VIEW_HEIGHT = 760
POSTER_TIME_MS = 13500


def find_browser(explicit: str | None = None) -> str:
    candidates = [explicit] if explicit else []
    candidates += [
        os.environ.get("CHROMIUM"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        shutil.which("google-chrome"),
        shutil.which("google-chrome-stable"),
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/usr/bin/google-chrome",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise SystemExit(
        "No Chromium/Chrome binary found. Pass --browser /path/to/chrome or set CHROMIUM."
    )


def find_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    if imageio_ffmpeg is not None:
        return imageio_ffmpeg.get_ffmpeg_exe()
    raise SystemExit("ffmpeg not found. Install ffmpeg or `pip install imageio-ffmpeg`.")


class CDP:
    """Tiny Chrome DevTools Protocol client over a WebSocket."""

    def __init__(self, ws_url: str) -> None:
        try:
            self.ws = connect(
                ws_url, max_size=64 * 1024 * 1024, open_timeout=20, legacy=True
            )
        except TypeError:  # older websockets without the legacy switch
            self.ws = connect(ws_url, max_size=64 * 1024 * 1024, open_timeout=20)
        self._id = 0

    def call(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        msg_id = self._id
        self.ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
        while True:
            raw = self.ws.recv(timeout=60)
            msg = json.loads(raw)
            if msg.get("id") == msg_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} failed: {msg['error']}")
                return msg.get("result", {})

    def evaluate(self, expression: str, await_promise: bool = False):
        result = self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
            },
        )
        if "exceptionDetails" in result:
            raise RuntimeError(f"page error: {result['exceptionDetails']}")
        return result.get("result", {}).get("value")

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass


def wait_for_page(port: int, timeout: float = 20.0) -> str:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/json/list", timeout=2
            ) as resp:
                targets = json.load(resp)
            for target in targets:
                if target.get("type") == "page" and target.get("webSocketDebuggerUrl"):
                    return target["webSocketDebuggerUrl"]
        except Exception as exc:  # browser is still starting
            last_error = exc
        time.sleep(0.1)
    raise RuntimeError(f"Chromium DevTools endpoint did not appear: {last_error}")


def run_ffmpeg(ffmpeg: str, args: list[str]) -> None:
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed:\n{proc.stderr[-2000:]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--browser", default=None, help="path to Chromium/Chrome")
    parser.add_argument("--out", default=str(ROOT / "docs" / "demo.gif"))
    parser.add_argument("--poster", default=str(ROOT / "docs" / "demo-poster.png"))
    parser.add_argument("--fps", type=int, default=20)
    parser.add_argument("--width", type=int, default=1000, help="GIF output width in px")
    parser.add_argument("--colors", type=int, default=128, help="GIF palette size (<=256)")
    parser.add_argument("--poster-time", type=int, default=POSTER_TIME_MS)
    parser.add_argument("--keep-frames", action="store_true")
    parser.add_argument("--workdir", default=None, help="keep frames here (implies --keep-frames)")
    parser.add_argument("--html", default=str(HERE / "index.html"))
    args = parser.parse_args()

    if connect is None:
        raise SystemExit("Missing dependency: python3 -m pip install websockets")

    browser = find_browser(args.browser)
    ffmpeg = find_ffmpeg()
    out_path = Path(args.out).resolve()
    poster_path = Path(args.poster).resolve() if args.poster else None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if poster_path:
        poster_path.parent.mkdir(parents=True, exist_ok=True)

    if args.workdir:
        keep = True
        workdir = Path(args.workdir).resolve()
        shutil.rmtree(workdir, ignore_errors=True)
        workdir.mkdir(parents=True, exist_ok=True)
        temp_ctx = None
    elif args.keep_frames:
        keep = True
        temp_ctx = None
        workdir = Path(tempfile.mkdtemp(prefix="toren-demo-"))
    else:
        keep = False
        temp_ctx = tempfile.TemporaryDirectory(prefix="toren-demo-")
        workdir = Path(temp_ctx.name)

    frames_dir = workdir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    profile_dir = workdir / "chromium-profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    html_url = Path(args.html).resolve().as_uri() + "?record=1"

    flags = [
        browser,
        "--headless=new",
        "--no-sandbox",
        "--disable-setuid-sandbox",
        "--hide-scrollbars",
        "--remote-debugging-port=0",
        f"--user-data-dir={profile_dir}",
        f"--window-size={VIEW_WIDTH},{VIEW_HEIGHT}",
        "--force-device-scale-factor=1",
        "--force-color-profile=srgb",
        "--disable-dev-shm-usage",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-sync",
        "--mute-audio",
        "about:blank",
    ]
    proc = subprocess.Popen(flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cdp = None
    try:
        active_port = profile_dir / "DevToolsActivePort"
        deadline = time.monotonic() + 20
        while not active_port.exists() and time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"Chromium exited early with status {proc.returncode}")
            time.sleep(0.05)
        if not active_port.exists():
            raise RuntimeError("Timed out waiting for Chromium to start")
        port = int(active_port.read_text().splitlines()[0])

        ws_url = wait_for_page(port)
        cdp = CDP(ws_url)
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cdp.call(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": VIEW_WIDTH,
                "height": VIEW_HEIGHT,
                "deviceScaleFactor": 1,
                "mobile": False,
            },
        )
        cdp.call("Page.navigate", {"url": html_url})

        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            ready = cdp.evaluate("!!(window.__torenDemo && window.__torenDemo.ready)")
            if ready:
                break
            time.sleep(0.05)
        else:
            raise RuntimeError("Demo page never became ready")

        duration = float(cdp.evaluate("window.__torenDemo.duration"))
        fps = max(1, int(args.fps))
        interval = 1000.0 / fps
        frame_count = int(round(duration / interval))
        total_ms = frame_count * interval
        print(
            f"Recording {frame_count} frames · {fps} fps · {duration/1000:.2f}s "
            f"at {VIEW_WIDTH}x{VIEW_HEIGHT}…",
            flush=True,
        )

        started = time.monotonic()
        for idx in range(frame_count):
            ms = round(idx * interval, 2)
            cdp.evaluate(
                f"window.__torenDemo.seek({ms});"
                "new Promise(r => requestAnimationFrame(() => r(true)))",
                await_promise=True,
            )
            shot = cdp.call(
                "Page.captureScreenshot",
                {"format": "png", "fromSurface": True, "captureBeyondViewport": False},
            )
            (frames_dir / f"frame_{idx:04d}.png").write_bytes(
                base64.b64decode(shot["data"])
            )
            if idx and idx % 60 == 0:
                print(f"  captured {idx}/{frame_count}", flush=True)

        if poster_path:
            cdp.evaluate(
                f"window.__torenDemo.seek({args.poster_time});"
                "new Promise(r => requestAnimationFrame(() => r(true)))",
                await_promise=True,
            )
            shot = cdp.call(
                "Page.captureScreenshot",
                {"format": "png", "fromSurface": True, "captureBeyondViewport": False},
            )
            poster_path.write_bytes(base64.b64decode(shot["data"]))
            print(f"Poster  → {poster_path}")

        print(f"Captured in {time.monotonic() - started:.1f}s · encoding GIF…", flush=True)
        palette = workdir / "palette.png"
        width = max(320, int(args.width))
        colors = max(32, min(256, int(args.colors)))
        scale = f"scale={width}:-1:flags=lanczos"
        run_ffmpeg(
            ffmpeg,
            [
                "-framerate", str(fps),
                "-start_number", "0",
                "-i", str(frames_dir / "frame_%04d.png"),
                "-vf", f"fps={fps},{scale},palettegen=max_colors={colors}:stats_mode=full",
                "-frames:v", "1",
                str(palette),
            ],
        )
        run_ffmpeg(
            ffmpeg,
            [
                "-framerate", str(fps),
                "-start_number", "0",
                "-i", str(frames_dir / "frame_%04d.png"),
                "-i", str(palette),
                "-lavfi",
                f"fps={fps},{scale}[x];[x][1:v]paletteuse=dither=none:diff_mode=rectangle",
                "-loop", "0",
                str(out_path),
            ],
        )
        size_mb = out_path.stat().st_size / (1024 * 1024)
        print(f"GIF     → {out_path} ({size_mb:.2f} MB, ~{total_ms/1000:.2f}s)")
        if keep:
            print(f"Frames  → {frames_dir}")
        return 0
    finally:
        if cdp is not None:
            cdp.close()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
        if temp_ctx is not None:
            temp_ctx.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
