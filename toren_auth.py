#!/usr/bin/env python3
"""Browser-based Puter authentication for Toren CLI.

`toren login` (and the `/login` command) starts a one-shot HTTP server bound to
127.0.0.1, opens a localhost page that loads Puter.js, and waits for the user
to finish Puter's sign-in window. The page sends the resulting auth token to
the local server over loopback; Toren then stores it atomically in
``~/.config/puter/token`` with mode 0600.

Security properties:
- The server listens on 127.0.0.1 only, on an ephemeral port by default.
- Every request must carry a loopback Host header (blocks DNS rebinding).
- The token POST must come from the page's own localhost Origin and include a
  random per-run state value embedded in the page (blocks cross-site posts).
- The token is never placed in a URL, printed, or logged.

Standard library only. The browser page loads Puter.js from https://js.puter.com
and is the only part of Toren that needs network access during login.
"""

from __future__ import annotations

import html
import json
import os
import re
import secrets
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import IO, Callable

DEFAULT_TOKEN_PATH = "~/.config/puter/token"
MAX_TOKEN_LENGTH = 16384
MAX_BODY_BYTES = 65536

AMBER = "38;5;220"
AMBER_DIM = "38;5;178"
DIM = "2"
GREEN = "38;5;78"
RED = "38;5;203"


# ---------------------------------------------------------------------------
# Token file helpers
# ---------------------------------------------------------------------------


def resolve_token_path(token_file: str | None = None) -> str:
    """Return the absolute token path from argument, env, or default."""
    raw = token_file or os.environ.get("PUTER_TOKEN_FILE") or DEFAULT_TOKEN_PATH
    return os.path.abspath(os.path.expanduser(raw))


def display_path(path: str) -> str:
    """Shorten the user's home prefix to ``~`` for display."""
    home = os.path.abspath(os.path.expanduser("~"))
    target = os.path.abspath(path)
    if target == home:
        return "~"
    prefix = home + os.sep
    if target.startswith(prefix):
        return "~" + target[len(home):]
    return target


def clean_token(value: object) -> str | None:
    """Validate an opaque Puter auth token."""
    if not isinstance(value, str):
        return None
    token = value.strip()
    if not token or len(token) > MAX_TOKEN_LENGTH:
        return None
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in token):
        return None
    return token


def clean_username(value: object) -> str:
    """Sanitise a display-only username received from the login page."""
    if not isinstance(value, str):
        return ""
    text = "".join(
        ch for ch in value if ch >= " " and ord(ch) != 0x7F and ch not in "\u2028\u2029"
    )
    text = re.sub(r"\s+", " ", text).strip()
    return text[:80]


def save_puter_token(token: str, path: str | None = None) -> str:
    """Atomically write *token* to the token file with mode 0600."""
    cleaned = clean_token(token)
    if not cleaned:
        raise ValueError("invalid Puter token")
    target = resolve_token_path(path)
    parent = os.path.dirname(target) or "."
    os.makedirs(parent, mode=0o700, exist_ok=True)
    try:
        os.chmod(parent, 0o700)
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(prefix=".toren-token-", dir=parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(cleaned + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


# ---------------------------------------------------------------------------
# Localhost login page
# ---------------------------------------------------------------------------


FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
<rect width="32" height="32" rx="7" fill="#11100d"/>
<path d="M6 6h20v5H18v15h-4V11H6z" fill="#ffd166"/>
</svg>
"""


LOGIN_PAGE = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark">
  <meta name="toren-state" content="__TOREN_STATE__">
  <title>Sign in with Puter · Toren CLI</title>
  <link rel="icon" href="/favicon.svg" type="image/svg+xml">
  <style>
    :root {
      --amber: #ffd166;
      --amber-2: #d7af5f;
      --amber-3: #9a7d4d;
      --green: #8bd88b;
      --red: #ff9484;
      --text: #ece6da;
      --muted: #9d978d;
      --faint: #746f66;
      --panel: #11100d;
      --border: rgba(255, 209, 102, 0.22);
      --sans: "DejaVu Sans", "Liberation Sans", system-ui, -apple-system, "Segoe UI", sans-serif;
      --mono: "DejaVu Sans Mono", "Liberation Mono", "SFMono-Regular", Menlo, Consolas, monospace;
    }
    * { box-sizing: border-box; }
    html, body { min-height: 100%; }
    body {
      margin: 0;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 28px 16px;
      color: var(--text);
      font-family: var(--sans);
      -webkit-font-smoothing: antialiased;
      background:
        radial-gradient(820px 520px at 10% 4%, rgba(255, 196, 84, 0.14), transparent 64%),
        radial-gradient(760px 540px at 94% 100%, rgba(194, 112, 46, 0.11), transparent 68%),
        linear-gradient(155deg, #0d0c0a 0%, #080807 50%, #0b0907 100%);
      overflow-x: hidden;
    }
    body::before {
      content: "";
      position: fixed;
      inset: 0;
      pointer-events: none;
      background-image:
        linear-gradient(rgba(255, 255, 255, 0.022) 1px, transparent 1px),
        linear-gradient(90deg, rgba(255, 255, 255, 0.022) 1px, transparent 1px);
      background-size: 44px 44px;
      -webkit-mask-image: radial-gradient(ellipse at center, black 15%, transparent 76%);
      mask-image: radial-gradient(ellipse at center, black 15%, transparent 76%);
    }
    .shell {
      position: relative;
      width: min(580px, 100%);
      animation: rise 0.55s cubic-bezier(0.2, 0.8, 0.2, 1) both;
    }
    @keyframes rise {
      from { opacity: 0; transform: translateY(10px) scale(0.992); }
      to { opacity: 1; transform: translateY(0) scale(1); }
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 0 4px 14px;
      font-family: var(--mono);
    }
    .mark {
      width: 42px;
      height: 22px;
      flex: none;
      filter: drop-shadow(0 4px 10px rgba(0, 0, 0, 0.4));
    }
    .brand-name {
      color: var(--amber);
      font-size: 17px;
      font-weight: 700;
      letter-spacing: 0.005em;
      white-space: nowrap;
    }
    .brand-name .diamond {
      color: var(--amber-2);
      margin-right: 0.6ch;
    }
    .brand-name .cli {
      color: var(--amber-2);
      font-weight: 400;
      margin-left: 0.6ch;
    }
    .brand-tag {
      margin-left: auto;
      color: var(--faint);
      font-size: 11px;
      letter-spacing: 0.1em;
      text-transform: uppercase;
      white-space: nowrap;
    }
    .card {
      position: relative;
      padding: 32px 36px 24px;
      border: 1px solid var(--border);
      border-radius: 16px;
      background:
        radial-gradient(420px 200px at 50% 0%, rgba(255, 196, 84, 0.04), transparent 72%),
        linear-gradient(180deg, #15130f 0%, #100f0c 100%);
      box-shadow:
        0 34px 90px rgba(0, 0, 0, 0.72),
        0 10px 28px rgba(0, 0, 0, 0.46),
        0 0 0 1px rgba(0, 0, 0, 0.55),
        0 0 80px rgba(255, 176, 70, 0.055);
      overflow: hidden;
    }
    .card::before {
      content: "";
      position: absolute;
      top: 0;
      left: 12%;
      right: 12%;
      height: 1px;
      background: linear-gradient(90deg, transparent, rgba(255, 209, 102, 0.55), transparent);
      opacity: 0.55;
    }
    .eyebrow {
      color: var(--amber-3);
      font-family: var(--mono);
      font-size: 11.5px;
      font-weight: 700;
      letter-spacing: 0.13em;
      text-transform: uppercase;
      margin-bottom: 10px;
    }
    h1 {
      margin: 0 0 10px;
      font-size: clamp(25px, 4vw, 31px);
      line-height: 1.15;
      letter-spacing: -0.022em;
      color: #fff5df;
      font-weight: 700;
    }
    .lede {
      margin: 0 0 21px;
      color: var(--muted);
      font-size: 14.5px;
      line-height: 1.58;
      max-width: 48ch;
    }
    .steps {
      display: grid;
      gap: 9px;
      margin: 0 0 24px;
      padding: 15px 16px;
      border: 1px solid rgba(255, 255, 255, 0.055);
      border-radius: 10px;
      background: rgba(0, 0, 0, 0.18);
    }
    .step {
      display: flex;
      align-items: baseline;
      gap: 10px;
      color: #b7b1a6;
      font-size: 13.5px;
      line-height: 1.45;
    }
    .step strong { color: var(--text); font-weight: 700; }
    .step .n {
      flex: none;
      width: 21px;
      height: 21px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      border: 1px solid rgba(255, 209, 102, 0.28);
      border-radius: 50%;
      color: var(--amber);
      font-family: var(--mono);
      font-size: 11px;
      font-weight: 700;
      transform: translateY(2px);
    }
    .signin {
      position: relative;
      width: 100%;
      height: 52px;
      padding: 0 20px;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 10px;
      border: 1px solid #f0c35c;
      border-radius: 10px;
      background: linear-gradient(180deg, #ffd97a 0%, #f6c453 100%);
      color: #1b1508;
      font-family: var(--sans);
      font-size: 15.5px;
      font-weight: 700;
      letter-spacing: -0.005em;
      cursor: pointer;
      box-shadow:
        0 10px 28px rgba(255, 186, 62, 0.2),
        inset 0 1px 0 rgba(255, 255, 255, 0.45);
      transition: transform 0.14s ease, box-shadow 0.14s ease, filter 0.14s ease;
    }
    .signin:hover:not(:disabled) {
      filter: brightness(1.045);
      transform: translateY(-1px);
      box-shadow:
        0 14px 34px rgba(255, 186, 62, 0.26),
        inset 0 1px 0 rgba(255, 255, 255, 0.5);
    }
    .signin:active:not(:disabled) { transform: translateY(0.5px) scale(0.997); }
    .signin:focus-visible {
      outline: 2px solid #fff5df;
      outline-offset: 3px;
    }
    .signin:disabled { cursor: progress; filter: saturate(0.85) brightness(0.94); }
    .signin .arrow { font-family: var(--mono); font-weight: 400; transform: translateY(-1px); }
    .signin .ring {
      display: none;
      width: 15px;
      height: 15px;
      border: 2px solid rgba(27, 21, 8, 0.22);
      border-top-color: #1b1508;
      border-right-color: #1b1508;
      border-radius: 50%;
      animation: spin 0.8s linear infinite;
    }
    .signin.loading .ring { display: inline-block; }
    .signin.loading .arrow { display: none; }
    @keyframes spin { to { transform: rotate(360deg); } }
    .status {
      display: flex;
      align-items: center;
      gap: 9px;
      margin-top: 13px;
      color: var(--amber-2);
      font-family: var(--mono);
      font-size: 12.5px;
      line-height: 1.5;
    }
    .status[hidden] { display: none; }
    .status-ring {
      flex: none;
      width: 12px;
      height: 12px;
      border: 1.8px solid rgba(255, 209, 102, 0.2);
      border-top-color: var(--amber);
      border-right-color: var(--amber);
      border-radius: 50%;
      animation: spin 0.85s linear infinite;
    }
    .error {
      margin-top: 13px;
      padding: 11px 13px;
      border: 1px solid rgba(255, 148, 132, 0.28);
      border-radius: 8px;
      background: rgba(120, 40, 28, 0.16);
      color: #ffb6aa;
      font-size: 13px;
      line-height: 1.5;
    }
    .error[hidden] { display: none; }
    .success {
      display: flex;
      align-items: flex-start;
      gap: 14px;
      padding: 16px;
      border: 1px solid rgba(139, 216, 139, 0.3);
      border-radius: 11px;
      background: rgba(72, 120, 64, 0.13);
      animation: pop 0.36s cubic-bezier(0.2, 0.9, 0.25, 1.15) both;
    }
    .success[hidden] { display: none; }
    @keyframes pop {
      from { opacity: 0; transform: scale(0.975) translateY(4px); }
      to { opacity: 1; transform: scale(1) translateY(0); }
    }
    .check {
      flex: none;
      width: 30px;
      height: 30px;
      display: flex;
      align-items: center;
      justify-content: center;
      border-radius: 50%;
      background: rgba(139, 216, 139, 0.16);
      border: 1px solid rgba(139, 216, 139, 0.45);
      color: var(--green);
      font-family: var(--mono);
      font-size: 16px;
      font-weight: 700;
      box-shadow: 0 0 18px rgba(139, 216, 139, 0.14);
    }
    .success-title {
      color: #f1ffe9;
      font-size: 15px;
      font-weight: 700;
      line-height: 1.35;
      overflow-wrap: anywhere;
    }
    .success-sub {
      margin-top: 4px;
      color: #a9b6a2;
      font-size: 13px;
      line-height: 1.55;
    }
    .success-sub code {
      color: var(--amber-2);
      font-family: var(--mono);
      font-size: 12px;
      overflow-wrap: anywhere;
    }
    .card.done .steps,
    .card.done .lede { opacity: 0.55; }
    .steps, .lede { transition: opacity 0.3s ease; }
    .trust {
      display: flex;
      align-items: center;
      gap: 8px;
      margin-top: 20px;
      padding-top: 15px;
      border-top: 1px solid rgba(255, 255, 255, 0.055);
      color: var(--faint);
      font-family: var(--mono);
      font-size: 11.5px;
      line-height: 1.45;
    }
    .trust .dot {
      flex: none;
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: var(--green);
      box-shadow: 0 0 8px rgba(139, 216, 139, 0.55);
    }
    .foot {
      display: flex;
      justify-content: center;
      align-items: center;
      gap: 8px;
      padding-top: 15px;
      color: #5d5850;
      font-family: var(--mono);
      font-size: 11.5px;
    }
    .foot .sep { color: #403c36; }
    .foot .puter { color: #807a70; }
    @media (max-width: 520px) {
      body { padding: 16px 10px; align-items: flex-start; }
      .card { padding: 25px 20px 20px; border-radius: 14px; }
      .brand-tag { display: none; }
      .lede { font-size: 14px; }
    }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after {
        animation-duration: 0.001ms !important;
        animation-iteration-count: 1 !important;
        transition-duration: 0.001ms !important;
      }
    }
  </style>
</head>
<body>
  <main class="shell">
    <header class="brand">
      <svg class="mark" viewBox="0 0 30 15" aria-hidden="true" shape-rendering="crispEdges">
        <path d="M0 0h30v4H17v11h-4V4H0z" fill="#8a857d"/>
      </svg>
      <span class="brand-name"><span class="diamond">◆</span>toren<span class="cli">cli</span></span>
      <span class="brand-tag">Puter authentication</span>
    </header>

    <section class="card" id="card" aria-labelledby="title">
      <div class="eyebrow">Account login</div>
      <h1 id="title">Sign in with Puter</h1>
      <p class="lede">Connect your Puter account so Toren can use its models. Authentication happens in Puter's own sign-in window, so no token needs to be pasted into the terminal.</p>

      <div class="steps" aria-label="How it works">
        <div class="step"><span class="n">1</span><span>Click <strong>Sign in with Puter</strong> below.</span></div>
        <div class="step"><span class="n">2</span><span>Sign in or create an account in the Puter window.</span></div>
        <div class="step"><span class="n">3</span><span>Return here. Toren saves the token automatically.</span></div>
      </div>

      <button class="signin" id="signin" type="button" autofocus>
        <span class="ring" aria-hidden="true"></span>
        <span class="label" id="signin-label">Sign in with Puter</span>
        <span class="arrow" aria-hidden="true">→</span>
      </button>

      <div class="status" id="status" hidden role="status" aria-live="polite">
        <span class="status-ring" aria-hidden="true"></span>
        <span id="status-text"></span>
      </div>
      <div class="error" id="error" hidden role="alert"></div>

      <div class="success" id="success" hidden>
        <div class="check" aria-hidden="true">✓</div>
        <div>
          <div class="success-title" id="success-title">Signed in to Puter</div>
          <div class="success-sub">Token saved to <code id="token-path">__TOREN_TOKEN_PATH__</code> (mode 600). You can close this tab and return to your terminal.</div>
        </div>
      </div>

      <div class="trust">
        <span class="dot" aria-hidden="true"></span>
        <span>Localhost only · served by Toren on 127.0.0.1:__TOREN_PORT__</span>
      </div>
    </section>

    <footer class="foot">
      <span>toren login</span>
      <span class="sep">·</span>
      <span>Powered by <span class="puter">Puter.js</span></span>
    </footer>
  </main>

  <script src="https://js.puter.com/v2/"></script>
  <script>
    (function () {
      "use strict";

      var meta = document.querySelector('meta[name="toren-state"]');
      var STATE = meta ? meta.getAttribute("content") || "" : "";
      var btn = document.getElementById("signin");
      var btnLabel = document.getElementById("signin-label");
      var statusBox = document.getElementById("status");
      var statusText = document.getElementById("status-text");
      var errorBox = document.getElementById("error");
      var successBox = document.getElementById("success");
      var successTitle = document.getElementById("success-title");
      var card = document.getElementById("card");
      var busy = false;
      var done = false;

      function setBusy(value) {
        busy = value;
        btn.disabled = value;
        btn.classList.toggle("loading", value);
        btnLabel.textContent = value ? "Waiting for Puter…" : "Sign in with Puter";
      }

      function showStatus(text) {
        statusText.textContent = text;
        statusBox.hidden = false;
      }

      function hideStatus() {
        statusBox.hidden = true;
        statusText.textContent = "";
      }

      function showError(message) {
        errorBox.textContent = message;
        errorBox.hidden = false;
      }

      function hideError() {
        errorBox.hidden = true;
        errorBox.textContent = "";
      }

      function friendlyError(err) {
        if (!err) return "Sign-in failed. Please try again.";
        if (typeof err === "string") return err;
        var code = err.error || err.code || "";
        var messages = {
          popup_blocked: "Your browser blocked the Puter sign-in window. Allow popups for this page, then try again.",
          auth_window_closed: "The Puter sign-in window was closed before authentication finished. Try again whenever you are ready.",
          unsupported_origin: "Puter could not verify this localhost page. Open http://localhost:__TOREN_PORT__/ in a normal browser window and try again.",
          not_available_in_app: "Puter sign-in is not available inside this context. Open http://localhost:__TOREN_PORT__/ directly in your browser.",
          auth_timeout: "Puter sign-in timed out. Please try again."
        };
        if (code && messages[code]) return messages[code];
        var detail = err.msg || err.message || code;
        return detail ? String(detail) : "Sign-in failed. Please try again.";
      }

      function puterReady() {
        return typeof window.puter !== "undefined" &&
          window.puter &&
          window.puter.auth &&
          typeof window.puter.auth.signIn === "function";
      }

      async function beginSignIn() {
        if (busy || done) return;
        hideError();
        if (!puterReady()) {
          showError("Puter.js did not load. Check your internet connection, then reload this page.");
          return;
        }
        setBusy(true);
        showStatus("Opening the Puter sign-in window…");
        try {
          var result = await window.puter.auth.signIn({ request_auth: true });
          if (result && result.success === false) throw result;
          var token = (result && typeof result.token === "string" && result.token) ||
            (window.puter && typeof window.puter.authToken === "string" ? window.puter.authToken : "");
          if (!token) throw { message: "Puter did not return an auth token. Please try again." };

          var username = result && typeof result.username === "string" ? result.username : "";
          if (!username) {
            try {
              var user = await window.puter.auth.getUser();
              if (user && typeof user.username === "string") username = user.username;
            } catch (_) {}
          }

          showStatus("Finishing sign-in with Toren…");
          var response = await fetch("/api/token", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ state: STATE, token: token, username: username })
          });
          var data = {};
          try { data = await response.json(); } catch (_) {}
          if (!response.ok || !data.ok) {
            throw { message: data.error || "Toren could not save the token. Check your terminal and try again." };
          }

          done = true;
          hideStatus();
          hideError();
          btn.hidden = true;
          btn.disabled = true;
          card.classList.add("done");
          successTitle.textContent = username ? "Signed in as " + username : "Signed in to Puter";
          successBox.hidden = false;
          document.title = "Signed in · Toren CLI";
          successBox.setAttribute("tabindex", "-1");
          successBox.focus();
        } catch (err) {
          done = false;
          setBusy(false);
          hideStatus();
          showError(friendlyError(err));
        }
      }

      btn.addEventListener("click", beginSignIn);
      btn.addEventListener("keydown", function (event) {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          beginSignIn();
        }
      });
    })();
  </script>
</body>
</html>
"""


def render_login_page(state: str, port: int, token_path: str) -> str:
    """Render the localhost login page with per-run values injected."""
    return (
        LOGIN_PAGE.replace("__TOREN_STATE__", html.escape(state, quote=True))
        .replace("__TOREN_TOKEN_PATH__", html.escape(display_path(token_path)))
        .replace("__TOREN_PORT__", str(int(port)))
    )


# ---------------------------------------------------------------------------
# Localhost callback server
# ---------------------------------------------------------------------------


class _LoginServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, port: int, state: str, token_path: str) -> None:
        self.state = state
        self.token_path = token_path
        self.result: dict = {
            "event": threading.Event(),
            "token": None,
            "username": "",
        }
        super().__init__(("127.0.0.1", port), _LoginHandler)


class _LoginHandler(BaseHTTPRequestHandler):
    server_version = "TorenLogin/1.0"
    sys_version = ""
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003 - stdlib hook
        """Keep request URLs and tokens out of logs."""
        return

    # -- helpers ---------------------------------------------------------

    @property
    def _login_server(self) -> _LoginServer:
        return self.server  # type: ignore[return-value]

    @property
    def _port(self) -> int:
        return int(self.server.server_address[1])

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        port = self._port
        return host in {
            f"localhost:{port}",
            f"127.0.0.1:{port}",
            "localhost",
            "127.0.0.1",
        }

    def _origin_ok(self) -> bool:
        origin = (self.headers.get("Origin") or "").strip().lower()
        port = self._port
        return origin in {f"http://localhost:{port}", f"http://127.0.0.1:{port}"}

    def _send(
        self,
        status: int,
        content_type: str,
        body: bytes,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            for key, value in (extra_headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if body:
                self.wfile.write(body)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self._send(status, "application/json; charset=utf-8", body)

    def _error(self, status: int, message: str) -> None:
        self._send_json(status, {"ok": False, "error": message})

    # -- routes ----------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802 - stdlib hook
        if not self._host_ok():
            self._error(403, "Host not allowed.")
            return
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path in ("/", "/index.html"):
            page = render_login_page(
                self._login_server.state,
                self._port,
                self._login_server.token_path,
            )
            self._send(200, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        if parsed.path == "/favicon.svg":
            self._send(
                200,
                "image/svg+xml; charset=utf-8",
                FAVICON_SVG.encode("utf-8"),
            )
            return
        if parsed.path == "/favicon.ico":
            self._send(204, "image/x-icon", b"")
            return
        if parsed.path in ("/health", "/healthz"):
            self._send_json(200, {"ok": True, "service": "toren-login"})
            return
        self._error(404, "Not found.")

    def do_POST(self) -> None:  # noqa: N802 - stdlib hook
        if not self._host_ok():
            self._error(403, "Host not allowed.")
            return
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path != "/api/token":
            self._error(404, "Not found.")
            return
        if not self._origin_ok():
            self._error(403, "Origin not allowed.")
            return
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            self._error(400, "Invalid Content-Length.")
            return
        if length <= 0:
            self._error(400, "Empty request body.")
            return
        if length > MAX_BODY_BYTES:
            self._error(413, "Request body too large.")
            return
        try:
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, OSError):
            self._error(400, "Invalid JSON body.")
            return
        if not isinstance(data, dict):
            self._error(400, "Invalid JSON body.")
            return
        supplied = data.get("state")
        if not isinstance(supplied, str) or not secrets.compare_digest(
            supplied, self._login_server.state
        ):
            self._error(403, "Invalid login state.")
            return
        token = clean_token(data.get("token"))
        if not token:
            self._error(400, "Invalid or missing token.")
            return
        server = self._login_server
        if server.result.get("token"):
            self._error(409, "Login already completed.")
            return
        username = clean_username(data.get("username"))
        server.result["token"] = token
        server.result["username"] = username
        try:
            self._send_json(200, {"ok": True, "username": username})
        finally:
            server.result["event"].set()


# ---------------------------------------------------------------------------
# Terminal output and flow
# ---------------------------------------------------------------------------


def _paint(text: str, color: str | None, stream: IO[str]) -> str:
    if not color or os.environ.get("NO_COLOR"):
        return text
    try:
        is_tty = bool(stream.isatty())
    except Exception:
        is_tty = False
    if not is_tty:
        return text
    return f"\x1b[{color}m{text}\x1b[0m"


def _say(stream: IO[str], text: str = "", color: str | None = None) -> None:
    print(_paint(text, color, stream), file=stream, flush=True)


def login_puter(
    port: int = 0,
    open_browser: bool = True,
    timeout: int = 300,
    token_file: str | None = None,
    stream: IO[str] | None = None,
    notify: Callable[[str, dict], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> int:
    """Run the localhost Puter login flow and save the token.

    Returns 0 on success, 1 on failure or timeout, 2 on invalid arguments,
    and 130 when cancelled with Ctrl+C or *cancel_event*.

    When *notify* is given, terminal output is replaced by events:
    ``opening`` (url, browser), ``waiting`` (timeout), ``success``
    (username, path), ``cancelled``, and ``error`` (message).
    """
    out = stream or sys.stdout

    def emit(kind: str, **data) -> None:
        if notify is not None:
            try:
                notify(kind, data)
            except Exception:
                pass

    def fail(message: str, hint: str = "", code: int = 1) -> int:
        if notify is not None:
            text = f"{message} {hint}".strip()
            emit("error", message=text)
        else:
            _say(out, f"  ! {message}", RED)
            if hint:
                _say(out, f"    {hint}")
        return code

    def cancelled() -> int:
        if notify is not None:
            emit("cancelled")
        else:
            _say(out)
            _say(out, "  ! Login cancelled.", RED)
            _say(out, "    No token was saved.")
        return 130

    try:
        port = int(port)
        timeout = int(timeout)
    except (TypeError, ValueError):
        return fail("invalid port or timeout", code=2)
    if port < 0 or port > 65535:
        return fail("port must be between 0 and 65535", code=2)
    if timeout <= 0:
        return fail("timeout must be greater than 0 seconds", code=2)

    target = resolve_token_path(token_file)
    state = secrets.token_urlsafe(32)
    try:
        server = _LoginServer(port, state, target)
    except OSError as exc:
        return fail(f"could not listen on 127.0.0.1:{port}: {exc}")
    actual_port = int(server.server_address[1])
    url = f"http://localhost:{actual_port}/"

    if notify is None:
        _say(out)
        _say(out, "  ◆ toren login", AMBER)
        _say(out)

    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.1},
        name="toren-login",
        daemon=True,
    )
    thread.start()
    try:
        opened = False
        if open_browser:
            if notify is None:
                _say(out, f"  Opening {url} in your browser…")
            try:
                opened = bool(webbrowser.open(url, new=2, autoraise=True))
            except Exception:
                opened = False
        emit("opening", url=url, browser=opened)
        if notify is None:
            if open_browser and opened:
                _say(out, f"  If it doesn't open, visit {url}", DIM)
            elif open_browser:
                _say(out, "  Could not launch a browser automatically.", AMBER_DIM)
                _say(out, f"  Open this URL in your browser: {url}")
            else:
                _say(out, f"  Open this URL in your browser: {url}")
            _say(out)
            _say(out, "  Sign in with your Puter account in the browser window.")
            _say(
                out,
                f"  Waiting for authentication… (Ctrl+C to cancel, timeout {timeout}s)",
                DIM,
            )
            _say(out)
        emit("waiting", timeout=timeout)

        deadline = time.monotonic() + timeout
        while not server.result["event"].wait(0.15):
            if cancel_event is not None and cancel_event.is_set():
                return cancelled()
            if time.monotonic() >= deadline:
                return fail(
                    f"Login timed out after {timeout}s.",
                    "Run `toren login` to try again.",
                )
        # Give the browser a moment to receive the success response before the
        # localhost server shuts down.
        time.sleep(0.18)
    except KeyboardInterrupt:
        return cancelled()
    finally:
        try:
            server.shutdown()
        except Exception:
            pass
        try:
            server.server_close()
        except Exception:
            pass
        thread.join(timeout=2)

    token = clean_token(server.result.get("token"))
    if not token:
        return fail("No token received from Puter.")
    try:
        saved = save_puter_token(token, target)
    except (OSError, ValueError) as exc:
        return fail(f"Could not save token to {display_path(target)}: {exc}")

    username = clean_username(server.result.get("username"))
    emit("success", username=username, path=display_path(saved))
    if notify is None:
        if username:
            _say(out, f"  ✓ Signed in as {username}", GREEN)
        else:
            _say(out, "  ✓ Signed in to Puter", GREEN)
        _say(out, f"  ✓ Token saved to {display_path(saved)} (mode 600)", GREEN)
        _say(out)
        _say(out, "  Run `toren` to start a session.")
    return 0


if __name__ == "__main__":  # pragma: no cover - convenience entry point
    raise SystemExit(login_puter())
