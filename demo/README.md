# Toren demo

This folder is a **scripted HTML/CSS/JS recreation** of the Toren TUI, used to
produce the GIF in the root README. It is not the CLI and makes no API calls.

![Demo poster](../docs/demo-poster.png)

## Files

| File | Purpose |
| --- | --- |
| `index.html` | Static shell: stage, window chrome, top bar, welcome screen, transcript, composer, overlay |
| `styles.css` | Amber-on-dark TUI styling, layout, approval modal, markdown blocks |
| `app.js` | Deterministic timeline renderer; no animations depend on wall-clock CSS/timers |
| `record_demo.py` | Headless Chromium + CDP frame capture and ffmpeg GIF encoding |

## Preview locally

Open `index.html` in a browser, or serve it:

```bash
python3 -m http.server 8000 --directory demo
# http://127.0.0.1:8000/
```

Controls: `space` pauses/resumes, `R` replays. While recording, the page
disables autoplay and waits for `window.__torenDemo.seek(ms)`.

## Re-record the GIF

Developer dependencies only (not needed to run Toren):

```bash
python3 -m pip install websockets imageio-ffmpeg
# Chromium or Chrome must be installed; set CHROMIUM or pass --browser
python3 demo/record_demo.py
```

Outputs: `docs/demo.gif` (default 1000×655, 20 fps, 128 colors, ~4.2 MB) and
`docs/demo-poster.png`. Intermediate PNG frames are removed unless
`--workdir`/`--keep-frames` is passed.

## Editing the timeline

All content and timings live near the top of `app.js`:

- `CFG` — model, cwd, session id/title, prompt, reasoning, final markdown answer.
- `TL` — timeline marks in milliseconds (typing, send, thinking, tools,
  approvals, answer streaming, fade out, total loop length).
- `TOOLS` — tool cards (`read`, `edit`, `shell`) with labels, details, approval
  windows, results, and output lines.

`render(t)` is a pure function of `t`, so changing `TL` or copy is enough to
retime the demo. Keep the visible text honest: the titlebar always says
`scripted demo · no API calls`.
