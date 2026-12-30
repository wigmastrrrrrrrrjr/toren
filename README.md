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

The installer downloads `toren.tar.gz` and its detached signature `toren.tar.gz.sig` from the latest GitHub release, verifies the Ed25519 signature against the pinned release public key in `install.sh`, and then copies the runtime files into `~/.local/bin`. It refuses to extract an archive whose signature is missing or invalid. Release downloads must use HTTPS. If `~/.local/bin` is not on your `PATH`:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

The Windows PowerShell installer (`install.ps1`) verifies `toren.zip.sig` the same way before extracting the archive. It requires Python to be available on `PATH`.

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

Normal interactive starts also auto-update. When the startup update check finds a newer release, Toren downloads, verifies, and installs it, then restarts into the updated CLI before opening the TUI. The manual `toren update` command remains available. Failures do not block startup.

Release verification:

- Release metadata, archives, and detached signatures must use HTTPS. Plain HTTP is rejected by the updater and installers, except for loopback addresses used in tests.
- Every release archive has a detached `toren.tar.gz.sig` (and `toren.zip.sig` for Windows). The signature is Ed25519 over `toren-release-sha256-v1:<sha256 of archive>`.
- `toren_update.py`, `install.sh`, and `install.ps1` verify the signature against this pinned public key before extraction:

```text
7c568a969cf5d07e3a6c09a71f1b7eb748aa1ef6d588e30412a17ab29f2512ef
```

- The signing private key is kept offline and is never stored in this repository or in CI. `scripts/sign_release.py` signs release assets with the offline key and refuses to sign with a key that does not match the pinned public key.
- A checksum published alongside the archive is not treated as a trust root. Consumers must verify the signature against the pinned key.

Users upgrading from v2.0.3 or earlier receive the first signed release through the old updater, which did not verify signatures. After that upgrade, all later update checks use the signed verification flow. To verify immediately, reinstall from the release using the new `install.sh` or check the archive signature manually.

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

### Local proxy security

`puter-proxy` is a localhost-only bridge to Puter. It is not a public API.

- It binds to `127.0.0.1` only and rejects `Host` headers that are not a loopback address for the configured port.
- Every sensitive route requires the local proxy token. The CLI creates and reads `~/.config/puter/proxy-token` (mode `0600`) automatically and sends it in `X-Puter-Proxy-Token`. You can override the token with `PUTER_PROXY_API_KEY` or choose another token file with `PUTER_PROXY_TOKEN_FILE`. `GET /health` stays public for local liveness checks.
- Browser `Origin` headers are rejected unless the origin is explicitly listed in `PUTER_PROXY_ALLOWED_ORIGINS` (comma-separated exact origins such as `http://localhost:3000`). Wildcards and `null` origins are ignored. When an allowed origin is used, the proxy returns a matching `Access-Control-Allow-Origin` header instead of a wildcard.
- Request bodies are read as a stream with a default 2 MiB limit (`PUTER_PROXY_MAX_BODY_BYTES`), which returns `413` on excess. A concurrency cap (`PUTER_PROXY_MAX_CONCURRENCY`, default 4) returns `429` with `Retry-After`, and upstream requests time out after 120 seconds by default (`PUTER_PROXY_REQUEST_TIMEOUT_MS`), returning `504`.

If you call `puter-proxy` directly from a script, include the token from `~/.config/puter/proxy-token`:

```bash
curl http://127.0.0.1:8788/v1/models \
  -H "X-Puter-Proxy-Token: $(cat ~/.config/puter/proxy-token)"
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

## Tessera UI, viewer, themes, and exports

Toren v2 ships a dependency-free terminal UI engine (`tessera`) and workspace tools:

- The default `minimal` TUI theme uses a quiet neutral palette, a restrained blue accent, a compact header with live phase and context readouts, cleaner transcript spacing, refined tool cards with elapsed timers, and a bottom-pinned composer. Run `toren theme set amber` (or `ocean`, `forest`, `sakura`, `matrix`, `mono`, `paper`) for another palette.
- `toren theme [list|set|current] [name]` selects a TUI theme and saves it in config.
- `toren view FILE|URL|-` renders HTML and CSS in the terminal. Use `--ansi` for styled output, `--dump` for plain text, and `--width`, `--height`, or `--theme` to control layout. It supports local files, HTTP(S) URLs, stdin (`-`), or raw HTML.
- `toren dashboard` renders a workspace dashboard. Use `--dump` or `--ansi` for non-interactive output.
- `toren export [session] [--format md|json|html] [--output FILE]` exports a saved session. Inside Toren, `/export`, `/undo`, and `/checkpoints` provide the same workflow.
- File-mutating tools (`write_file`, `edit_file`, `multi_edit`, `delete_path`, `move_path`, and `apply_patch`) snapshot previous contents before changing files. `toren checkpoints` lists recent snapshots and `toren undo [n]` restores them. Checkpoints are stored under `~/.config/toren/checkpoints` with mode `0600` JSON files and are consumed as they are restored.
- `toren plugins` lists loaded plugins and pending project plugin approvals; see [Plugins](#plugins).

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
| `/theme [name]` | Switch or list Tessera TUI themes |
| `/view [file\|url]` | Open the HTML/CSS viewer or dashboard |
| `/dashboard` | Show the workspace dashboard |
| `/export [md\|json\|html]` | Export the current session |
| `/undo [n]` | Restore files from the latest checkpoint |
| `/checkpoints` | List file checkpoints |
| `/plugins` | List loaded plugins and pending approvals |
| `/exit` | Quit |

## Plugins

Plugins are Python files that define `register(api)`. They can register tools, slash commands, themes, and event handlers. Plugins are arbitrary code and run in-process with your user's permissions, so only install plugins you trust.

- User plugins live in `~/.config/toren/plugins` (or `TOREN_PLUGINS_DIR`) and are loaded automatically as trusted code you installed.
- Project-local plugins in `.toren/plugins` are not loaded automatically. A repository cannot run Python just because you started Toren inside it.
- For each pending project plugin, Toren shows the resolved absolute path and its SHA-256 digest. Review the file, then approve that exact content:

```bash
toren plugins
toren plugins approve /path/to/project/.toren/plugins/example.py
toren plugins revoke /path/to/project/.toren/plugins/example.py
```

Interactively, `toren plugins approve` asks for confirmation before saving the approval. In scripts, pass `--yes` after reviewing the file and hash. Approvals are stored in `~/.config/toren/plugin-trust.json` (mode `0600`, override with `TOREN_PLUGIN_TRUST_FILE`) and are tied to the resolved path and SHA-256 of the plugin file. If the plugin content changes, the old approval is invalid and the plugin becomes pending again. Symlinks that escape the project plugin directory are ignored.

## MCP servers

Toren can connect to [Model Context Protocol](https://modelcontextprotocol.io) (MCP) servers over stdio and expose each server's tools to the model. MCP servers are arbitrary child processes that run with your user's permissions, so only connect to servers you trust.

- `toren mcp add <name> <command> [args...]` — connect to an MCP server and expose its tools.
- `toren mcp list` — list connected servers and tool counts.
- `toren mcp remove <name>` — disconnect a server.
- The model can also call MCP tools directly through the normal tool-approval flow.

MCP tool names are exposed as `mcp_<server>__<tool>` (MCP-specific characters are sanitized to underscores). Every MCP tool call requires the same user approval as any other tool, unless `/yes` or `-y` is active.

Server configuration is persisted in `~/.config/toren/config.json` (mode `0600`) under `mcp_servers` and reconnected on startup. Because persisted config may contain command arguments and environment variables, treat it as sensitive and keep it mode `0600`.

Example — adding the filesystem MCP server (you'll be prompted to approve):

```bash
toren mcp add files npx @modelcontextprotocol/server-filesystem /tmp
toren mcp list
```

## Telemetry

Bug-help telemetry is opt-in and off by default. Turn it on or off from the shell or from inside Toren:

```bash
toren telemetry on
toren telemetry status
toren telemetry off
```

When enabled, Toren sends CLI events (commands, tools, sessions, model and provider changes, errors, and TUI activity) to the worker endpoint `/telementry/bughelp`. Secret-like fields and API keys are redacted before sending, and oversized events are replaced with SHA-256 previews. The client does not send file contents by default.

When telemetry is enabled, Toren creates a random per-installation identifier at `~/.config/toren/install-id` (mode `0600`, override with `TOREN_INSTALL_ID_FILE`). The identifier is sent with telemetry requests and is used only for abuse limiting. Deleting the file resets it; disabling telemetry stops sending.

The worker applies additional protections:

- Payloads are limited to 1 MiB and 200 events per request, with bounded nesting depth, string length, key count, and array length. Unexpected fields are discarded and client metadata is checked against an allowlist.
- Requests are rate limited per IP (120 per hour) and per installation identifier when present (60 per hour).
- Records are encrypted at rest and expire after 30 days by default; the server also caps stored telemetry records (2000 by default) and trims the oldest records.
- Turn telemetry off at any time with `toren telemetry off`. See the [Terms of Service](https://toren-ai.csomeone301.workers.dev/tos) for details.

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

Quota checks are transactional. Before forwarding a request, the worker reserves the request's token estimate atomically and rejects the whole request if the reservation would exceed the hourly or monthly limit. After completion it settles the reservation to the actual upstream usage, and releases the reservation when the upstream request fails. Concurrent requests for one account cannot all pass the limit check against the same stale counter.

Authentication and signup abuse controls are enabled by default:

- `POST /auth/signup` allows 10 attempts per IP per 10 minutes.
- `POST /auth/signin` allows 20 attempts per IP per 10 minutes.
- Repeated failed sign-ins for one normalized email are limited to 10 per 15 minutes per account, while invalid credentials return a generic `Invalid email or password.` response.
- Bot protection with Cloudflare Turnstile can be enabled by setting the `TURNSTILE_SECRET` secret (and passing `turnstile_token` in the signup request). The worker verifies the token with Turnstile before creating the account.

By using the API you accept the Toren Terms of Service.

## Security notes and migration

### Upgrading to v2.1.0

- Project-local plugins are no longer executed automatically. Run `toren plugins` to see pending plugin paths and SHA-256 digests, then approve the ones you trust with `toren plugins approve <path>`. User plugins in `~/.config/toren/plugins` remain trusted.
- Direct clients of the local `puter-proxy` must send the local proxy token in `X-Puter-Proxy-Token` or `Authorization: Bearer`. The Toren CLI and `toren login` already read and create `~/.config/puter/proxy-token`, so normal CLI use needs no change. Browser `Origin` requests are denied by default and allowed only through `PUTER_PROXY_ALLOWED_ORIGINS`.
- Release updates require a valid `toren.tar.gz.sig` signed by the pinned release key, and release URLs must use HTTPS. The first update from v2.0.3 or earlier is performed by the older updater; after that, signed verification is enforced.
- The Toren AI worker now requires the `ACCOUNTS` Durable Object binding declared in `worker/wrangler.toml`. Deploy the worker with `wrangler deploy` (which applies migration `v1`) before relying on the new auth, quota, or telemetry protections. Without the binding, account, API, and telemetry routes fail closed with `503` instead of falling back to non-atomic KV counters. Existing accounts, sessions, email indexes, and telemetry records remain readable; legacy KV usage and rate-limit keys are ignored.
- Telemetry remains opt-in. When enabled, the client creates a local per-installation ID and the worker enforces payload limits, rate limits, retention, and storage caps. See [Telemetry](#telemetry) and `worker/README.md` for operator settings.

### Release signing

Release archives are signed offline with Ed25519. The public key pinned in `toren_update.py`, `install.sh`, and `install.ps1` is:

```text
7c568a969cf5d07e3a6c09a71f1b7eb748aa1ef6d588e30412a17ab29f2512ef
```

`scripts/sign_release.py <archive>` writes `<archive>.sig` and refuses to sign if the offline key does not match that pinned key. The private key must stay out of the repository and CI; store it offline with mode `0600`. Release tags and publishing should be protected by repository rules and least-privilege GitHub permissions, and every release should be published with both the archive and its `.sig`.

## Config

Local config is stored in `~/.config/toren/config.json` (mode `0600`). It can contain:

- `proxy`: API base URL
- `model`: default model
- `theme`: Tessera theme name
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
| `TOREN_INSTALL_ID_FILE` | Per-install telemetry identifier path |
| `TOREN_PLUGINS_DIR` | User plugin directory (trusted) |
| `TOREN_PLUGIN_TRUST_FILE` | Project plugin approval store path |
| `TOREN_CHECKPOINTS_DIR` | File checkpoint directory |
| `TOREN_NO_UPDATE_CHECK` | Set to `1` to skip the startup update check |
| `TOREN_NO_AUTO_UPDATE` | Set to `1` to check for updates without installing |
| `TOREN_CHECK_UPDATES` | Set to `1` to run the update check in plain mode |
| `TOREN_RELEASE_PUBLIC_KEY` | Override the pinned release key for tests or self-hosted releases |
| `PUTER_TOKEN_FILE` | Puter token path for local proxy login |
| `PUTER_PROXY_API_KEY` | Local proxy token override |
| `PUTER_PROXY_TOKEN_FILE` | Local proxy token file path |
| `PUTER_PROXY_ALLOWED_ORIGINS` | Comma-separated exact browser origins allowed by the local proxy |
| `PUTER_PROXY_MAX_BODY_BYTES` | Local proxy request body limit (default 2097152) |
| `PUTER_PROXY_MAX_CONCURRENCY` | Local proxy concurrent request cap (default 4) |
| `PUTER_PROXY_REQUEST_TIMEOUT_MS` | Local proxy upstream timeout (default 120000) |

## Development

```bash
make check
```

This runs Python syntax checks, the worker tests, and the full Python test suite. Worker-only checks can be run with `cd worker && npm run check`.

## License

Toren is released under the MIT License. See `LICENSE`.
