"""HTML/CSS viewer and live dashboard for Toren, rendered with Tessera.

Usage:
    toren view page.html          open an HTML file in the terminal viewer
    toren view https://...        fetch and render a page
    toren view page.html --dump   print plain rendered text and exit
    toren dashboard               interactive Toren workspace dashboard

The viewer is built entirely on the standard library and :mod:`tessera`.
"""

from __future__ import annotations

import html
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from typing import Any

from tessera import Application, Document, KeyEvent, MouseEvent, Screen, Style, get_theme, render_html, render_html_ansi
from tessera.theme import theme_names

MAX_SOURCE_BYTES = 2 * 1024 * 1024


class ViewError(RuntimeError):
    """User-facing error while loading or rendering a document."""


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def is_url(target: str) -> bool:
    parsed = urllib.parse.urlparse(str(target or "").strip())
    return parsed.scheme in ("http", "https")


def fetch_url(url: str, timeout: float = 20.0, max_bytes: int = MAX_SOURCE_BYTES) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "toren-view/2.0 (+https://github.com/wigmastrrrrrrrrjr/toren)",
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(max_bytes + 1)
            charset = response.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as exc:
        raise ViewError(f"HTTP {exc.code} while fetching {url}") from exc
    except urllib.error.URLError as exc:
        raise ViewError(f"Could not fetch {url}: {exc.reason}") from exc
    except Exception as exc:
        raise ViewError(f"Could not fetch {url}: {exc}") from exc
    if len(raw) > max_bytes:
        raise ViewError(f"{url} is larger than {max_bytes // 1024} KiB")
    return raw.decode(charset, errors="replace")


def load_source(target: str) -> tuple[str, str, str | None, str]:
    """Return ``(source, source_name, base_dir, fallback_title)`` for a target.

    ``target`` may be ``-`` (stdin), an http(s) URL, a file path, or raw HTML
    when it starts with ``<``.
    """
    target = str(target or "").strip()
    if not target:
        raise ViewError("no input document")
    if target == "-":
        source = sys.stdin.read(MAX_SOURCE_BYTES + 1)
        if len(source) > MAX_SOURCE_BYTES:
            raise ViewError("stdin document is too large")
        return source, "stdin", None, "stdin"
    if target.startswith("<"):
        return target, "inline.html", None, "HTML"
    if is_url(target):
        source = fetch_url(target)
        parsed = urllib.parse.urlparse(target)
        return source, target, None, parsed.netloc or target
    path = os.path.abspath(os.path.expanduser(target))
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_SOURCE_BYTES + 1)
    except OSError as exc:
        raise ViewError(f"Could not read {target}: {exc}") from exc
    if len(raw) > MAX_SOURCE_BYTES:
        raise ViewError(f"{target} is larger than {MAX_SOURCE_BYTES // 1024} KiB")
    source = raw.decode("utf-8", errors="replace")
    base_dir = os.path.dirname(path) or "."
    return source, target, base_dir, os.path.basename(path)


def resolve_theme(core: Any = None, theme: str | None = None) -> str:
    if theme:
        return get_theme(theme).name
    if core is not None:
        try:
            cfg = core.load_config()
            if cfg.get("theme"):
                return get_theme(cfg.get("theme")).name
        except Exception:
            pass
    return "minimal"


def render_target(
    target: str,
    width: int = 80,
    *,
    height: int | None = None,
    theme: str | None = None,
    core: Any = None,
    max_height: int = 4000,
    extra_css: str = "",
) -> Document:
    source, source_name, base_dir, _title = load_source(target)
    return render_html(
        source,
        width=width,
        height=height,
        theme=resolve_theme(core, theme),
        base_dir=base_dir,
        extra_css=extra_css,
        max_height=max_height,
        source_name=source_name,
    )


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

DASHBOARD_CSS = """
* { box-sizing: border-box; }
body { margin: 1 2; }
h1 { margin-top: 0; margin-bottom: 0; }
h2 { margin-top: 0; margin-bottom: 0; }
p { margin-top: 0; margin-bottom: 0; }
.banner { display: flex; justify-content: space-between; align-items: center; margin-bottom: 1; }
.brand { color: var(--toren-accent); bold: true; }
.tagline { color: var(--toren-muted); }
.grid { display: flex; gap: 2; margin-bottom: 1; }
.card { flex: 1; border: 1px solid #3b4252; border-radius: 6px; padding: 1 2; background: #1b202b; margin-bottom: 1; }
.card h2 { color: var(--toren-accent); margin-bottom: 0; }
.card-title { color: var(--toren-accent); bold: true; margin-bottom: 0; }
.muted { color: var(--toren-muted); }
.dim { color: #6b7280; }
.value { color: #f3f4f6; bold: true; }
.ok { color: #7ee787; }
.warn { color: #f0b429; }
.bad { color: #ff6b6b; }
.pill { background: #2a3140; color: #dbeafe; padding-left: 1; padding-right: 1; border-radius: 3px; margin-right: 1; }
.bar-outer { background: #2b3242; height: 1; width: 100%; }
.bar-fill { background: #f0b429; height: 1; }
.bar-good { background: #7ee787; }
.bar-warn { background: #f0b429; }
.bar-bad { background: #ff6b6b; }
table { width: 100%; margin-bottom: 0; }
th { color: var(--toren-accent); text-align: left; padding: 0 1 0 0; }
td { padding: 0 1 0 0; }
.kv td:first-child { color: var(--toren-muted); width: 16; }
.section { margin-top: 1; }
ul { margin-top: 0; margin-bottom: 0; padding-left: 2; }
li { margin: 0; }
.cmd { color: var(--toren-accent); }
.note { color: var(--toren-muted); margin-top: 1; }
"""


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _human_bytes(value: Any) -> str:
    try:
        size = float(value)
    except (TypeError, ValueError):
        return "0 B"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(size) < 1024 or unit == "TiB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} TiB"


def _bar(pct: float, width: int = 28, style_class: str = "") -> str:
    pct = max(0.0, min(100.0, float(pct)))
    filled = int(round(pct * width / 100.0))
    empty = max(0, width - filled)
    solid = "\u2588" * filled
    light = "\u2591" * empty
    return (
        f'<div class="bar-outer">'
        f'<span class="bar-fill {_esc(style_class)}">{solid}</span>'
        f'<span class="dim">{light}</span>'
        f"</div>"
    )


def _quota_html(quota: dict) -> str:
    rows: list[str] = []
    labels = (("hourly", "Hourly"), ("monthly", "Monthly"))
    for key, label in labels:
        entry = quota.get(key) if isinstance(quota, dict) else None
        if not isinstance(entry, dict) or not entry.get("limit"):
            continue
        limit = int(entry.get("limit") or 0)
        used = int(entry.get("used") or 0)
        remaining = int(entry.get("remaining") or max(0, limit - used))
        pct = (used * 100.0 / limit) if limit else 0.0
        cls = "bar-good" if pct < 65 else ("bar-warn" if pct < 85 else "bar-bad")
        rows.append(
            f'<tr><td class="muted">{_esc(label)}</td><td>{_bar(pct, 18, cls)}</td>'
            f'<td>{_esc(f"{remaining:,} / {limit:,}")}</td></tr>'
        )
    if not rows:
        rows.append('<tr><td class="muted" colspan="3">No quota data yet. Send a message or run `toren account`.</td></tr>')
    return '<table class="kv">' + "".join(rows) + "</table>"


def build_dashboard(core: Any, width: int = 100) -> str:
    """Build a self-contained HTML dashboard from Toren's live state."""
    state = getattr(core, "STATE", {}) or {}
    try:
        cfg = core.load_config()
    except Exception:
        cfg = {}
    now = time.strftime("%Y-%m-%d %H:%M")
    version = str(getattr(core, "VERSION", ""))
    model = str(state.get("model") or cfg.get("model") or "(not selected)")
    base = str(state.get("base") or cfg.get("proxy") or getattr(core, "DEFAULT_PROXY", ""))
    parsed = urllib.parse.urlparse(base)
    host = parsed.netloc or base or "(unknown)"
    cwd = str(state.get("cwd") or os.getcwd())
    theme = resolve_theme(core, cfg.get("theme") if isinstance(cfg, dict) else None)
    session = state.get("session") if isinstance(state.get("session"), dict) else {}
    session_title = str(session.get("title") or "untitled")
    session_id = str(session.get("id") or "-")
    history = state.get("history") if isinstance(state.get("history"), list) else []
    tokens = int(state.get("tokens") or 0)
    limit = int(state.get("limit") or 1)
    ctx_left = int(state.get("context") if state.get("context") is not None else (100 - min(100, tokens * 100 / max(1, limit))))
    used_pct = max(0.0, min(100.0, 100.0 - ctx_left))
    ctx_cls = "bar-good" if used_pct < 65 else ("bar-warn" if used_pct < 85 else "bar-bad")
    quota = state.get("quota") if isinstance(state.get("quota"), dict) else {}

    account = state.get("account")
    if not isinstance(account, dict):
        try:
            account = core.toren_account.load_account()
        except Exception:
            account = None
    if account:
        account_html = (
            f'<span class="ok">signed in</span> <span class="value">{_esc(account.get("email") or "")}</span>'
        )
    else:
        account_html = '<span class="warn">signed out</span> <span class="muted">run toren signup or toren signin</span>'

    try:
        sessions = core.list_sessions(limit=6)
    except Exception:
        sessions = []
    session_rows = []
    for item in sessions:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id") or "?")
        title = str(item.get("title") or "untitled")
        updated = str(item.get("updated") or "")[:16].replace("T", " ")
        count = len(item.get("history") or [])
        marker = '<span class="ok">active</span>' if sid == session_id else ""
        session_rows.append(
            f"<tr><td class='value'>{_esc(title[:38])}</td><td class='muted'>{_esc(sid)}</td>"
            f"<td>{_esc(updated)}</td><td>{count}</td><td>{marker}</td></tr>"
        )
    if not session_rows:
        session_rows.append('<tr><td class="muted" colspan="5">No saved sessions yet.</td></tr>')

    tool_names: list[str] = []
    try:
        for item in core.all_tools():
            name = item.get("name") if isinstance(item, dict) else ""
            if name:
                tool_names.append(str(name))
    except Exception:
        tool_names = [str(t.get("name")) for t in getattr(core, "TOOLS", []) if isinstance(t, dict)]
    plugin_names: list[str] = []
    try:
        plugin_names = [str(p.get("name") or "") for p in core.plugin_summary()]
    except Exception:
        plugin_names = []
    plugin_html = (
        ", ".join(f'<span class="pill">{_esc(name)}</span>' for name in plugin_names)
        if plugin_names
        else '<span class="muted">none loaded. Drop a .py file in .toren/plugins/ and call register(api).</span>'
    )
    theme_html = " ".join(
        f'<span class="pill">{_esc(name)}</span>' for name in theme_names()
    )
    checkpoint_count = 0
    try:
        checkpoint_count = len(core.list_checkpoints(limit=50))
    except Exception:
        checkpoint_count = 0

    tools_html = " ".join(f'<span class="pill">{_esc(name)}</span>' for name in tool_names)
    plugins_dir = os.path.join(cwd, ".toren", "plugins")
    cwd_name = os.path.basename(cwd.rstrip("/")) or cwd

    body = f"""
<div class="banner">
  <div><span class="brand">\u25c6 toren</span> <span class="tagline">workspace dashboard</span></div>
  <div class="muted">v{_esc(version)}  \u00b7  {_esc(now)}</div>
</div>
<div class="grid">
  <div class="card">
    <div class="card-title">Session</div>
    <div class="value">{_esc(session_title)}</div>
    <div class="muted">{_esc(session_id)}  \u00b7  {len(history)} context items</div>
    <div class="section muted">Workspace</div>
    <div class="value">{_esc(cwd_name)}</div>
    <div class="dim">{_esc(cwd)}</div>
  </div>
  <div class="card">
    <div class="card-title">Model and provider</div>
    <div class="value">{_esc(model)}</div>
    <div class="muted">{_esc(host)}</div>
    <div class="section muted">Toren AI account</div>
    <div>{account_html}</div>
    <div class="section muted">Interface theme</div>
    <div class="value">{_esc(theme)}</div>
  </div>
  <div class="card">
    <div class="card-title">Context window</div>
    <div class="muted">{_esc(f"{tokens:,} / {limit:,} estimated tokens  \u00b7  {ctx_left}% left")}</div>
    <div class="section">{_bar(used_pct, 28, ctx_cls)}</div>
    <div class="section muted">Quota</div>
    {_quota_html(quota)}
    <div class="section muted">Checkpoints: <span class="value">{checkpoint_count}</span></div>
  </div>
</div>
<div class="card">
  <div class="card-title">Recent sessions</div>
  <table>
    <tr><th>Title</th><th>ID</th><th>Updated</th><th>Items</th><th></th></tr>
    {''.join(session_rows)}
  </table>
</div>
<div class="grid">
  <div class="card">
    <div class="card-title">Toolbox <span class="muted">\u00b7 {len(tool_names)} tools</span></div>
    <div>{tools_html}</div>
    <div class="section muted">Plugins</div>
    <div>{plugin_html}</div>
    <div class="dim">plugin folder: {_esc(plugins_dir)}</div>
  </div>
  <div class="card">
    <div class="card-title">Quick commands</div>
    <table class="kv">
      <tr><td class="cmd">/theme</td><td>switch the TUI palette</td></tr>
      <tr><td class="cmd">/view [file]</td><td>open HTML/CSS or the dashboard</td></tr>
      <tr><td class="cmd">/export</td><td>save this session as md, json or html</td></tr>
      <tr><td class="cmd">/undo</td><td>restore files from the latest checkpoint</td></tr>
      <tr><td class="cmd">/checkpoints</td><td>list saved file checkpoints</td></tr>
      <tr><td class="cmd">/plugins</td><td>list loaded plugins</td></tr>
    </table>
  </div>
</div>
<div class="card">
  <div class="card-title">Themes</div>
  <div>{theme_html}</div>
</div>
<div class="note">
  CLI companions: <span class="cmd">toren view</span>, <span class="cmd">toren dashboard</span>,
  <span class="cmd">toren config</span>, <span class="cmd">toren theme</span>,
  <span class="cmd">toren export</span>, <span class="cmd">toren plugins</span>.
  Built by the toren AI team.
</div>
"""
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<title>Toren Dashboard</title>"
        f"<style>{DASHBOARD_CSS}</style></head><body>{body}</body></html>"
    )


def render_dashboard(
    core: Any,
    width: int = 100,
    *,
    height: int | None = None,
    theme: str | None = None,
    max_height: int = 4000,
) -> Document:
    source = build_dashboard(core, width=width)
    return render_html(
        source,
        width=width,
        height=height,
        theme=resolve_theme(core, theme),
        max_height=max_height,
        source_name="dashboard",
    )


# ---------------------------------------------------------------------------
# Interactive viewer
# ---------------------------------------------------------------------------


class DocumentViewer(Application):
    """Scrollable full-screen HTML/CSS document viewer."""

    def __init__(
        self,
        target: str | None = None,
        *,
        dashboard: bool = False,
        core: Any = None,
        theme: str | None = None,
        max_height: int = 4000,
    ) -> None:
        super().__init__()
        self.target = target
        self.dashboard = dashboard
        self.core = core
        self.theme = resolve_theme(core, theme)
        self.max_height = max(20, int(max_height))
        self.document: Document | None = None
        self.source = ""
        self.source_name = "dashboard" if dashboard else (target or "")
        self.base_dir: str | None = None
        self.fallback_title = ""
        self.scroll = 0
        self.scroll_x = 0
        self.status = ""
        self._last_width = 0
        self._mtime: float | None = None
        self._load_error = ""
        self._reload(force=True)

    # -- data ------------------------------------------------------------
    def _load_source(self) -> None:
        if self.dashboard:
            if self.core is None:
                raise ViewError("dashboard core module is unavailable")
            cols, _rows = self.terminal.size()
            self.source = build_dashboard(self.core, width=max(40, cols))
            self.source_name = "dashboard"
            self.base_dir = None
            self.fallback_title = "Toren Dashboard"
            return
        target = self.target or ""
        source, name, base_dir, fallback = load_source(target)
        self.source = source
        self.source_name = name
        self.base_dir = base_dir
        self.fallback_title = fallback
        if not is_url(target) and target not in ("-",) and not target.startswith("<"):
            try:
                self._mtime = os.path.getmtime(os.path.abspath(os.path.expanduser(target)))
            except OSError:
                self._mtime = None

    def _reload(self, force: bool = False) -> bool:
        previous_h = self.document.height if self.document is not None else 0
        try:
            if self.dashboard or force or not self.source:
                self._load_source()
            width = max(20, self.terminal.size()[0])
            self.document = render_html(
                self.source,
                width=width,
                height=None,
                theme=self.theme,
                base_dir=self.base_dir,
                max_height=self.max_height,
                source_name=self.source_name,
            )
            self._last_width = width
            self._load_error = ""
            if not self.document.title:
                self.document.title = self.fallback_title or "document"
            self.scroll = max(0, min(self.scroll, max(0, self.document.height - 1)))
            _ = previous_h
            self.status = ""
            return True
        except ViewError as exc:
            self._load_error = str(exc)
            return False
        except Exception as exc:
            self._load_error = f"{type(exc).__name__}: {exc}"
            return False

    def _links(self) -> list[str]:
        return list(self.document.links) if self.document is not None else []

    # -- drawing ---------------------------------------------------------
    def draw(self, screen: Screen) -> tuple[int, int] | None:
        cols, rows = screen.cols, screen.rows
        if self.document is None or cols != self._last_width:
            self._reload(force=not self.source)
        theme = get_theme(self.theme)
        header_style = Style(fg=theme.accent, bold=True)
        muted = Style(fg=theme.muted)
        rule = Style(fg=theme.rule)
        if self.document is None:
            message = self._load_error or "Could not load document."
            header = "toren view"
            screen.put(1, 0, header, header_style, cols - 2)
            screen.put(1, 2, message[: max(1, cols - 2)], Style(fg=theme.error), cols - 2)
            screen.put(1, rows - 1, "q quit  \u00b7  r retry", muted, cols - 2)
            return None

        doc = self.document
        view_h = max(1, rows - 2)
        max_scroll = max(0, doc.height - view_h)
        self.scroll = max(0, min(self.scroll, max_scroll))
        self.scroll_x = 0

        title = doc.title or self.fallback_title or "document"
        mode = "dashboard" if self.dashboard else "view"
        left = f" \u25c6 toren {mode}  \u00b7  {title}"
        left = left[: max(1, cols - 22)]
        pct = int(round(self.scroll * 100 / max_scroll)) if max_scroll else 100
        right = f"{pct}%  \u00b7  {self.scroll + 1}/{max(1, doc.height)} "
        screen.fill(0, 0, cols, 1, " ", Style(bg=theme.select_bg))
        screen.put(0, 0, left, header_style, max(1, cols - len(right)))
        if len(right) < cols:
            screen.put(cols - len(right), 0, right, muted, len(right))
        screen.hline(0, 1, cols, rule, "\u2500")

        for row in range(view_h):
            doc_y = self.scroll + row
            if doc_y >= doc.height:
                break
            cells = doc.cells[doc_y]
            for x in range(min(cols, doc.width)):
                cell = cells[x]
                if cell.ch == "":
                    continue
                screen.put(x, row + 1, cell.ch, cell.style, 1)
        # Fill cells past rendered width with document background when present.
        if doc.width < cols:
            for row in range(view_h):
                doc_y = self.scroll + row
                if doc_y >= doc.height:
                    break
                for x in range(doc.width, cols):
                    screen.cells[row + 1][x] = doc.cells[doc_y][-1] if doc.cells[doc_y] else screen.cells[row + 1][x]

        screen.hline(0, rows - 1, cols, rule, "\u2500")
        hint = " \u2191\u2193/pgup/pgdn scroll \u00b7 g/G top/bottom \u00b7 r reload"
        links = self._links()
        if links:
            hint += " \u00b7 o open first link"
        hint += " \u00b7 q quit "
        footer_style = Style(fg=theme.muted)
        if self._load_error:
            hint = f" {self._load_error}  \u00b7  r retry  \u00b7  q quit "
            footer_style = Style(fg=theme.error)
        elif self.status:
            hint = f" {self.status} "
            footer_style = Style(fg=theme.accent)
        screen.put(0, rows - 1, hint, footer_style, cols)
        return None

    # -- input -----------------------------------------------------------
    def _max_scroll(self) -> int:
        rows = self.terminal.size()[1]
        if self.document is None:
            return 0
        return max(0, self.document.height - max(1, rows - 2))

    def _scroll_to(self, value: int) -> None:
        self.scroll = max(0, min(self._max_scroll(), int(value)))
        self.invalidate()

    def on_event(self, event: Any) -> None:
        if isinstance(event, MouseEvent):
            if event.kind == "wheel_up":
                self._scroll_to(self.scroll - 3)
            elif event.kind == "wheel_down":
                self._scroll_to(self.scroll + 3)
            return
        if not isinstance(event, KeyEvent):
            return
        name = event.name
        page = max(1, self.terminal.size()[1] - 3)
        if name in ("ctrl_c", "escape") or (event.text or "").lower() == "q":
            self.quit()
            return
        if name in ("down", "j"):
            self._scroll_to(self.scroll + 1)
        elif name in ("up", "k"):
            self._scroll_to(self.scroll - 1)
        elif name == "pagedown" or (name == "text" and event.text == " "):
            self._scroll_to(self.scroll + page)
        elif name == "pageup":
            self._scroll_to(self.scroll - page)
        elif name == "home" or (name == "text" and event.text == "g"):
            self._scroll_to(0)
        elif name == "end" or (name == "text" and event.text == "G"):
            self._scroll_to(self._max_scroll())
        elif (name == "text" and event.text == "r") or name == "ctrl_r":
            if self.dashboard:
                ok = self._reload(force=True)
                self.status = "dashboard refreshed" if ok else self._load_error
            else:
                if self.target not in ("-", None) and not str(self.target).startswith("<"):
                    try:
                        mtime = os.path.getmtime(
                            os.path.abspath(os.path.expanduser(str(self.target)))
                        )
                    except OSError:
                        mtime = None
                    if mtime != self._mtime or self.document is None:
                        self._mtime = mtime
                        ok = self._reload(force=True)
                        self.status = "reloaded" if ok else self._load_error
                    else:
                        self.status = "no changes on disk"
                else:
                    ok = self._reload(force=True)
                    self.status = "reloaded" if ok else self._load_error
                _ = self.terminal.size()[0]
                self._resize_render()
                self.invalidate()
        elif name == "text" and (event.text or "").lower() == "o":
            links = self._links()
            if links:
                url = links[0]
                self.status = f"opening {url}"
                try:
                    opened = webbrowser.open(url)
                except Exception:
                    opened = False
                if not opened:
                    self.status = f"link: {url}"
            else:
                self.status = "no links in this document"
            self.invalidate()
        elif name == "resize":
            self._reload(force=self.dashboard)
        self.invalidate()

    def _resize_render(self) -> None:
        width = max(20, self.terminal.size()[0])
        if self.document is None or (width != self._last_width and not self.dashboard):
            source = self.source
            try:
                self.document = render_html(
                    source,
                    width=width,
                    height=None,
                    theme=self.theme,
                    base_dir=self.base_dir,
                    max_height=self.max_height,
                    source_name=self.source_name,
                )
                self._last_width = width
            except Exception as exc:
                self._load_error = str(exc)
        elif self.dashboard:
            self._reload(force=True)

    def on_resize(self) -> None:
        if self.document is not None:
            self._scroll_to(self.scroll)
        self.invalidate()

    def on_idle(self) -> None:
        if self.document is not None and self.dashboard and self._last_width != max(
            20, self.terminal.size()[0]
        ):
            self._reload(force=True)
            self.invalidate()


# ---------------------------------------------------------------------------
# CLI helpers
# ---------------------------------------------------------------------------


def print_document(doc: Document, *, ansi: bool = False) -> None:
    if ansi:
        screen = Screen(doc.width, doc.height)
        screen.cells = [list(row) for row in doc.cells]
        from tessera import TesseraRenderer

        sys.stdout.write(TesseraRenderer().draw(screen))
        sys.stdout.write("\x1b[0m\n")
    else:
        text = doc.to_text()
        sys.stdout.write(text)
        if text and not text.endswith("\n"):
            sys.stdout.write("\n")


def run_viewer(
    target: str | None = None,
    *,
    dashboard: bool = False,
    dump: bool = False,
    ansi: bool = False,
    width: int | None = None,
    height: int | None = None,
    theme: str | None = None,
    core: Any = None,
    max_height: int = 4000,
) -> int:
    """Entry point for ``toren view`` and ``toren dashboard``."""
    interactive = sys.stdin.isatty() and sys.stdout.isatty() and os.environ.get("TOREN_PLAIN") != "1"
    if dump or ansi or not interactive:
        cols = int(width or (shutil_columns() if interactive else 100))
        cols = max(20, cols)
        try:
            if dashboard:
                if core is None:
                    raise ViewError("dashboard is unavailable outside the Toren CLI")
                doc = render_dashboard(
                    core, width=cols, height=height, theme=theme, max_height=max_height
                )
            else:
                doc = render_target(
                    target or "",
                    width=cols,
                    height=height,
                    theme=theme,
                    core=core,
                    max_height=max_height,
                )
        except ViewError as exc:
            print(f"toren view: {exc}", file=sys.stderr)
            return 2
        print_document(doc, ansi=ansi)
        return 0
    viewer = DocumentViewer(
        target,
        dashboard=dashboard,
        core=core,
        theme=theme,
        max_height=max_height,
    )
    if viewer.document is None:
        print(f"toren view: {viewer._load_error or 'could not load document'}", file=sys.stderr)
        return 2
    viewer.run()
    return 0


def shutil_columns(default: int = 100) -> int:
    try:
        return os.get_terminal_size().columns
    except OSError:
        return default


__all__ = [
    "ViewError",
    "DocumentViewer",
    "build_dashboard",
    "render_dashboard",
    "render_target",
    "load_source",
    "fetch_url",
    "run_viewer",
    "print_document",
    "resolve_theme",
]
