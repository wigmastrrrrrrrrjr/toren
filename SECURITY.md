# Security Policy

Toren CLI handles local files, shell commands, and model credentials, so
security reports are taken seriously.

## Supported versions

Only the latest commit on `main` is supported with security fixes. Toren is
pre-1.0 software; there are no maintained release branches yet.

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

- Leakage of Puter tokens or other credentials by the CLI, proxy, TUI, logs,
  sessions, or demo.
- Approval bypasses that execute a tool without the expected user confirmation
  (for example, shell injection into an auto-run tool or parser confusion in
  inline `<|tool|>` tokens).
- Path traversal or sandbox escapes beyond the documented behavior. Note that
  Toren is **not** a sandbox: approved tools intentionally run with your user's
  privileges and can access files your user can access.
- The local proxy accepting or forwarding requests from other origins/hosts
  when bound to localhost.
- The `toren login` callback server accepting cross-origin token posts or
  exposing the token in URLs, logs, or output.

Out of scope:

- Issues that require `-y`, `/yes`, "Allow always", or a modified local copy
  that removes approval gates.
- Prompt-injection content in files or websites that the user chooses to read,
  unless it bypasses an approval gate or leaks credentials.
- Model output quality, Puter account billing/credits, or upstream Puter API
  availability.
- Vulnerabilities in the optional third-party tools used only to regenerate the
  demo (`websockets`, `imageio-ffmpeg`, Chromium).

## Handling secrets

- Tokens belong in `PUTER_TOKEN` / `PUTER_AUTH_TOKEN` or the token file
  (`PUTER_TOKEN_FILE`, default `~/.config/puter/token`) with mode `0600`.
  `toren login` writes the file with that mode. Never commit tokens;
  `.gitignore` excludes common token, config, and session paths.
- Session files under `~/.config/toren/sessions` may contain prompts, tool
  output, and file contents. Treat them as sensitive user data.
- If you accidentally commit a token, revoke/rotate it immediately. Deleting
  the commit is not enough once it has been pushed or copied.
