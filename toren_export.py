"""Export Toren sessions to Markdown, JSON or HTML."""

from __future__ import annotations

import html
import json
import os
import re
import sys
from datetime import datetime
from typing import Any


def _host_module():
    for name in ("toren", "__main__"):
        module = sys.modules.get(name)
        if module is not None and hasattr(module, "load_session"):
            return module
    return None


def _load_session(query):
    module = _host_module()
    if module is None:
        raise RuntimeError("toren runtime is not available")
    return module.load_session(query)


def _list_sessions(limit=None):
    module = _host_module()
    if module is None:
        raise RuntimeError("toren runtime is not available")
    return module.list_sessions(limit=limit)


def _session_title(value):
    module = _host_module()
    if module is None:
        return str(value or "")
    return module.session_title(value)


def _message_text(item):
    module = _host_module()
    if module is None:
        return ""
    return module.message_text(item)


def _timestamp(value: Any) -> str:
    text = str(value or "").strip()
    return text[:19].replace("T", " ") if text else ""


def _session_from_query(query: str | None = None) -> dict | None:
    if query:
        try:
            return _load_session(query)
        except Exception:
            pass
        for item in _list_sessions(limit=None):
            if str(item.get("id") or "") == str(query):
                return _load_session(str(item.get("id")))
    recent = _list_sessions(limit=1)
    if recent:
        return _load_session(str(recent[0].get("id")))
    return None


def session_to_markdown(session: dict) -> str:
    title = str(session.get("title") or "untitled")
    lines = [f"# {title}", ""]
    meta = []
    if session.get("id"):
        meta.append(f"- Session: `{session.get('id')}`")
    if session.get("cwd"):
        meta.append(f"- Working directory: `{session.get('cwd')}`")
    if session.get("model"):
        meta.append(f"- Model: `{session.get('model')}`")
    if session.get("created"):
        meta.append(f"- Created: {_timestamp(session.get('created'))}")
    if session.get("updated"):
        meta.append(f"- Updated: {_timestamp(session.get('updated'))}")
    if meta:
        lines.extend(meta)
        lines.append("")
    for item in session.get("history") or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "")
        if kind == "message":
            role = str(item.get("role") or "assistant")
            text = _message_text(item)
            if not text.strip():
                continue
            heading = "User" if role == "user" else ("Assistant" if role == "assistant" else role.title())
            lines.append(f"## {heading}")
            lines.append("")
            lines.append(text.rstrip())
            lines.append("")
        elif kind == "function_call":
            try:
                args = json.loads(item.get("arguments") or "{}")
            except Exception:
                args = {}
            detail = args.get("command") or args.get("path") or ""
            lines.append(f"### Tool call: `{item.get('name')}`")
            if detail:
                lines.append(f"```text\n{detail}\n```")
            lines.append("")
        elif kind == "function_call_output":
            output = str(item.get("output") or "").rstrip()
            if output:
                lines.append("```text")
                lines.append(output)
                lines.append("```")
                lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def session_to_json(session: dict) -> str:
    return json.dumps(session, indent=2, ensure_ascii=False) + "\n"


def session_to_html(session: dict) -> str:
    title = str(session.get("title") or "untitled")
    css = """
body { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; max-width: 960px; margin: 2rem auto; color: #e5e7eb; background: #111827; line-height: 1.5; }
h1 { color: #fbbf24; }
h2 { color: #fbbf24; border-bottom: 1px solid #374151; padding-bottom: 0.25rem; }
pre { background: #1f2937; padding: 0.75rem 1rem; border-radius: 6px; overflow-x: auto; white-space: pre-wrap; }
.meta { color: #9ca3af; font-size: 0.9rem; margin-bottom: 1.5rem; }
.role-user { border-left: 3px solid #fbbf24; padding-left: 0.75rem; }
.role-assistant { border-left: 3px solid #60a5fa; padding-left: 0.75rem; }
.tool { color: #34d399; font-weight: bold; }
"""
    parts = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        f"<title>{html.escape(title)}</title><style>{css}</style></head><body>",
        f"<h1>{html.escape(title)}</h1>",
        "<div class='meta'>",
    ]
    if session.get("id"):
        parts.append(f"<div>Session: <code>{html.escape(str(session.get('id')))}</code></div>")
    if session.get("cwd"):
        parts.append(f"<div>Working directory: <code>{html.escape(str(session.get('cwd')))}</code></div>")
    if session.get("model"):
        parts.append(f"<div>Model: <code>{html.escape(str(session.get('model')))}</code></div>")
    if session.get("updated"):
        parts.append(f"<div>Updated: {html.escape(_timestamp(session.get('updated')))}</div>")
    parts.append("</div>")
    for item in session.get("history") or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "")
        if kind == "message":
            role = str(item.get("role") or "assistant")
            text = _message_text(item)
            if not text.strip():
                continue
            cls = "role-user" if role == "user" else "role-assistant"
            label = "User" if role == "user" else "Assistant"
            parts.append(f"<section class='{cls}'><h2>{html.escape(label)}</h2><pre>{html.escape(text)}</pre></section>")
        elif kind == "function_call":
            try:
                args = json.loads(item.get("arguments") or "{}")
            except Exception:
                args = {}
            detail = args.get("command") or args.get("path") or ""
            parts.append(f"<p class='tool'>Tool call: {html.escape(str(item.get('name') or ''))}</p>")
            if detail:
                parts.append(f"<pre>{html.escape(str(detail))}</pre>")
        elif kind == "function_call_output":
            output = str(item.get("output") or "").rstrip()
            if output:
                parts.append(f"<pre>{html.escape(output)}</pre>")
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"


def export_session(
    query: str | None = None,
    fmt: str = "md",
    output: str | None = None,
) -> tuple[bool, str, str | None]:
    session = _session_from_query(query)
    if session is None:
        return False, "no session to export", None
    fmt = str(fmt or "md").lower().lstrip(".")
    if fmt in ("markdown", "md", "text"):
        content = session_to_markdown(session)
        suffix = ".md"
    elif fmt in ("json",):
        content = session_to_json(session)
        suffix = ".json"
    elif fmt in ("html", "htm"):
        content = session_to_html(session)
        suffix = ".html"
    else:
        return False, f"unknown export format: {fmt}", None
    if output:
        path = os.path.abspath(os.path.expanduser(output))
    else:
        safe_title = re.sub(r"[^A-Za-z0-9._-]+", "-", str(session.get("title") or "session")).strip("-") or "session"
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = os.path.abspath(os.path.join(os.getcwd(), f"{safe_title}-{stamp}{suffix}"))
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
    except Exception as exc:
        return False, f"could not write {path}: {exc}", None
    return True, f"exported {path}", path


__all__ = [
    "session_to_markdown",
    "session_to_json",
    "session_to_html",
    "export_session",
]
