# Toren CLI

Toren is a terminal coding agent. It runs in a full-screen TUI, keeps persistent
sessions, has 20 built-in tools, and talks to Puter through a small local proxy.
The CLI is Python 3.10+ with no third-party packages. The proxy is a single
Node.js script. Toren is built by the toren AI team.

## Requirements

| Part | Needs |
| --- | --- |
| CLI and TUI | Python 3.10+, Linux, macOS, or WSL (`termios` and `select`) |
| Bundled proxy | Node.js 18+ |

You can also point Toren at any OpenAI Responses-compatible endpoint with
`--proxy`.

## Install

Install the latest release with the one-line installer:

```bash
curl -fsSL https://github.com/wigmastrrrrrrrrjr/toren/releases/latest/download/install.sh | bash
```

The installer downloads `toren.tar.gz` from the latest GitHub release and
copies the runtime files into `~/.local/bin`. If that directory is not on your
`PATH`, add it:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Then sign in and start Toren:

```bash
toren login
toren
```

To install from a checkout instead:

```bash
git clone https://github.com/wigmastrrrrrrrrjr/toren.git
cd toren
./install.sh
toren
```

`install.sh` accepts `--puter-alias` to create a `puter -> toren` symlink, and
`TOREN_BIN_DIR` selects another install directory. The checkout also runs in
place:

```bash
./toren
python3 toren
```

## Update

Check for and install the latest release:

```bash
toren update
```

Toren reads the latest GitHub release, downloads `toren.tar.gz`, checks the
archive for unsafe paths and links, and replaces the installed runtime files in
place. It keeps the current install directory, or you can pass `--bin-dir DIR`.
Use `--force` to reinstall the same version, and `toren --version` to check
what is installed.

To reinstall with the installer instead:

```bash
curl -fsSL https://github.com/wigmastrrrrrrrrjr/toren/releases/latest/download/install.sh | bash
```

## Sign in with Puter

Run the login command:

```bash
toren login
```

Toren starts a temporary web server on `127.0.0.1`, opens
`http://localhost:<port>/` in your browser, and waits while you sign in. The
page loads Puter.js from `https://js.puter.com/v2/` and shows a button that
opens Puter's sign-in window. In that window, click Log In or choose Google,
Microsoft, or Apple. If you do not have a Puter account, you can create one
there. After you authenticate, the page sends the token to the local server
over loopback. Toren saves it to `~/.config/puter/token` with mode `0600` and
stops the temporary server.

Options for `toren login`:

| Option | Description |
| --- | --- |
| `--port PORT` | Local port to bind. Default is a free port. |
| `--timeout SECONDS` | How long to wait for sign-in. Default is 300. |
| `--no-browser` | Print the URL instead of opening a browser. |
| `--token-file PATH` | Save the token somewhere else. Default is `$PUTER_TOKEN_FILE` or `~/.config/puter/token`. |

You can also type `/login` inside Toren, in either the TUI or plain mode. Press
`ctrl+c` or `esc` to cancel a login that is in progress. If `puter` is linked to
`toren`, `puter login` works as well.

### Using an existing token

If you already have a Puter token, you can skip the browser flow and write it
yourself:

```bash
mkdir -p ~/.config/puter
read -rsp "Puter token: " TOREN_TOKEN; echo
printf '%s\n' "$TOREN_TOKEN" > ~/.config/puter/token
chmod 600 ~/.config/puter/token
unset TOREN_TOKEN
```

`puter-proxy` reads the token from the first non-empty source below:

1. `PUTER_TOKEN`
2. `PUTER_AUTH_TOKEN`
3. The file named by `PUTER_TOKEN_FILE`
4. `~/.config/puter/token`

To pass a token for one session only:

```bash
PUTER_TOKEN="..." toren
```

## Run Toren

```bash
toren
```

By default Toren uses the Toren AI worker endpoint, so you can start right away:

```bash
toren
```

If the endpoint requires a bearer token, set `TOREN_API_KEY` (or pass
`--api-key`).

To use the local Puter proxy instead:

```bash
toren --proxy http://127.0.0.1:8788/v1
```

If the selected proxy is local and not running, Toren starts `puter-proxy` in
the background on `127.0.0.1:8788`, logs to `/tmp/puter-proxy.log`, and waits
for it to respond. You can also start it yourself:

```bash
puter-proxy
node puter-proxy
```

## CLI options

```text
usage: toren [-h] [--version] [-m MODEL] [-C DIR] [-y] [--proxy PROXY]
             [--context-limit CONTEXT_LIMIT] [-c] [--resume SESSION]
             command ...

usage: toren login [-h] [--port PORT] [--timeout SECONDS]
                   [--no-browser] [--token-file PATH]

usage: toren update [-h] [--bin-dir DIR] [--force]
```

| Option | Description |
| --- | --- |
| `-m, --model NAME` | Model id from the `/v1/models` list. Default is the config `model`, `TOREN_MODEL`, or `deepseek/deepseek-v4.1-flash-1214-free`. |
| `-C, --dir DIR` | Working directory for tools and the TUI. Default is the current directory. |
| `-y, --yes` | Approve tool actions for this run without prompting. |
| `--proxy URL` | API/proxy base URL. Overrides env and config. |
| `--context-limit N` | Context window in tokens. Default is `393216` or `PUTER_CONTEXT_LIMIT`. |
| `-c, --continue` | Resume the most recent saved session. |
| `--resume SESSION` | Resume a session by id or title. |
| `--version` | Show the Toren version and exit. |
| `-h, --help` | Show help and exit. |

## TUI

When stdin and stdout are TTYs and `TOREN_PLAIN` is not `1`, Toren uses the
Tessera TUI. The top bar shows the session title, turn status, model, and
context meter. The transcript scrolls above a composer pinned to the bottom of
the screen.

### Keys

| Key | Action |
| --- | --- |
| `enter` | Send message or run command |
| `ctrl+j` or `alt+enter` | Insert a new line |
| `esc` | Cancel the current turn |
| `ctrl+c` | Cancel turn, clear input, then quit |
| `ctrl+t` | Toggle thinking details |
| `ctrl+o` | Toggle latest tool output |
| `ctrl+l` | Redraw the screen |
| `ctrl+a` / `ctrl+e` | Move to line start / end |
| `ctrl+u` / `ctrl+k` | Delete to line start / end |
| `ctrl+w` | Delete previous word |
| `alt+left` / `alt+right` | Move by word |
| `pgup` / `pgdn` | Scroll transcript by page |
| `shift+home` / `shift+end` | Jump to top / bottom |
| Mouse wheel / click | Scroll transcript / toggle blocks |
| `tab` | Complete the highlighted command |

Approval prompts use `up`/`down` to move, `enter` to choose, `y` to allow once,
`a` to allow for the session, `n` to deny, and `esc` to deny and close. The
session picker filters as you type. `enter` resumes, `ctrl+d` deletes, `ctrl+n`
starts a new session, and `esc` closes it.

### Thinking display

While the model reasons, the top bar shows `thinking:` with a short preview of
the current reasoning. The thinking block expands and shimmers as words arrive,
then folds to a single line when the turn moves on. Press `ctrl+t` to toggle it:

```text
▸ thinking: add timeouts and retry to fetch_json  ·  1.6s  ·  2 lines
```

In plain mode (`TOREN_PLAIN=1` or non-TTY output), Toren prints `thinking:`
labels and tool output as lines instead of using the full-screen UI.

## Slash commands

Type these in the composer, or at the plain prompt.

| Command | Description |
| --- | --- |
| `/help` | Show commands and keys |
| `/login` | Sign in to Puter in the browser and save the token |
| `/sessions` | Browse and resume saved sessions (picker in TUI) |
| `/resume [id\|title]` | Resume a session by id or title; with no argument, opens the picker or lists sessions |
| `/new [title]` | Start a fresh session with an optional title |
| `/rename <title>` | Rename the current session |
| `/delete [id]` | Delete a saved session; with no id, opens the picker in TUI |
| `/model [name]` | Switch model; with no name, opens the picker or lists models |
| `/provider [name]` | Switch provider; with no name, opens the provider picker |
| `/provider add <name> <base_url> [api_key]` | Save a custom OpenAI-compatible provider |
| `/provider remove <name>` | Remove a saved provider |
| `/provider list` | List saved providers |
| `/compact [focus]` | Summarise older context, optionally with a focus |
| `/context` | Show estimated tokens, percent left, and compaction count |
| `/thinking [on\|off]` | Show or hide thinking details |
| `/clear` | Clear the transcript and start a fresh session |
| `/yes` | Approve tools for the rest of this session |
| `/exit` | Quit Toren (`/quit` also works) |

## Tools

Toren exposes 20 tools. Tools that change files, run commands, or fetch URLs ask
for approval unless you used `-y`, `/yes`, or "Allow always".

| Tool | Label | Approval | Description |
| --- | --- | --- | --- |
| `shell` | `shell` | Yes | Run a command with `bash -lc`. Default timeout 180s, max 600s. |
| `read_file` | `read` | No | Read a text file or a numbered line slice. |
| `write_file` | `write` | Yes | Create, overwrite, or append to a file. |
| `edit_file` | `edit` | Yes | Replace an exact string once or everywhere. |
| `multi_edit` | `multi-edit` | Yes | Apply several exact replacements to one file atomically. |
| `delete_path` | `delete` | Yes | Delete a file, symlink, or directory. |
| `move_path` | `move` | Yes | Move or rename a file or directory. |
| `make_dir` | `mkdir` | Yes | Create a directory and missing parents. |
| `list_dir` | `list` | No | List directory entries, including hidden or verbose modes. |
| `tree` | `tree` | No | Print a recursive directory tree. |
| `glob` | `glob` | No | Find files matching a glob such as `**/*.py`. |
| `grep` | `grep` | No | Search file contents with a regex. |
| `file_info` | `info` | No | Show type, size, timestamps, mode, line count, and SHA-256. |
| `diff_files` | `diff` | No | Show a unified diff between two text files. |
| `git_status` | `git status` | No | Show short working tree status and branch. |
| `git_diff` | `git diff` | No | Show unstaged or staged changes, optionally for a path or ref. |
| `git_log` | `git log` | No | Show recent commits. |
| `fetch_url` | `fetch` | Yes | Make an HTTP(S) request and return status, type, and body text. |
| `todo_write` | `plan` | No | Create or replace the task plan. |
| `sqlite_query` | `sqlite` | No | Run a read-only SQL query against a SQLite database. |

### Inline tool tokens

Toren prefers native function calling when the endpoint supports it. The stream
parser also accepts inline tool calls for models that emit them:

```text
<|write|>{"path": "hello.py", "content": "print('hi')\n"}<|/write|>
```

Short names such as `write`, `read`, `edit`, `shell`, `grep`, `fetch`, `plan`,
and `sqlite` work as well as canonical names. The closing `<|/name|>` token is
optional. While the arguments stream, raw token text is hidden and the UI shows
`preparing <label>..`. The call then runs with the normal approval rules.

## Sessions and context

Sessions are stored as JSON files in `~/.config/toren/sessions/<id>.json`.
Override the directory with `TOREN_SESSIONS_DIR`. Each file contains the session
id, title, timestamps, model, working directory, and message history. The first
prompt sets the title unless you started the session with `/new <title>` or
renamed it with `/rename`.

Toren estimates context use from the payload sent to the model. When usage
crosses the configured threshold (75% by default), it summarises older history
into a compact handoff, keeps the most recent 20%, and continues. Use `/context`
to see the current estimate and `/compact [focus]` to compact manually.

### Config file

The config file is optional. Path: `$TOREN_CONFIG` or
`~/.config/toren/config.json`.

```json
{
  "model": "deepseek-v4.1-flash-1017",
  "proxy": "http://127.0.0.1:8788/v1",
  "context_limit": 393216,
  "compact_at": 0.75,
  "compact_keep": 0.2
}
```

Precedence is CLI flag, then environment variable, then config file, then
default. For example: `--proxy`, `PUTER_PROXY_URL`, config `proxy`, built-in
default.

### Environment variables

| Variable | Used by | Purpose |
| --- | --- | --- |
| `PUTER_TOKEN`, `PUTER_AUTH_TOKEN` | `puter-proxy` | Puter token |
| `PUTER_TOKEN_FILE` | `toren login`, `puter-proxy` | Override the token file path |
| `PUTER_PROXY_PORT` | `puter-proxy` | Listen port, default `8788` on `127.0.0.1` |
| `TOREN_PROXY_URL` | `toren` | API/proxy base URL, default `https://toren-ai.csomeone301.workers.dev/v1` |
| `PUTER_PROXY_URL` | `toren` | Legacy alias for `TOREN_PROXY_URL` |
| `PUTER_PROXY_BIN` | `toren` | Explicit `puter-proxy` path for auto-start |
| `PUTER_PROXY_LOG` | `toren` | Proxy log path, default `/tmp/puter-proxy.log` |
| `PUTER_CONTEXT_LIMIT` | `toren` | Context window, default `393216` |
| `PUTER_COMPACT_AT` | `toren` | Fraction used before auto-compaction, default `0.75` |
| `PUTER_COMPACT_KEEP` | `toren` | Fraction kept after compaction, default `0.2` |
| `TOREN_CONFIG` | `toren` | Override config path |
| `TOREN_SESSIONS_DIR` | `toren` | Override sessions directory |
| `TOREN_PLAIN` | `toren` | Set to `1` to force plain mode |
| `TOREN_API_KEY` | `toren` | Bearer token sent to the configured API/proxy |
| `TOREN_MODEL` | `toren` | Default model id |
| `NO_COLOR` | `toren login` | Disable ANSI color in login output |

## Proxy and models

`puter-proxy` is a local Node.js daemon that bridges Puter's driver API to
OpenAI-compatible endpoints on `http://127.0.0.1:8788`.

| Endpoint | Purpose |
| --- | --- |
| `GET /health` or `/healthz` | Liveness, model ids, and whether a token is configured |
| `GET /v1/models` or `/models` | OpenAI-style model list |
| `POST /v1/chat/completions` | Chat Completions, streaming or not |
| `POST /v1/responses` | Responses API, streaming or not (used by Toren) |

Models in the bundled proxy:

| Model id | Upstream |
| --- | --- |
| `deepseek-flash` | DeepSeek V4.1 Flash (Puter) |
| `deepseek-v4-pro` | DeepSeek V4 Pro (Puter) |
| `deepseek-v4.1-flash` | DeepSeek V4.1 Flash (OpenRouter via Puter) |
| `deepseek-v4.1-flash-1017` | DeepSeek V4.1 Flash 1017 (OpenRouter via Puter), default |
| `deepseek-v4-pro-0813` | DeepSeek V4 Pro 0813 (OpenRouter via Puter) |
| `deepseek-v3.2` | DeepSeek V3.2 (OpenRouter via Puter) |

Model availability depends on your Puter account. The proxy retries transient
429 and 5xx responses with backoff and reads the token from memory or the token
file per request. It binds to loopback only. To reach it remotely, put an
authenticated reverse proxy in front of it.

Toren does not require this proxy. `--proxy` can point at any endpoint that
implements `GET /models` and `POST /v1/responses` with SSE streaming.

## Files

```text
.
├── toren                 # CLI entry point, tools, sessions, parser, compaction, proxy startup
├── toren_app.py          # Tessera TUI application
├── toren_auth.py         # localhost Puter login page and callback server
├── toren_update.py       # release download and self-update logic
├── tessera/              # terminal UI engine (style, text, screen, input, terminal)
├── toren_tui/            # compatibility shim for old tessera imports
├── puter-proxy           # local Node bridge to Puter
├── tests/                # standard-library tests for login, token, and update handling
├── install.sh            # release downloader and local installer
├── Makefile              # check target
├── SECURITY.md
└── LICENSE
```

The CLI core uses only the Python standard library. `toren_app.py` uses the
local `tessera` package, and both are imported from the directory containing
the `toren` script.

## Security

- No tokens are stored in this repository. Tokens are read at runtime from the
  environment or the token file.
- `toren login` binds to `127.0.0.1`, checks the `Host` and `Origin` headers,
  uses a random per-run state value, and never puts the token in a URL or log.
  The token is written atomically with mode `0600`.
- Session files can contain prompts, replies, file contents, and command
  output. Keep `~/.config/toren` private. Consider
  `chmod 700 ~/.config/toren/sessions`.
- Approval prompts are a safety gate, not a sandbox. `shell` runs with your
  user's privileges. `-y`, `/yes`, and "Allow always" skip confirmations.
  `fetch_url` can request any URL the model chooses.
- `toren update` downloads the release over HTTPS, rejects unsafe or unusual
  archive entries, and installs only the expected runtime files atomically.
- `puter-proxy` listens on `127.0.0.1` only and does not log tokens.
- Report vulnerabilities using the process in [`SECURITY.md`](SECURITY.md).
  Do not open a public issue with live secrets.

## Roadmap

Planned work, in rough order. Nothing here is a promise of a release date.

- Diff previews in edit approval prompts.
- Transcript search and copy shortcuts.
- Better tool cards with elapsed time and full-output expand.
- Composer improvements: paste handling, `@file` completion, persistent history,
  and edit-in-editor.
- Context breakdown in `/context` and a top bar phase indicator.
- More detail in the session and model pickers.
- Additional themes and reduced-motion support.
- Headless and JSON output modes for scripts and CI.
- MCP client support.
- Subagents with separate transcripts and summary handoff.
- Tool hooks and project-local slash commands.
- Checkpoints with `/undo`.
- Better Windows terminal support and packaging.
- More tests: mock Responses endpoint integration tests, parser fuzzing, and TUI
  snapshot tests.

## Contributing

1. Fork the repository and create a branch.
2. Run `make check` before opening a pull request. `make check` compiles the
   Python files, checks the proxy syntax, and runs the tests.
3. Do not include real tokens, personal paths, session data, or `.env` files in
   commits, issues, or screenshots.
4. Update `README.md` when behavior or UI output changes.

Issues and pull requests are welcome at
[github.com/wigmastrrrrrrrrjr/toren](https://github.com/wigmastrrrrrrrrjr/toren).

## License

[MIT](LICENSE) © 2026 Toren contributors.
