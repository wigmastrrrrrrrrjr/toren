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
import threading
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_BASE = os.environ.get("TOREN_PROXY_URL", "https://toren-ai.csomeone301.workers.dev/v1")
STATIC_DIR = Path(__file__).resolve().parent / "web"


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    def do_POST(self):
        if self.path.rstrip("/") != "/api/chat":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            self.send_error(400, "invalid json")
            return
        base = self.server.base_url.rstrip("/")
        token = data.get("token") or os.environ.get("TOREN_API_KEY", "")
        payload = {
            "model": data.get("model") or os.environ.get("TOREN_MODEL", "deepseek/deepseek-v4.1-flash-1214-free"),
            "messages": data.get("messages", []),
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
            with urllib.request.urlopen(req, timeout=120) as resp:
                body = resp.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except urllib.error.HTTPError as exc:
            body = exc.read()
            self.send_response(exc.code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception as exc:
            body = json.dumps({"error": str(exc)}).encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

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
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    (STATIC_DIR / "index.html").write_text(WEB_HTML, encoding="utf-8")
    server = ThreadedHTTPServer((args.host, args.port), Handler)
    server.base_url = args.base
    print(f"Toren headless server listening on http://{args.host}:{args.port}")
    print(f"Backend: {args.base}")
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
