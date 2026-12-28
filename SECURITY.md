# Security Policy

Toren CLI handles local files, shell commands, plugins, and model credentials,
so security reports are taken seriously.

## Supported versions

The latest release and the latest commit on `main` are supported with security
fixes. There are no maintained release branches. Security fixes are released
only from signed release archives.

## Reporting a vulnerability

Please **do not** open a public issue for a vulnerability or include live
secrets in reports. Use GitHub's private vulnerability reporting:

1. Go to <https://github.com/wigmastrrrrrrrrjr/toren/security/advisories/new>.
2. Describe the issue, affected files/commit, and impact.
3. Include minimal reproduction steps using **fake** tokens, paths, and data.

You can expect an initial acknowledgement within a few days. Please give time
for a fix before public disclosure. There is no paid bug bounty.

## Scope

In scope:

- Leakage of Puter tokens, Toren AI session tokens, proxy tokens, API keys, or
  other credentials by the CLI, proxy, TUI, logs, sessions, or output.
- Approval bypasses that execute a shell command, file modification, plugin, or
  tool without the expected user confirmation (for example parser confusion in
  inline `<|tool|>` tokens).
- Project-local plugin code executing without explicit approval tied to its
  resolved path and content hash, or approvals surviving content changes.
- MCP server connections executing arbitrary code without user approval, or
  MCP tool calls bypassing the approval gate.
- Updater or installer accepting archives without a valid signature from the
  pinned release key, accepting non-HTTPS release URLs, or extracting unsafe
  archive entries.
- The local `puter-proxy` accepting or forwarding requests from other origins
  or hosts, accepting requests without the local proxy token, or allowing
  unbounded request bodies, concurrency, or upstream timeouts.
- The `toren login` callback server accepting cross-origin token posts or
  exposing the token in URLs, logs, or output.
- Toren AI worker quota undercounting, concurrent signup email races, missing
  auth or telemetry abuse limits, or telemetry payload/retention escapes.

Out of scope:

- Issues that require `-y`, `/yes`, "Allow always", or a modified local copy
  that removes approval gates.
- Code execution by plugins the user explicitly approved or installed in the
  trusted user plugin directory. Plugins are arbitrary Python code.
- Prompt-injection content in files or websites that the user chooses to read,
  unless it bypasses an approval gate or leaks credentials.
- Model output quality, Puter account billing/credits, or upstream Puter API
  availability.
- Cloudflare account configuration, DNS, or secrets management outside this
  repository. Deployment must provision the `ACCOUNTS` Durable Object binding
  and server secrets described in `worker/README.md`.

## Security model

- **Plugins**: plugins run in-process with the user's permissions. User
  plugins in `~/.config/toren/plugins` are trusted. Project plugins in
  `.toren/plugins` require explicit approval stored in
  `~/.config/toren/plugin-trust.json` (mode `0600`), tied to the resolved path
  and SHA-256 digest. Content changes invalidate approval. Symlinks escaping
  the plugin directory are ignored. There is no sandbox.
- **MCP servers**: MCP servers run as child processes with the user's
  permissions and are connected over stdio. Each server must be explicitly
  added (`toren mcp add` or the `mcp_add_server` tool) and is persisted in the
  Toren config (mode `0600`). Every MCP tool call goes through the normal
  approval prompt unless `/yes` or `-y` is active. Only connect to servers you
  trust; there is no sandbox.
- **Local proxy**: `puter-proxy` binds to `127.0.0.1`, validates `Host`, rejects
  unknown `Origin` headers, and requires a random local token stored in
  `~/.config/puter/proxy-token` (mode `0600`) or `PUTER_PROXY_API_KEY`. Default
  limits are a 2 MiB streaming request body, 4 concurrent requests, and a 120
  second upstream timeout. `GET /health` is public.
- **Updates and installs**: archive downloads require HTTPS and a valid Ed25519
  detached `.sig` verified against the pinned release public key before
  extraction. The checksum of an archive fetched from the same source is not a
  trust root. Signing keys are kept offline and never committed or stored in
  CI. See "Release signing" in `README.md`.
- **Toren AI worker**: account data, sessions, email indexes, consent records,
  and telemetry are encrypted at rest with purpose-specific keys derived from
  `DATA_KEY`. Password hashing uses PBKDF2-SHA256. Quota reservations, auth rate
  limits, telemetry rate limits, and signup email claims require the
  transactional `ACCOUNTS` Durable Object binding and fail closed without it.
  Signup and signin have per-IP limits, signin has per-account lockout, and
  optional Turnstile verification is available for signup. Telemetry is
  opt-in, schema-limited, retention-limited, and rate limited.

## Handling secrets

- Tokens belong in `PUTER_TOKEN` / `PUTER_AUTH_TOKEN` or the token file
  (`PUTER_TOKEN_FILE`, default `~/.config/puter/token`) with mode `0600`.
  `toren login` writes the file with that mode. Never commit tokens;
  `.gitignore` excludes common token, config, and session paths.
- The local proxy token belongs in `~/.config/puter/proxy-token` (mode `0600`),
  `PUTER_PROXY_TOKEN_FILE`, or `PUTER_PROXY_API_KEY`. Do not expose it to
  browser pages or commit it.
- The release signing private key belongs in an offline file such as
  `~/.config/toren/release-signing-key.hex` with mode `0600`. Never put it in
  the repository, release assets, CI variables, or logs.
- Worker secrets (`DATA_KEY`, `TOKENROUTER_API_KEYS`, `TELEMETRY_KEY`,
  `TURNSTILE_SECRET`) belong in Cloudflare Worker secrets, never in
  `wrangler.toml` or client code.
- Session files under `~/.config/toren/sessions` may contain prompts, tool
  output, and file contents. Treat them as sensitive user data.
- The telemetry installation id at `~/.config/toren/install-id` is not a
  credential, but it is a stable pseudonymous identifier. Delete it to reset.
- If you accidentally commit a token or key, revoke/rotate it immediately.
  Deleting the commit is not enough once it has been pushed or copied.
