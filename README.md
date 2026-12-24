# Toren CLI

Toren is a terminal coding agent built by the toren AI team. It runs in a full-screen TUI, keeps persistent sessions, and includes 20 built-in tools for file, shell, git, and web work.

The CLI is Python 3.10+ with no third-party packages. The optional local proxy is a single Node.js script.

## Requirements

| Part | Needs |
| --- | --- |
| CLI and TUI | Python 3.10+, Linux, macOS, or WSL (`termios` and `select`) |
| Local Puter proxy (optional) | Node.js 18+ |

You can point Toren at any OpenAI Responses-compatible endpoint with `--proxy`.

## Install

Install the latest release:

```bash
curl -fsSL https://github.com/wigmastrrrrrrrrjr/toren/releases/latest/download/install.sh | bash
```

The installer downloads `toren.tar.gz` from the latest GitHub release and copies the runtime files into `~/.local/bin`. If that directory is not on your `PATH`:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Start Toren:

```bash
toren
```

By default Toren uses the Toren AI worker endpoint (`https://toren-ai.csomeone301.workers.dev/v1`), so you can get started right away.

To install from a checkout instead:

```bash
git clone https://github.com/wigmastrrrrrrrrjr/toren.git
cd toren
./install.sh
toren
```

`install.sh` accepts `--puter-alias` to create a `puter -> toren` symlink, and `TOREN_BIN_DIR` selects another install directory.

## Update

Check for and install the latest release:

```bash
toren update
```

Options:

```bash
toren update --force
toren update --bin-dir DIR
```

Use `toren --version` to see the installed version.

## Sign in with Puter (optional)

If you use the local Puter proxy, sign in with:

```bash
toren login
```

Toren starts a temporary local server on `127.0.0.1`, opens a browser sign-in page, and saves the token to `~/.config/puter/token` (mode `0600`).

Options:

| Option | Description |
| --- | --- |
| `--port PORT` | Local port to bind. Default is a free port. |
| `--timeout SECONDS` | How long to wait for sign-in. Default is 300. |
| `--no-browser` | Print the URL instead of opening a browser. |
| `--token-file PATH` | Save the token somewhere else. |

You can also run `/login` inside Toren.

### Manual token

```bash
mkdir -p ~/.config/puter
read -rsp "Puter token: " TOREN_TOKEN; echo
printf '%s\n' "$TOREN_TOKEN" > ~/.config/puter/token
chmod 600 ~/.config/puter/token
unset TOREN_TOKEN
```

## Run

```bash
toren
```

Use a specific model or endpoint:

```bash
toren --model deepseek/deepseek-v4.1-flash-1214-free
toren --proxy https://api.openai.com/v1 --api-key "$OPENAI_API_KEY"
toren --proxy http://127.0.0.1:8788/v1
```

If the selected proxy is local and not running, Toren can start `puter-proxy` in the background.

## CLI options

```text
usage: toren [-h] [--version] [-m MODEL] [-C DIR] [-y] [--proxy PROXY]
             [--api-key API_KEY] [--context-limit CONTEXT_LIMIT] [-c]
             [--resume SESSION]
             [command ...]
```

| Option | Description |
| --- | --- |
| `-m, --model NAME` | Model id. Default: config `model`, `TOREN_MODEL`, or `deepseek/deepseek-v4.1-flash-1214-free`. |
| `-C, --dir DIR` | Working directory for tools and the TUI. |
| `-y, --yes` | Approve tool actions for this run without prompting. |
| `--proxy URL` | API/proxy base URL. Overrides env and config. |
| `--api-key KEY` | Bearer token for the selected endpoint. |
| `--context-limit N` | Context window in tokens. Default `393216` or `PUTER_CONTEXT_LIMIT`. |
| `-c, --continue` | Resume the most recent saved session. |
| `--resume SESSION` | Resume a session by id or title. |
| `--version` | Show version and exit. |

## Providers and models

Toren works with OpenAI-compatible endpoints.

- `/model` opens the model picker (models come from the active provider).
- `/provider` opens the provider picker.
- `/provider add <name> <base_url> [api_key]` saves a custom provider.
- `/provider use <name>` switches provider.
- `/provider remove <name>` removes a saved provider.
- `/provider list` lists saved providers.

When you pick an unconfigured provider in the TUI, Toren prompts for an API key and saves it locally in `~/.config/toren/config.json`.

## Quota

The Toren AI worker enforces a per-IP daily token limit (default 1 billion tokens/day). Toren reads the quota headers from every response and shows them in the TUI header bar and with `/context`:

```
quota: 45 / 1000000000 used (999999955 left) · resets 2026-12-25T00:00:00.000Z
```

When you're close to the limit, the bar turns amber, then red. The limit resets at UTC midnight.

## TUI

When stdin and stdout are TTYs and `TOREN_PLAIN` is not `1`, Toren uses the full-screen TUI.

Keys:

| Key | Action |
| --- | --- |
| `enter` | Send message or run command |
| `ctrl+j` or `alt+enter` | Insert a new line |
| `esc` | Cancel the current turn |
| `ctrl+c` | Cancel turn, clear input, then quit |
| `ctrl+t` | Toggle thinking details |
| `ctrl+o` | Toggle latest tool output |
| `ctrl+l` | Redraw the screen |
| `pgup` / `pgdn` | Scroll transcript |
| `shift+home` / `shift+end` | Jump to top / bottom |
| Mouse wheel / click | Scroll / toggle blocks |

## Commands

| Command | Description |
| --- | --- |
| `/help` | Show commands |
| `/model [name]` | Switch model or open picker |
| `/provider [name]` | Switch provider or open picker |
| `/sessions` | Browse saved sessions |
| `/resume [id|title]` | Resume a session |
| `/new [title]` | Start a new session |
| `/rename <title>` | Rename current session |
| `/compact [focus]` | Compact conversation context |
| `/context` | Show context usage |
| `/thinking [on|off]` | Toggle thinking details |
| `/yes` | Auto-approve tool actions for this session |
| `/login` | Sign in with Puter |
| `/exit` | Quit |

## Toren AI API

Toren includes a free OpenAI-compatible worker endpoint:

- Base URL: `https://toren-ai.csomeone301.workers.dev/v1`
- Terms of Service: `https://toren-ai.csomeone301.workers.dev/tos`

By using the API you accept the Toren Terms of Service.

## Config

Local config is stored in `~/.config/toren/config.json` (mode `0600`). It can contain:

- `proxy`: API base URL
- `model`: default model
- `api_key`: endpoint bearer token
- `providers`: saved provider entries

Environment variables:

| Variable | Description |
| --- | --- |
| `TOREN_PROXY_URL` | API/proxy base URL |
| `TOREN_API_KEY` | API bearer token |
| `TOREN_MODEL` | Default model |
| `TOREN_CONTEXT_LIMIT` | Context window in tokens |
| `TOREN_PLAIN` | Set to `1` for plain mode |
| `PUTER_TOKEN_FILE` | Puter token path for local proxy login |

## Development

```bash
make check
```

This runs syntax checks and the login/update test suite.

## License

Toren is released under the MIT License. See `LICENSE`.
