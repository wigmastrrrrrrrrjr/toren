<div align="center">

# Toren CLI

**A terminal coding agent with a full-screen TUI, 20 built-in tools, persistent sessions, and a local Puter bridge.**

[![License: MIT](https://img.shields.io/badge/license-MIT-ffd166.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-ffd166.svg)](https://www.python.org/)
[![Node 18+ for proxy](https://img.shields.io/badge/node-18%2B%20for%20proxy-8bd88b.svg)](https://nodejs.org/)

[Quick start](#quick-start) · [Demo](#demo) · [Commands](#slash-commands) · [Tools](#tool-library) · [Roadmap](#roadmap)

</div>

![Toren CLI demo](docs/demo.gif)

> **About this demo**
> The animation above is a **scripted HTML/CSS/JS recreation** of the Toren TUI
> (`demo/index.html`, `demo/styles.css`, `demo/app.js`), rendered frame-by-frame
> in headless Chromium and exported as a GIF. It is an example only: **no model
> is called, no network requests are made, and no Puter credits are spent.**
> The `~/projects/aurora` session and its files are fictional. Open
> `demo/index.html` in a browser to play it live (`space` pauses, `R` replays).

---

## Features

- **Tessera TUI** — a dependency-free full-screen terminal engine with an
  alternate screen, diff renderer, mouse support, modal overlays, and pickers.
  Grey block-`T` wordmark, amber accents, and a composer pinned to the bottom.
- **Thinking you can read or fold away** — while the model reasons, the top bar
  shows `thinking: <short preview>` and the reasoning block shimmers as words
  arrive. When the turn moves on, the block collapses to a single summary line;
  `ctrl+t` toggles the details. Plain mode mirrors this with `thinking:` labels.
- **20 built-in tools** — files, search, shell, git, HTTP, SQLite, and a task
  plan, with approval prompts before shell commands, writes, edits, deletes,
  moves, directory creation, and network fetches.
- **Inline tool tokens** — models without native tool calling can emit
  `<|short|>{...}` calls. Raw token text stays hidden and the UI shows
  `preparing <label>..` while arguments stream in.
- **Persistent sessions** — JSON transcripts under `~/.config/toren/sessions`,
  auto-titled from the first prompt, resumable with `--continue`, `--resume`, or
  `/sessions` and `/resume`.
- **Context tracking & compaction** — a live context meter plus automatic
  summarised compaction when usage crosses a configurable threshold, and manual
  `/compact [focus]`.
- **Local Puter bridge** — `puter-proxy` speaks the OpenAI Chat Completions and
  Responses APIs locally. Toren auto-starts it when it is down, or you can point
  `--proxy` at any OpenAI Responses-compatible endpoint.
- **Small footprint** — the CLI is a single Python 3 script plus the TUI engine
  and uses **only the standard library**. Node.js is needed only for the
  optional bundled proxy. `python3 toren` and a `puter -> toren` symlink both
  work.
- **Plain-mode fallback** — when output is not a TTY, or `TOREN_PLAIN=1` is set,
  Toren falls back to a line-based prompt.

## Demo

- **Watch:** [`docs/demo.gif`](docs/demo.gif) — scripted recreation, 20 fps.
- **Poster:** [`docs/demo-poster.png`](docs/demo-poster.png).
- **Interact:** open [`demo/index.html`](demo/index.html) in any modern browser.
  It is fully local and offline; no fonts, scripts, or API calls are fetched.

![Toren CLI demo poster](docs/demo-poster.png)

The demo covers the main Toren flow: typing a prompt, a streaming reasoning
block that collapses, `read` / `edit` / `shell` tool cards, approval modals,
and a streaming markdown answer with the idle session title in the top bar.

To regenerate the GIF after editing the demo, see [Demo development](#demo-development).

## Requirements

| Component | Requirement |
| --- | --- |
| Toren CLI + TUI | Python **3.10+**, Linux, macOS, or WSL (uses `termios` / `select`) |
| Bundled proxy | Node.js **18+** (uses built-in `fetch`), or any OpenAI Responses-compatible endpoint |
| Demo recorder (optional) | Chromium/Chrome, `websockets`, `imageio-ffmpeg` (or `ffmpeg` on `PATH`) |

No Python packages are required to run Toren.

## Quick start

```bash
git clone https://github.com/wigmastrrrrrrrrjr/toren.git
cd toren
./install.sh            # installs runtime files into ~/.local/bin
toren
```

You can also run it straight from the checkout without installing:

```bash
./toren
# or: python3 toren
```

`install.sh` copies `toren`, `toren_app.py`, `puter-proxy`, `tessera/`, and
`toren_tui/` into `~/.local/bin` (override with `TOREN_BIN_DIR`). Run
`./install.sh --puter-alias` to also maintain a `puter -> toren` symlink.

### 1. Add a Puter token

This repository contains **no API keys**. The bundled proxy reads your token at
runtime from the first non-empty source below:

1. `PUTER_TOKEN` environment variable
2. `PUTER_AUTH_TOKEN` environment variable
3. `~/.config/puter/token` (recommended — outside the repo, `chmod 600`)

Use a token from your own Puter account:

```bash
mkdir -p ~/.config/puter
read -rsp "Puter token: " TOREN_TOKEN; echo
printf '%s\n' "$TOREN_TOKEN" > ~/.config/puter/token
chmod 600 ~/.config/puter/token
unset TOREN_TOKEN
```

Or pass it through the environment for one session:

```bash
export PUTER_TOKEN="..."
toren
```

Never commit tokens, `.env` files, or `~/.config` contents. They are excluded by
`.gitignore`.

### 2. Start Toren

```bash
toren
```

On startup Toren asks the proxy URL for its model list
(`GET /v1/models`). If nothing answers and the URL is local, Toren launches
`puter-proxy` in the background on `127.0.0.1:8788`, logs to
`/tmp/puter-proxy.log`, and waits for it to become ready. Start the proxy
yourself if you prefer:

```bash
puter-proxy
# or: node puter-proxy
```

Use a different endpoint with `--proxy` or `PUTER_PROXY_URL`:

```bash
toren --proxy https://my-responses-endpoint.example/v1
```

## CLI usage

```text
usage: toren [-h] [-m MODEL] [-C DIR] [-y] [--proxy PROXY]
             [--context-limit CONTEXT_LIMIT] [-c] [--resume SESSION]
```

| Flag | Description |
| --- | --- |
| `-m, --model NAME` | Model id from the proxy's `/v1/models` list (default: config `model`, else `deepseek-v4.1-flash-1017`). |
| `-C, --dir DIR` | Working directory for tools and the TUI (default: current directory). |
| `-y, --yes` | Auto-approve tool actions for this run. Skips every approval gate — use with care. |
| `--proxy URL` | Proxy base URL. Overrides `PUTER_PROXY_URL` and config `proxy`. |
| `--context-limit N` | Context window in tokens (default: `393216`, or `PUTER_CONTEXT_LIMIT`). |
| `-c, --continue` | Resume the most recent saved session. |
| `--resume SESSION` | Resume a session by id or title. |
| `-h, --help` | Show help and exit. |

## The TUI

When stdin and stdout are a TTY (and `TOREN_PLAIN` is not `1`), Toren opens the
Tessera TUI. The top bar shows `◆ toren`, the live turn status, the model, and a
context meter. The transcript scrolls above a bottom-pinned composer.

### Keybindings

| Key | Action |
| --- | --- |
| `enter` | Send message / run command |
| `ctrl+j` or `alt+enter` | Insert a new line |
| `esc` | Cancel the current turn |
| `ctrl+c` | Cancel turn → clear input → quit |
| `ctrl+t` | Toggle thinking details |
| `ctrl+o` | Toggle the latest tool output |
| `ctrl+l` | Force a full redraw |
| `ctrl+a` / `ctrl+e` | Move to line start / end |
| `ctrl+u` / `ctrl+k` | Delete to line start / end |
| `ctrl+w` | Delete previous word |
| `alt+←` / `alt+→` | Move by word |
| `pgup` / `pgdn` | Scroll transcript by page |
| `shift+home` / `shift+end` | Jump to top / bottom |
| Mouse wheel / click | Scroll transcript / toggle blocks |
| `tab` | Complete the highlighted command |

**Approval modal:** `↑↓` move, `enter` choose, `y` allow once, `a` allow always
for the session, `n` deny, `esc` deny. Write and edit approvals show the target
path (or command for `shell`); `shell` runs through `bash -lc` with a timeout.

**Session picker:** type to filter, `↑↓` select, `enter` resume, `ctrl+d`
delete, `ctrl+n` new session, `esc` close. The model picker works the same way
without delete/new.

### Thinking display

While the model reasons, the top bar reads `thinking: <preview>` (prefixes like
"the user wants me to" are trimmed) and the expanded thinking block reveals
words with a brief shimmer. Once the turn moves to tools or the answer, the
block folds to one line such as:

```text
▸ thinking: add timeouts and retry to fetch_json  ·  1.6s  ·  2 lines
```

Press `ctrl+t` to expand or collapse it again. With `TOREN_PLAIN=1` or a
non-TTY stdout, the plain loop prints `thinking: <preview>` / reasoning labels
instead of the full-screen UI.

## Slash commands

Type these in the composer (or at the plain prompt). `tab` completes commands.

| Command | Description |
| --- | --- |
| `/help` | Show commands and keybindings |
| `/sessions` | Browse and resume saved sessions (searchable picker in TUI) |
| `/resume [id\|title]` | Resume a session by id or title; without arguments opens the picker in TUI / lists sessions in plain mode |
| `/new [title]` | Start a fresh session, optionally titled |
| `/rename <title>` | Rename the current session |
| `/delete [id]` | Delete a saved session (without id: picker in TUI, usage hint in plain mode) |
| `/model [name]` | Switch model; without arguments opens the picker in TUI / lists models in plain mode |
| `/compact [focus]` | Summarise older context, optionally focusing the summary |
| `/context` | Show estimated tokens, percent left, and compaction count |
| `/thinking [on\|off]` | Toggle or set thinking-detail visibility |
| `/clear` | Clear the transcript and start fresh |
| `/yes` | Auto-approve tools for the rest of this session |
| `/exit` | Quit (`/quit` is an alias) |

## Tool library

Toren exposes 20 tools to the model. Approval-gated tools ask before running
unless `-y`, `/yes`, or "Allow always" was used.

| Tool | UI label | Approval | What it does |
| --- | --- | --- | --- |
| `shell` | `shell` | **Yes** | Run a command with `bash -lc`; returns stdout, stderr, and exit code. Default timeout 180s (max 600s). |
| `read_file` | `read` | No | Read a text file, optionally a numbered line slice. |
| `write_file` | `write` | **Yes** | Create or overwrite a file (creating parent directories), or append. |
| `edit_file` | `edit` | **Yes** | Replace an exact string once (or all occurrences with `replace_all`). |
| `multi_edit` | `multi-edit` | **Yes** | Apply several exact replacements to one file atomically. |
| `delete_path` | `delete` | **Yes** | Delete a file, symlink, or directory (`recursive` needed for non-empty directories). |
| `move_path` | `move` | **Yes** | Move or rename a file or directory, creating destination parents. |
| `make_dir` | `mkdir` | **Yes** | Create a directory and missing parents. |
| `list_dir` | `list` | No | List directory entries, optionally hidden or verbose (sizes/dates). |
| `tree` | `tree` | No | Recursive directory tree, skipping heavy folders by default. |
| `glob` | `glob` | No | Find files matching a glob such as `**/*.py`. |
| `grep` | `grep` | No | Regex search returning `path:line: text`, with an optional include glob. |
| `file_info` | `info` | No | Type, size, timestamps, permissions, line count, and SHA-256. |
| `diff_files` | `diff` | No | Unified diff between two text files. |
| `git_status` | `git status` | No | Short working-tree status with branch. |
| `git_diff` | `git diff` | No | Unstaged/staged diff, filtered by path or compared to a ref. |
| `git_log` | `git log` | No | Recent commits with hash, date, author, and subject. |
| `fetch_url` | `fetch` | **Yes** | HTTP(S) request returning status, content type, and body text. |
| `todo_write` | `plan` | No | Create or replace the task plan (`pending`, `in_progress`, `completed`). |
| `sqlite_query` | `sqlite` | No | Run a read-only SQL query against a SQLite database file. |

### Inline tool tokens

Native function calling is preferred when the endpoint supports it. Toren's
stream parser also recognizes inline tool calls, which is useful for models or
proxies without native tool calling:

```text
<|write|>{"path": "hello.py", "content": "print('hi')\n"}<|/write|>
```

- Short names (`write`, `read`, `edit`, `shell`, `grep`, `fetch`, `plan`,
  `sqlite`, …) and canonical names are both accepted; dashes and spaces are
  normalised.
- The closing `<|/name|>` token is optional. JSON may be fenced or followed by
  other text; the parser waits until the arguments are complete.
- Raw token text is hidden from the transcript. While the arguments stream, the
  UI shows `preparing <label>..` (for example `preparing edit..`) and then runs
  the tool with the normal approval rules.

## Sessions, context, and configuration

Sessions are saved as JSON in `~/.config/toren/sessions/<id>.json` (override the
directory with `TOREN_SESSIONS_DIR`). Each file stores the session id, title,
timestamps, model, working directory, and full history. The first prompt names
the session unless you set a title with `/new` or `/rename`.

Toren estimates context usage from the payload sent to the model. At 75% used
(configurable), it summarises older history into a compact handoff, keeps the
most recent ~20%, and continues. `/context` shows the current estimate and
compaction count; `/compact [focus]` triggers it manually.

### Config file

Optional. Path: `$TOREN_CONFIG` or `~/.config/toren/config.json` (not
`~/.config/puter/config.json`).

```json
{
  "model": "deepseek-v4.1-flash-1017",
  "proxy": "http://127.0.0.1:8788/v1",
  "context_limit": 393216,
  "compact_at": 0.75,
  "compact_keep": 0.2
}
```

Where both apply, precedence is CLI flag → environment variable → config file
→ default (for example, `--proxy` → `PUTER_PROXY_URL` → `proxy` → built-in
default).

### Environment variables

| Variable | Used by | Default / purpose |
| --- | --- | --- |
| `PUTER_TOKEN`, `PUTER_AUTH_TOKEN` | `puter-proxy` | Puter token; falls back to `~/.config/puter/token` |
| `PUTER_PROXY_PORT` | `puter-proxy` | `8788`; binds `127.0.0.1` only |
| `PUTER_PROXY_URL` | `toren` | `http://127.0.0.1:8788/v1` |
| `PUTER_PROXY_BIN` | `toren` | Explicit `puter-proxy` path for auto-start |
| `PUTER_PROXY_LOG` | `toren` | `/tmp/puter-proxy.log` |
| `PUTER_CONTEXT_LIMIT` | `toren` | `393216` context window |
| `PUTER_COMPACT_AT` | `toren` | `0.75` fraction used before auto-compaction |
| `PUTER_COMPACT_KEEP` | `toren` | `0.2` most-recent fraction kept after compaction |
| `TOREN_CONFIG` | `toren` | Override config path |
| `TOREN_SESSIONS_DIR` | `toren` | Override sessions directory |
| `TOREN_PLAIN` | `toren` | Set to `1` to force plain mode |
| `CHROMIUM` | `demo/record_demo.py` | Chromium/Chrome binary for the recorder |

## Proxy and models

`puter-proxy` is a standalone Node.js daemon that bridges Puter's driver API to
OpenAI-compatible endpoints on `http://127.0.0.1:8788`:

| Endpoint | Purpose |
| --- | --- |
| `GET /health` (or `/healthz`) | Liveness, model ids, and whether a token is configured (never the token itself) |
| `GET /v1/models` (or `/models`) | OpenAI-style model list |
| `POST /v1/chat/completions` | OpenAI Chat Completions, streaming or not |
| `POST /v1/responses` | OpenAI Responses API, streaming or not (used by Toren) |

Bundled models:

| Model id | Upstream |
| --- | --- |
| `deepseek-flash` | DeepSeek V4.1 Flash (Puter) |
| `deepseek-v4-pro` | DeepSeek V4 Pro (Puter) |
| `deepseek-v4.1-flash` | DeepSeek V4.1 Flash (OpenRouter via Puter) |
| `deepseek-v4.1-flash-1017` | DeepSeek V4.1 Flash 1017 (OpenRouter via Puter) — default |
| `deepseek-v4-pro-0813` | DeepSeek V4 Pro 0813 (OpenRouter via Puter) |
| `deepseek-v3.2` | DeepSeek V3.2 (OpenRouter via Puter) |

Model availability depends on your Puter account. The proxy retries transient
429/5xx upstream responses with backoff and keeps the token in memory only for
the request. It refuses non-loopback bindings; if you need remote access, put
your own authenticated reverse proxy in front of it.

Toren does not require this particular proxy: `--proxy` can point at any
endpoint that implements `GET /models` and `POST /v1/responses` with SSE
streaming.

## Architecture

```text
.
├── toren                 # CLI entry point, tools, sessions, parser, compaction, proxy bootstrap
├── toren_app.py          # full-screen Tessera TUI application
├── tessera/              # dependency-free terminal UI engine
│   ├── style.py          # immutable SGR styles
│   ├── text.py           # Unicode cell widths, wrapping, truncation
│   ├── screen.py         # cell grid, primitives, diff renderer
│   ├── input.py          # raw key/mouse/paste decoding
│   └── terminal.py       # terminal lifecycle and event loop
├── toren_tui/            # backwards-compatibility shim for old tessera imports
├── puter-proxy           # local Node bridge (Puter → OpenAI Chat Completions + Responses)
├── demo/                 # scripted HTML/CSS/JS recreation + headless GIF recorder
├── docs/                 # recorded demo.gif and demo-poster.png
├── install.sh            # local installer
├── Makefile              # check, demo, and preview shortcuts
└── SECURITY.md, LICENSE
```

The CLI core (`toren`) has no third-party Python dependencies. `toren_app.py`
builds on `tessera`; both are imported from the same directory as the `toren`
script, so direct execution from the checkout works.

## Security and privacy

- **No secrets in the repository.** Tokens are read from the environment or
  `~/.config/puter/token` at runtime. The demo is offline and makes no API
  calls. `.gitignore` excludes token files, `.env*`, local configs, sessions,
  and caches.
- **Your sessions may contain sensitive data.** Session JSON includes prompts,
  model responses, and tool output (including file contents and command
  output). Keep `~/.config/toren` private; consider `chmod 700
  ~/.config/toren/sessions`.
- **Approval gates are a safety net, not a sandbox.** `shell` runs with your
  user's privileges. `-y`, `/yes`, and "Allow always" bypass confirmations;
  review commands before approving. `fetch_url` can reach any URL the model
  asks for, so avoid untrusted endpoints and review what you expose.
- **Localhost proxy.** `puter-proxy` listens on `127.0.0.1` only and does not
  log tokens. Do not expose it to a network without adding authentication.
- **Reporting vulnerabilities.** Please follow [`SECURITY.md`](SECURITY.md) and
  do not open public issues with live secrets.

## Roadmap

Toren is an early-stage project. This is the planned direction, not a promise of
dates or scope — feedback and pull requests are welcome.

### Near term

- [ ] **Diff previews in edit approvals** — render a colored unified diff (and
      new-file preview for writes) inside approval cards before you allow them.
- [ ] **Transcript search and copy** — `/search` or `ctrl+f` over the current
      transcript, plus copy/yank shortcuts for blocks and tool output.
- [ ] **Richer tool cards** — elapsed timers, exit/status badges, better output
      clipping, and expand-to-full-output for shell and search results.
- [ ] **Composer polish** — paste chips for large pastes, `@file` path
      completion, persistent input history (`↑`/`↓`), and edit-in-editor.
- [ ] **Context and phase chips** — top-bar phase indicator (thinking / tools /
      writing) and a `/context` breakdown by system, user, assistant, tools.
- [ ] **Session and model picker upgrades** — show model, message count,
      tokens, last-used time, and working directory while browsing.
- [ ] **Themes and accessibility** — selectable palettes (including light/high
      contrast terminals) and reduced-motion shimmer.
- [ ] **Headless / JSON mode** — non-interactive output for scripts, CI, and
      editor integrations.

### Later

- [ ] **MCP client support** — connect stdio and HTTP MCP servers and expose
      their tools alongside the built-in 20.
- [ ] **Subagents and delegation** — isolated child transcripts for parallel
      exploration with summary handoff back to the main session.
- [ ] **Hooks and custom commands** — user-defined pre/post-tool hooks and
      project-local slash commands.
- [ ] **Configurable checkpoints** — snapshot edited files before a turn and
      restore them with `/undo`.
- [ ] **Broader platform support** — better Windows terminal support and
      packaging (Homebrew, standalone bundles).
- [ ] **Expanded test suite and CI** — integration tests against a mock
      Responses endpoint, parser fuzzing, and TUI snapshot tests.

## Demo development

The demo is a deterministic timeline: `demo/app.js` exposes
`window.__torenDemo.seek(ms)`, so the recorder can render any frame without
wall-clock timing. No network is used; the page loads only local files and the
system's `DejaVu Sans Mono` fallback stack.

```bash
python3 -m pip install websockets imageio-ffmpeg
# Chromium (or Chrome) must be on PATH, or pass --browser /path/to/chrome
python3 demo/record_demo.py
```

This writes `docs/demo.gif` (1000px wide, 20 fps, 128-color palette) and
`docs/demo-poster.png`. Useful flags:

```text
--fps 24 --width 1040 --colors 192   # smoother/larger output
--workdir /tmp/toren-demo            # keep rendered PNG frames
--poster-time 13500                  # poster timestamp in ms
--browser /usr/bin/chromium          # explicit browser binary
```

`make demo` wraps the default recording command; `make check` runs syntax
checks for Python, the proxy, and the demo script. To preview without
recording, serve the folder or open `demo/index.html` directly:

```bash
python3 -m http.server 8000 --directory demo
# then visit http://127.0.0.1:8000/
```

## Contributing

1. Fork the repo and create a topic branch.
2. Run `make check` (and `./toren --help`) before opening a PR.
3. Never include real tokens, personal paths, session files, or `.env` files in
   commits, issues, or screenshots.
4. Describe behavior changes and update `README.md` / the demo when UI or CLI
   output changes.

Bug reports and feature ideas are welcome at
[github.com/wigmastrrrrrrrrjr/toren/issues](https://github.com/wigmastrrrrrrrrjr/toren/issues).

## License

[MIT](LICENSE) © 2026 Toren contributors.
