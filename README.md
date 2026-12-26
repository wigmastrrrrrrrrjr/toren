# Toren CLI

Toren is a terminal coding agent built by the toren AI team. It runs in a full-screen TUI, keeps persistent sessions, and includes 20 built-in tools for file, shell, git, and web work.

The CLI is Python 3.10+ with no third-party packages. The optional local proxy is a single Node.js script.

## Requirements

| Part | Needs |
| --- | --- |
| CLI and TUI | Python 3.10+, Linux, macOS, WSL, or Windows |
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

By default Toren uses the Toren AI worker endpoint (`https://toren-ai.csomeone301.workers.dev/v1`). Toren AI requires a free account so usage is tied to your account. Create one first:

```bash
toren signup
```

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

Normal interactive starts also auto-update. When the startup update check finds a newer release, Toren downloads, verifies, and installs it, then restarts into the updated CLI before opening the TUI. The manual `toren update` command remains available. Updates never install from untrusted URLs, and failures do not block startup.

## Toren AI account

Toren AI is free and requires an account. Free accounts include 100 million tokens per month and 10 million tokens per hour, tracked per account.

Create an account:

```bash
toren signup
```

Sign in to an existing account:

```bash
toren signin
```

Both commands prompt for your email and password. You can pass `--email you@example.com` and `--password-stdin` for scripts. Passwords are never printed or saved. The session token is saved to `~/.config/toren/account.json` with mode `0600`; the directory is created with mode `0700`.

The worker encrypts signup data at rest. Account records, keyed email lookup entries, session records, usage counters, and per-IP security records use AES-GCM with purpose-specific keys derived from the server secret. Passwords are stored only as PBKDF2-SHA256 hashes, and email lookup keys use a keyed HMAC-SHA256 hash.

Show your account and current usage:

```bash
toren account
toren account --json
```

Sign out and remove the saved session:

```bash
toren signout
```

You can also use `/signup`, `/signin`, `/account`, and `/signout` inside Toren. When you use Toren AI, the CLI attaches your saved account session token automatically. Account sessions are separate from Puter login and from custom provider API keys.

Useful environment variables:

| Variable | Description |
| --- | --- |
| `TOREN_ACCOUNT_FILE` | Account session path. Default `~/.config/toren/account.json`. |
| `TOREN_AI_URL` | Toren AI worker root URL. Default `https://toren-ai.csomeone301.workers.dev`. |
| `TOREN_AI_TOKEN` | Toren AI session token for this process only. |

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

The Toren AI worker enforces account-based limits: 10 million tokens per UTC hour and 100 million tokens per calendar month by default. Toren reads the quota headers from every response and shows hourly and monthly usage in the TUI header bar and with `/context`:

```
hourly 45 / 10,000,000 used (9,999,955 left), resets 2026-12-26T17:00:00.000Z · monthly 45 / 100,000,000 used (99,999,955 left), resets 2027-01-01T00:00:00.000Z
```

When you're close to a limit, the bar turns amber, then red. Usage is tied to your account. The hourly limit resets at the next UTC hour and the monthly limit resets on the first day of the next UTC month.

## Startup

On an interactive start, `toren` runs the loading screen in `core.py` before opening the TUI. It performs these steps in order:

1. Checks for updates
2. Launches the UI engine
3. Starts the main engine (account, config, and models)
4. Starts the interface
5. Done loading

The update check is cached for six hours and has a short timeout. It uses the GitHub API and falls back to the github.com release redirect if the API is rate limited. When a newer release is available, Toren automatically downloads, verifies, and installs it, then restarts into the updated CLI before continuing startup. If an update fails, Toren continues with the current version and shows a notice. Set `TOREN_NO_UPDATE_CHECK=1` to skip the check, `TOREN_NO_AUTO_UPDATE=1` to check without installing, or `TOREN_CHECK_UPDATES=1` to run the update flow in plain mode.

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
| `/signup` | Create a Toren AI account |
| `/signin` | Sign in to Toren AI |
| `/account` | Show Toren AI account and usage |
| `/signout` | Sign out of Toren AI |
| `/login` | Sign in with Puter |
| `/telemetry [on\|off\|status]` | Toggle opt-in bug-help telemetry |
| `/exit` | Quit |

## Telemetry

Bug-help telemetry is opt-in and off by default. Turn it on or off from the shell or from inside Toren:

```bash
toren telemetry on
toren telemetry status
toren telemetry off
```

When enabled, Toren sends detailed CLI events (commands, tools, sessions, model and provider changes, errors, and TUI activity) to the worker endpoint `/telementry/bughelp`. Secret-like fields and API keys are redacted before sending, and oversized events are replaced with SHA-256 previews. The worker stores telemetry records encrypted with AES-GCM and deletes them after 30 days. Turn telemetry off at any time with `toren telemetry off`. See the [Terms of Service](https://toren-ai.csomeone301.workers.dev/tos) for details.

## Toren AI API

Toren includes a free OpenAI-compatible worker endpoint:

- Base URL: `https://toren-ai.csomeone301.workers.dev/v1`
- Terms of Service: `https://toren-ai.csomeone301.workers.dev/tos`
- Models: `https://toren-ai.csomeone301.workers.dev/v1/models` (only free TokenRouter models are included)

Requests to `/v1/*` require a Toren AI account session token in `Authorization: Bearer <token>`. Sign up or sign in with the CLI, or use the account API directly:

| Endpoint | Description |
| --- | --- |
| `POST /auth/signup` | Create an account with `{"email":"you@example.com","password":"at-least-8-chars"}` |
| `POST /auth/signin` | Sign in and get a session token |
| `GET /auth/me` | Show the account and hourly/monthly usage |
| `POST /auth/logout` | Revoke the current session token |

The free plan includes 100 million tokens per month and 10 million tokens per hour per account. Paid models are rejected with `403 model_not_free`.

By using the API you accept the Toren Terms of Service.

## Config

Local config is stored in `~/.config/toren/config.json` (mode `0600`). It can contain:

- `proxy`: API base URL
- `model`: default model
- `api_key`: endpoint bearer token for custom providers
- `providers`: saved provider entries
- `telemetry`: `true` or `false` (off by default)

Toren AI account sessions are stored separately in `~/.config/toren/account.json` (mode `0600`) and are never saved into the provider config.

Environment variables:

| Variable | Description |
| --- | --- |
| `TOREN_PROXY_URL` | API/proxy base URL |
| `TOREN_API_KEY` | API bearer token for custom providers |
| `TOREN_MODEL` | Default model |
| `TOREN_CONTEXT_LIMIT` | Context window in tokens |
| `TOREN_PLAIN` | Set to `1` for plain mode |
| `TOREN_ACCOUNT_FILE` | Toren AI account session path |
| `TOREN_AI_URL` | Toren AI worker root URL |
| `TOREN_AI_TOKEN` | Toren AI session token for this process only |
| `TOREN_TELEMETRY_URL` | Override the telemetry endpoint |
| `TOREN_NO_UPDATE_CHECK` | Set to `1` to skip the startup update check |
| `TOREN_NO_AUTO_UPDATE` | Set to `1` to check for updates without installing |
| `TOREN_CHECK_UPDATES` | Set to `1` to run the update check in plain mode |
| `PUTER_TOKEN_FILE` | Puter token path for local proxy login |

## Development

```bash
make check
```

This runs Python syntax checks, the worker tests, and the full Python test suite. Worker-only checks can be run with `cd worker && npm run check`.

## License

Toren is released under the MIT License. See `LICENSE`.
