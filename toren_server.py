"""Headless Toren server for web and desktop clients.

Runs a small stdlib HTTP server that serves a chat web UI and proxies chat
requests to a Toren-compatible OpenAI endpoint. It can be run headless on
Linux or Windows for testing and as the backend for the desktop app.

Usage:
    python3 toren_server.py [--host 127.0.0.1] [--port 8790] [--base URL]
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import socketserver
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_BASE = os.environ.get("TOREN_PROXY_URL", "https://toren-ai.csomeone301.workers.dev/v1")
STATIC_DIR = Path(__file__).resolve().parent / "web"
MAX_BODY_BYTES = 4 * 1024 * 1024
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow upstream redirects, so bearer tokens cannot leak."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect())


def _validate_base_url(base: str) -> str:
    parsed = urlsplit(str(base or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("backend URL must be an http(s) URL")
    if parsed.scheme == "http" and (parsed.hostname or "").lower() not in LOOPBACK_HOSTS:
        raise ValueError("plain HTTP backend URLs are only allowed for loopback hosts")
    return str(base).strip()


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    def _send_json(self, status: int, data) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _host_parts(self, value: str) -> tuple[str, int | None]:
        try:
            parsed = urlsplit("//" + value)
            return (parsed.hostname or "").lower(), parsed.port
        except ValueError:
            return "", None

    def _allowed_hosts(self) -> set[str] | None:
        return getattr(self.server, "allowed_hosts", None)

    def _host_ok(self) -> bool:
        allowed = self._allowed_hosts()
        if allowed is None:
            return True
        host, port = self._host_parts(self.headers.get("Host", ""))
        if not host or host not in allowed:
            return False
        server_port = getattr(self.server, "server_address", (None, None))[1]
        if port is not None and server_port and port != server_port:
            return False
        return True

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        origin = origin.strip()
        if not origin:
            return False
        try:
            parts = urlsplit(origin)
        except ValueError:
            return False
        if parts.scheme != "http" or parts.path not in ("", "/") or parts.query or parts.fragment:
            return False
        host = (parts.hostname or "").lower()
        host_header, host_header_port = self._host_parts(self.headers.get("Host", ""))
        if not host or not host_header or host != host_header:
            return False
        if parts.port is not None and host_header_port is not None and parts.port != host_header_port:
            return False
        return True

    def do_GET(self):
        if not self._host_ok():
            self.send_error(403, "forbidden host")
            return
        super().do_GET()

    def do_HEAD(self):
        if not self._host_ok():
            self.send_error(403, "forbidden host")
            return
        super().do_HEAD()

    def do_POST(self):
        if not self._host_ok():
            self.send_error(403, "forbidden host")
            return
        path = self.path.split("?", 1)[0].rstrip("/")
        if path != "/api/chat":
            self.send_error(404)
            return
        if not self._origin_ok():
            self.send_error(403, "forbidden origin")
            return
        content_type = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            self.close_connection = True
            self.send_error(415, "Content-Type must be application/json")
            return
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            self.close_connection = True
            self.send_error(400, "invalid Content-Length")
            return
        if length < 0:
            self.close_connection = True
            self.send_error(400, "invalid Content-Length")
            return
        if length > MAX_BODY_BYTES:
            self.close_connection = True
            self.send_error(413, "payload too large")
            return
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.send_error(400, "invalid json")
            return
        if not isinstance(data, dict):
            self._send_json(400, {"error": "request body must be a JSON object"})
            return
        messages = data.get("messages", [])
        if not isinstance(messages, list):
            self._send_json(400, {"error": "messages must be a list"})
            return
        model = data.get("model") or os.environ.get("TOREN_MODEL", "deepseek/deepseek-v4.1-flash-1214-free")
        token = data.get("token") or os.environ.get("TOREN_API_KEY", "")
        if not isinstance(model, str) or not model.strip() or len(model) > 200:
            self._send_json(400, {"error": "invalid model"})
            return
        if not isinstance(token, str) or len(token) > 8192:
            self._send_json(400, {"error": "invalid token"})
            return
        base = self.server.base_url.rstrip("/")
        payload = {
            "model": model.strip(),
            "messages": messages,
            "stream": False,
        }
        req = urllib.request.Request(
            base + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "toren-server/2.1.0",
            },
        )
        try:
            with _OPENER.open(req, timeout=120) as resp:
                body = resp.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ValueError("upstream response is too large")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass
        except urllib.error.HTTPError as exc:
            if 300 <= exc.code < 400:
                self._send_json(502, {"error": "upstream redirect rejected"})
                return
            try:
                body = exc.read(MAX_BODY_BYTES + 1)
            except Exception:
                body = b""
            if not body or len(body) > MAX_BODY_BYTES:
                body = json.dumps({"error": f"upstream returned HTTP {exc.code}"}).encode("utf-8")
            self.send_response(exc.code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass
        except Exception as exc:
            self._send_json(502, {"error": str(exc)})

    def log_message(self, *args):
        return


class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--base", default=DEFAULT_BASE)
    args = parser.parse_args()
    try:
        base_url = _validate_base_url(args.base)
    except ValueError as exc:
        parser.error(str(exc))
    bind_host = str(args.host or "").strip().lower()
    if bind_host in ("127.0.0.1", "localhost"):
        allowed_hosts = set(LOOPBACK_HOSTS)
    elif bind_host in ("::1", "[::1]"):
        allowed_hosts = {"::1", "localhost"}
    elif bind_host in ("0.0.0.0", "::", ""):
        allowed_hosts = None
        print("Warning: listening on a non-loopback address; the server has no authentication.", file=sys.stderr)
    else:
        allowed_hosts = {bind_host, "localhost"}
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    (STATIC_DIR / "index.html").write_text(WEB_HTML, encoding="utf-8")
    server = ThreadedHTTPServer((args.host, args.port), Handler)
    server.base_url = base_url
    server.allowed_hosts = allowed_hosts
    print(f"Toren headless server listening on http://{args.host}:{args.port}")
    print(f"Backend: {base_url}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


WEB_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Toren Web</title>
<style>
  body { font-family: system-ui, sans-serif; margin: 0; background: #0b0a08; color: #f2ece1; }
  #app { max-width: 760px; margin: 0 auto; padding: 24px; }
  h1 { color: #ffd166; }
  #log { height: 60vh; overflow: auto; border: 1px solid #333; padding: 12px; border-radius: 8px; background: #141210; }
  .msg { margin: 8px 0; }
  .user { color: #ffd166; }
  .assistant { color: #f2ece1; }
  form { display: flex; gap: 8px; margin-top: 12px; }
  input, button { padding: 10px; border-radius: 6px; border: 1px solid #333; background: #141210; color: #f2ece1; }
  input { flex: 1; }
  button { cursor: pointer; background: #ffd166; color: #0b0a08; font-weight: 700; }
  .row { display: flex; gap: 8px; margin-bottom: 8px; }
  .row input { flex: 1; }
</style>
</head>
<body>
<div id="app">
  <h1>Toren Web</h1>
  <div class="row">
    <input id="token" placeholder="Toren AI session token (optional if TOREN_API_KEY set)" />
    <input id="model" value="deepseek/deepseek-v4.1-flash-1214-free" />
  </div>
  <div id="log"></div>
  <form id="form">
    <input id="input" placeholder="Message..." autocomplete="off" />
    <button type="submit">Send</button>
  </form>
</div>
<script>
  const log = document.getElementById('log');
  const messages = [];
  function add(role, text) {
    const div = document.createElement('div');
    div.className = 'msg ' + role;
    div.textContent = (role === 'user' ? 'you: ' : 'toren: ') + text;
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }
  document.getElementById('form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const input = document.getElementById('input');
    const text = input.value.trim();
    if (!text) return;
    input.value = '';
    add('user', text);
    messages.push({ role: 'user', content: text });
    const token = document.getElementById('token').value.trim();
    const model = document.getElementById('model').value.trim();
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ messages, token, model }),
    });
    const data = await res.json();
    const reply = data?.choices?.[0]?.message?.content || data?.error?.message || JSON.stringify(data);
    add('assistant', reply);
    messages.push({ role: 'assistant', content: reply });
  });
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
