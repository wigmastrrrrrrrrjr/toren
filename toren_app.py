"""Full-screen terminal application for Toren, built on the Tessera TUI engine.

The app owns a cell-based layout: a header bar, a scrollable transcript of
structured entries (messages, thinking blocks, tool cards), an auto-growing
composer pinned to the bottom, and modal overlays for session/model pickers,
tool approvals and help.
"""

from __future__ import annotations

import os
import queue
import re
import threading
import time
import urllib.parse
import webbrowser
from dataclasses import dataclass, field

import toren_checkpoints
import toren_export
import toren_plugins

from tessera import (
    Application,
    KeyEvent,
    MouseEvent,
    PasteEvent,
    Screen,
    Style,
    char_width,
    get_theme,
    pad_cells,
    text_width,
    theme_names,
    truncate_cells,
    wrap_text,
)

MAX_CONTENT = 116
SEL_BG = 238

# -- palette -----------------------------------------------------------------
TEXT = Style(fg=252)
USER_TEXT = Style(fg=254)
BRIGHT = Style(fg=255)
MUTED = Style(fg=245)
FAINT = Style(fg=241)
RULE = Style(fg=238)
ACCENT = Style(fg=220, bold=True)
ACCENT_PLAIN = Style(fg=220)
AMBER = Style(fg=178)
AMBER_DIM = Style(fg=178)
AMBER_BOLD = Style(fg=178, bold=True)
GOLD = Style(fg=136)
LOGO = Style(fg=244)
SUCCESS = Style(fg=114)
ERROR = Style(fg=203)
WARN = Style(fg=214)
BAR_EMPTY = Style(fg=238)
HEADING = Style(fg=255, bold=True)
QUOTE = Style(fg=245, italic=True)
THINK = Style(fg=245, italic=True)
BOLD_TEXT = Style(fg=255, bold=True)
LINK = Style(fg=220, underline=True)
INLINE_CODE = Style(fg=223, bg=236)
CODE = Style(fg=252, bg=235)
CODE_LABEL = Style(fg=136, bg=236, bold=True)
CODE_LABEL_FILL = Style(bg=236)
CODE_FILL = Style(bg=235)
DETAIL = Style(fg=252)
INPUT_TEXT = Style(fg=255)
LOG = Style(fg=244, bold=True)

SHIMMER = (229, 226, 220, 178)
SHIMMER_PEAK = 0.20
SHIMMER_FADE = 0.55
THINK_RAMP = (229, 226, 220, 178, 250, 248, 245)
SPINNER = "\u280b\u2819\u2839\u2838\u283c\u2834\u2826\u2827\u2807\u280f"
WORD_TOKEN_RE = re.compile(r"\S+|\s+")


def on_bg(style: Style, bg: int) -> Style:
    return Style(
        style.fg, bg, style.bold, style.dim, style.italic, style.underline, style.reverse
    )


def one_line(text: str) -> str:
    return " ".join(str(text).split())


def shimmer_spans(text: str, phase: int, bold: bool = True) -> list[tuple[str, Style]]:
    spans: list[tuple[str, Style]] = []
    for index, ch in enumerate(text):
        color = SHIMMER[(index - phase) % len(SHIMMER)]
        style = Style(fg=color, bold=bold)
        if spans and spans[-1][1] == style:
            spans[-1] = (spans[-1][0] + ch, style)
        else:
            spans.append((ch, style))
    return spans


def thinking_reveal_style(age: float, word_index: int, phase: int) -> Style:
    """Style for a freshly revealed thinking word: shine first, then settle."""
    if age < SHIMMER_PEAK:
        color = SHIMMER[(word_index - phase) % len(SHIMMER)]
        return Style(fg=color, bold=True, italic=True)
    if age < SHIMMER_FADE:
        progress = (age - SHIMMER_PEAK) / (SHIMMER_FADE - SHIMMER_PEAK)
        index = min(len(THINK_RAMP) - 1, int(progress * len(THINK_RAMP)))
        return Style(fg=THINK_RAMP[index], italic=True)
    return THINK


def reveal_words_spans(
    chunk: str,
    base_index: int,
    total_words: int,
    started: float,
    duration: float,
    now: float,
    phase: int,
) -> list[tuple[str, Style]]:
    """Reveal words in ``chunk`` one by one, each shining as it fades in."""
    spans: list[tuple[str, Style]] = []
    pending = ""
    word = base_index
    limit = max(1, total_words)
    for token in WORD_TOKEN_RE.findall(chunk):
        if token.isspace():
            pending += token
            continue
        reveal_at = started + duration * min(word, limit - 1) / limit
        if now < reveal_at:
            break
        style = thinking_reveal_style(now - reveal_at, word, phase)
        if pending:
            spans.append((pending, THINK))
            pending = ""
        spans.append((token, style))
        word += 1
    return spans


def format_duration(seconds: float) -> str:
    if seconds < 0.05:
        return "0.0s"
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes = int(seconds // 60)
    return f"{minutes}m {int(seconds % 60):02d}s"


def truncate_left(text: str, width: int) -> str:
    """Keep the end of `text` (for a scrolling search query) in `width` cells."""
    if width <= 0:
        return ""
    if text_width(text) <= width:
        return text
    keep = width - 1
    out: list[str] = []
    used = 0
    for ch in reversed(text):
        w = char_width(ch)
        if used + w > keep:
            break
        out.append(ch)
        used += w
    return "\u2026" + "".join(reversed(out))


# -- styled text helpers -----------------------------------------------------


def _runs(chars: list[tuple[str, Style]]) -> list[tuple[str, Style]]:
    out: list[list] = []
    for ch, style in chars:
        if out and out[-1][1] == style:
            out[-1][0].append(ch)
        else:
            out.append([[ch], style])
    return [("".join(chs), style) for chs, style in out]


def _flatten(spans) -> list[tuple[str, Style]]:
    chars: list[tuple[str, Style]] = []
    for text, style in spans:
        for ch in str(text):
            if ch == "\r":
                continue
            if ch in ("\n", "\t"):
                ch = " "
            chars.append((ch, style))
    return chars


def wrap_styled(spans, width: int) -> list[list[tuple[str, Style]]]:
    """Word-wrap styled spans to a cell width, preserving style runs."""
    width = max(1, width)
    chars = _flatten(spans)
    if not chars:
        return [[]]
    lines: list[list] = []
    cur: list[tuple[str, Style]] = []
    cur_w = 0
    i = 0
    n = len(chars)
    while i < n:
        while i < n and chars[i][0] == " ":
            i += 1
        if i >= n:
            break
        word: list[tuple[str, Style]] = []
        word_w = 0
        while i < n and chars[i][0] != " ":
            ch, style = chars[i]
            w = char_width(ch)
            if word and word_w + w > width:
                break
            word.append((ch, style))
            word_w += w
            i += 1
            if word_w >= width and i < n and chars[i][0] != " ":
                break
        if cur and cur_w + 1 + word_w <= width:
            cur.append((" ", cur[-1][1]))
            cur.extend(word)
            cur_w += 1 + word_w
        elif not cur:
            cur = word
            cur_w = word_w
        else:
            lines.append(_runs(cur))
            cur = list(word)
            cur_w = word_w
        if cur_w >= width and i < n and chars[i][0] != " ":
            lines.append(_runs(cur))
            cur = []
            cur_w = 0
    if cur:
        lines.append(_runs(cur))
    return lines or [[]]


def hard_wrap_cells(text: str, width: int) -> list[str]:
    width = max(1, width)
    if text == "":
        return [""]
    out: list[str] = []
    cur = ""
    used = 0
    for ch in text:
        w = char_width(ch)
        if used + w > width and cur:
            out.append(cur)
            cur = ""
            used = 0
        if w > width and not cur:
            out.append(ch)
            continue
        cur += ch
        used += w
    if cur or not out:
        out.append(cur)
    return out


_INLINE_RE = re.compile(
    r"`([^`\n]+)`|\*\*([^*\n]+)\*\*|\[([^\]\n]+)\]\(([^)\s]+)\)"
)


def inline_spans(text: str, base: Style | None = None) -> list[tuple[str, Style]]:
    if base is None:
        base = TEXT
    spans: list[tuple[str, Style]] = []
    pos = 0
    for match in _INLINE_RE.finditer(text):
        if match.start() > pos:
            spans.append((text[pos:match.start()], base))
        if match.group(1) is not None:
            spans.append((match.group(1), INLINE_CODE))
        elif match.group(2) is not None:
            spans.extend(inline_spans(match.group(2), BOLD_TEXT))
        else:
            label, url = match.group(3), match.group(4)
            spans.append((label, LINK))
            if url and url != label:
                spans.append((f" ({url})", FAINT))
        pos = match.end()
    if pos < len(text):
        spans.append((text[pos:], base))
    return spans or [(text, base)]


def code_line_style(line: str, lang: str) -> Style:
    stripped = line.lstrip()
    if stripped.startswith(("+++", "---", "@@", "diff ", "index ")):
        return Style(fg=220, bg=235, bold=True)
    if stripped.startswith("+"):
        return Style(fg=114, bg=235)
    if stripped.startswith("-"):
        return Style(fg=203, bg=235)
    if lang in ("python", "py") and stripped.startswith("#"):
        return Style(fg=136, bg=235)
    if lang in ("js", "javascript", "ts", "typescript", "c", "cpp", "go", "rs", "rust"):
        if stripped.startswith("//"):
            return Style(fg=136, bg=235)
    return CODE


def markdown_lines(text: str, width: int) -> list[tuple[list[tuple[str, Style]], Style | None]]:
    """Render markdown-ish assistant text into `(spans, fill)` rows."""
    width = max(8, width)
    raw_lines = (
        text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ").split("\n")
    )
    out: list[tuple[list[tuple[str, Style]], Style | None]] = []
    para: list[str] = []

    def flush() -> None:
        nonlocal para
        if not para:
            return
        joined = " ".join(para)
        para = []
        spans = inline_spans(joined, TEXT)
        for chunk in wrap_styled(spans, max(4, width - 2)):
            out.append(([("  ", TEXT)] + chunk, None))

    i = 0
    n = len(raw_lines)
    while i < n:
        line = raw_lines[i]
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            flush()
            fence = stripped[:3]
            lang = stripped[3:].strip().split()[0] if stripped[3:].strip() else ""
            i += 1
            code: list[str] = []
            while i < n and not raw_lines[i].strip().startswith(fence):
                code.append(raw_lines[i])
                i += 1
            if i < n:
                i += 1
            label = truncate_cells(lang or "code", max(4, width - 8))
            out.append(([(" " + label + " ", CODE_LABEL)], CODE_LABEL_FILL))
            for code_line in code:
                code_line = code_line.rstrip()
                for chunk in hard_wrap_cells(code_line, max(4, width - 4)):
                    out.append(
                        ([("  " + chunk, code_line_style(code_line, lang))], CODE_FILL)
                    )
            out.append(([], CODE_FILL))
            continue
        if not stripped:
            flush()
            i += 1
            continue
        if re.fullmatch(r"([-*_])\1{2,}", stripped):
            flush()
            out.append(([("  " + "\u2500" * max(4, width - 4), RULE)], None))
            i += 1
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            flush()
            spans = inline_spans(heading.group(2), HEADING)
            for chunk in wrap_styled(spans, max(4, width - 2)):
                out.append(([("  ", TEXT)] + chunk, None))
            i += 1
            continue
        if stripped.startswith(">"):
            flush()
            body = stripped[1:].lstrip()
            spans = inline_spans(body, QUOTE)
            for chunk in wrap_styled(spans, max(4, width - 6)):
                out.append(([("  ", TEXT), ("\u2502 ", GOLD)] + chunk, None))
            i += 1
            continue
        bullet = re.match(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$", line)
        if bullet and len(bullet.group(1)) <= 8:
            flush()
            indent = " " * min(len(bullet.group(1)), 6)
            marker = bullet.group(2)
            glyph = "\u2022" if marker in ("-", "*", "+") else marker
            prefix1 = [("  " + indent, TEXT), (glyph + " ", ACCENT_PLAIN)]
            prefix_w = 2 + text_width(indent) + text_width(glyph) + 1
            prefix_n = [(" " * prefix_w, TEXT)]
            body_spans = inline_spans(bullet.group(3), TEXT)
            wrapped = wrap_styled(body_spans, max(4, width - prefix_w))
            for wi, chunk in enumerate(wrapped):
                out.append(((prefix1 if wi == 0 else prefix_n) + chunk, None))
            i += 1
            continue
        para.append(stripped)
        i += 1
    flush()
    return out


def wrap_input_cells(text: str, width: int) -> list[tuple[int, int, str]]:
    """Soft-wrap composer text into `(start, end, line)` segments."""
    width = max(1, width)
    if text == "":
        return [(0, 0, "")]
    lines: list[tuple[int, int, str]] = []
    start = 0
    line_w = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\n":
            lines.append((start, i, text[start:i]))
            i += 1
            start = i
            line_w = 0
            continue
        w = char_width(ch)
        if line_w + w > width and i > start:
            lines.append((start, i, text[start:i]))
            start = i
            line_w = 0
        line_w += w
        i += 1
    lines.append((start, n, text[start:n]))
    return lines


def cursor_in_wrapped(
    wrapped: list[tuple[int, int, str]], cursor: int, text: str
) -> tuple[int, int]:
    chosen = len(wrapped) - 1
    for i, (start, end, _line) in enumerate(wrapped):
        if start <= cursor < end:
            chosen = i
            break
        if cursor == end:
            if i == len(wrapped) - 1 or (cursor < len(text) and text[cursor] == "\n"):
                chosen = i
                break
    start, end, line = wrapped[chosen]
    prefix_len = max(0, min(cursor, end) - start)
    return chosen, text_width(line[:prefix_len])


# -- transcript entries ------------------------------------------------------


@dataclass
class UserEntry:
    text: str


@dataclass
class AssistantEntry:
    text: str = ""


@dataclass
class ThinkingEntry:
    text: str = ""
    active: bool = True
    expanded: bool | None = None
    started: float = field(default_factory=time.monotonic)
    elapsed: float = 0.0
    reveal_started: float | None = None
    reveal_duration: float = 0.0


@dataclass
class ToolEntry:
    name: str
    detail: str
    status: str = "running"  # running | ok | fail
    result: str = ""
    output: str = ""
    expanded: bool = False
    call_id: str | None = None
    started: float = field(default_factory=time.monotonic)
    elapsed: float = 0.0


@dataclass
class InfoEntry:
    text: str
    kind: str = "info"  # info | ok | warn | error


@dataclass
class SummaryEntry:
    text: str
    expanded: bool = False


@dataclass
class Line:
    spans: list[tuple[str, Style]]
    fill: Style | None = None
    entry: int | None = None
    clickable: bool = False
    dynamic: object | None = None


@dataclass
class ApprovalRequest:
    name: str
    detail: str
    event: threading.Event = field(default_factory=threading.Event)
    result: str = "deny"


def apply_theme(name: str | None = None) -> str:
    """Apply a Tessera theme to the module-level TUI palette."""
    global TEXT, USER_TEXT, BRIGHT, MUTED, FAINT, RULE, ACCENT, ACCENT_PLAIN
    global AMBER, AMBER_DIM, AMBER_BOLD, GOLD, LOGO, SUCCESS, ERROR, WARN
    global BAR_EMPTY, HEADING, QUOTE, THINK, BOLD_TEXT, LINK, INLINE_CODE
    global CODE, CODE_LABEL, CODE_LABEL_FILL, CODE_FILL, DETAIL, INPUT_TEXT, LOG
    global SEL_BG, SHIMMER, THINK_RAMP
    theme = get_theme(name or "minimal")
    TEXT = Style(fg=theme.text)
    USER_TEXT = Style(fg=theme.user_text)
    BRIGHT = Style(fg=theme.bright)
    MUTED = Style(fg=theme.muted)
    FAINT = Style(fg=theme.faint)
    RULE = Style(fg=theme.rule)
    ACCENT = Style(fg=theme.accent, bold=True)
    ACCENT_PLAIN = Style(fg=theme.accent_plain)
    AMBER = Style(fg=theme.amber)
    AMBER_DIM = Style(fg=theme.amber_dim)
    AMBER_BOLD = Style(fg=theme.amber_bold, bold=True)
    GOLD = Style(fg=theme.gold)
    LOGO = Style(fg=theme.logo)
    SUCCESS = Style(fg=theme.success)
    ERROR = Style(fg=theme.error)
    WARN = Style(fg=theme.warn)
    BAR_EMPTY = Style(fg=theme.bar_empty)
    HEADING = Style(fg=theme.heading, bold=True)
    QUOTE = Style(fg=theme.quote, italic=True)
    THINK = Style(fg=theme.think, italic=True)
    BOLD_TEXT = Style(fg=theme.bold_text, bold=True)
    LINK = Style(fg=theme.link, underline=True)
    INLINE_CODE = Style(fg=theme.inline_code_fg, bg=theme.inline_code_bg)
    CODE = Style(fg=theme.code_fg, bg=theme.code_bg)
    CODE_LABEL = Style(fg=theme.code_label_fg, bg=theme.code_label_bg, bold=True)
    CODE_LABEL_FILL = Style(bg=theme.code_label_bg)
    CODE_FILL = Style(bg=theme.code_bg)
    DETAIL = Style(fg=theme.detail)
    INPUT_TEXT = Style(fg=theme.input_text)
    LOG = Style(fg=theme.log, bold=True)
    SHIMMER = theme.shimmer
    THINK_RAMP = theme.think_ramp
    globals()["SEL_BG"] = theme.select_bg
    return theme.name


COMMANDS: list[tuple[str, str, str]] = [
    ("/help", "", "show commands and keys"),
    ("/sessions", "", "browse and resume saved sessions"),
    ("/resume", "[id|title]", "resume a session (picker without args)"),
    ("/new", "[title]", "start a fresh session"),
    ("/rename", "<title>", "name the current session"),
    ("/delete", "[id]", "delete a saved session"),
    ("/model", "[name]", "switch model (picker without args)"),
    ("/provider", "[name]", "switch provider (picker without args)"),
    ("/compact", "[focus]", "summarise older context"),
    ("/context", "", "show context usage"),
    ("/thinking", "[on|off]", "toggle thinking details"),
    ("/clear", "", "clear transcript and start fresh"),
    ("/yes", "", "auto-approve tools for this session"),
    ("/signup", "", "create a Toren AI account"),
    ("/signin", "", "sign in to Toren AI"),
    ("/account", "", "show Toren AI account and usage"),
    ("/signout", "", "sign out of Toren AI"),
    ("/login", "", "sign in to Puter in your browser"),
    ("/telemetry", "[on|off|status]", "toggle opt-in bug-help telemetry"),
    ("/theme", "[name]", "switch the TUI theme"),
    ("/view", "[file|url]", "render HTML/CSS or the dashboard"),
    ("/dashboard", "", "show the Toren workspace dashboard"),
    ("/export", "[md|json|html]", "export this session to a file"),
    ("/undo", "[n]", "restore files from the latest checkpoint"),
    ("/checkpoints", "", "list file checkpoints"),
    ("/plugins", "", "list loaded plugins"),
    ("/exit", "", "quit toren"),
]


def all_commands() -> list[tuple[str, str, str]]:
    commands = list(COMMANDS)
    seen = {item[0] for item in commands}
    for cmd, arg, desc in toren_plugins.PLUGIN_COMMANDS:
        if cmd not in seen:
            commands.append((cmd, arg, desc))
            seen.add(cmd)
    return commands


def draw_panel(
    screen: Screen,
    x: int,
    y: int,
    w: int,
    h: int,
    border: Style | None = None,
    title: str = "",
    title_style: Style | None = None,
) -> None:
    if border is None:
        border = RULE
    if title_style is None:
        title_style = HEADING
    if w < 2 or h < 2:
        return
    screen.fill(x + 1, y + 1, w - 2, h - 2)
    screen.put(x, y, "\u256d" + "\u2500" * (w - 2) + "\u256e", border, w)
    screen.put(x, y + h - 1, "\u2570" + "\u2500" * (w - 2) + "\u256f", border, w)
    screen.vline(x, y + 1, h - 2, border, "\u2502")
    screen.vline(x + w - 1, y + 1, h - 2, border, "\u2502")
    if title and w >= 8:
        screen.put(x + 2, y, f" {title} ", title_style, w - 4)


class TuiApp(Application):
    def __init__(
        self, core, base, models, history, resume_error=None, startup_notice=None
    ) -> None:
        super().__init__()
        self.core = core
        self.core_base = base
        self.models = list(models)
        self.history = history
        self.entries: list = []
        self.version = 0
        self.running = False
        self.status = ""
        self.phase = "idle"
        self.cancel_event: threading.Event | None = None
        self.queued: str | None = None
        self.queue: queue.Queue = queue.Queue()
        self._worker: threading.Thread | None = None
        self._active_thinking: ThinkingEntry | None = None
        self._active_assistant: AssistantEntry | None = None
        self._last_tool: ToolEntry | None = None
        self._compacting = False
        self._compact_mark = 0
        self._wrap_cache: tuple | None = None
        self.follow = True
        self.scroll_top = 0
        self.input_text = ""
        self.cursor = 0
        self.input_history: list[str] = []
        self.hist_idx = 0
        self.draft = ""
        self.palette_index = 0
        self.overlay: dict | None = None
        self._line_hits: dict[int, int] = {}
        self._palette_hits: dict[int, int] = {}
        self._overlay_hits: dict[int, tuple[str, int]] = {}
        self._inner_w = 72
        self._view_h = 1
        self._total_lines = 0
        self._scroll_now = 0

        try:
            cfg = self.core.load_config()
            apply_theme(cfg.get("theme"))
            self.state["theme"] = cfg.get("theme") or "minimal"
        except Exception:
            apply_theme("minimal")
            self.state["theme"] = "minimal"

        self._rebuild_history()
        if resume_error:
            self.entries.append(InfoEntry(resume_error, "warn"))
            self.version += 1
        if startup_notice:
            self.entries.append(InfoEntry(str(startup_notice), "info"))
            self.version += 1
        self._telemetry(
            "tui_start",
            base=self._safe_base(base),
            model=self.state.get("model", ""),
            models=self.models[:100],
            history_items=len(self.history),
            resume_error=resume_error,
            cwd=self.state.get("cwd", ""),
        )

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    @property
    def state(self) -> dict:
        return self.core.STATE

    def _safe_base(self, base: str) -> str:
        try:
            return self.core.toren_telemetry.sanitize_url(base)
        except Exception:
            return ""

    def _telemetry(self, event: str, **data) -> None:
        try:
            self.core.telemetry_emit(event, **data)
        except Exception:
            pass

    def _telemetry_event(self, event) -> None:
        if isinstance(event, KeyEvent):
            payload = {
                "kind": "key",
                "name": event.name,
                "ctrl": bool(event.ctrl),
                "alt": bool(event.alt),
                "shift": bool(event.shift),
            }
            secret_prompt = bool(
                self.overlay and self.overlay.get("kind") == "prompt"
            )
            if event.text and not secret_prompt:
                payload["text"] = event.text
            elif event.text:
                payload["text"] = "<redacted>"
                payload["secret_prompt"] = True
            self._telemetry("tui_event", **payload)
        elif isinstance(event, MouseEvent):
            self._telemetry(
                "tui_event",
                kind="mouse",
                mouse_kind=event.kind,
                x=event.x,
                y=event.y,
                button=event.button,
            )
        elif isinstance(event, PasteEvent):
            secret_prompt = bool(
                self.overlay and self.overlay.get("kind") == "prompt"
            )
            self._telemetry(
                "tui_event",
                kind="paste",
                text="<redacted>" if secret_prompt else event.text,
                secret_prompt=secret_prompt,
            )

    def _display_cwd(self) -> str:
        cwd = str(self.state.get("cwd") or os.getcwd())
        home = os.path.expanduser("~")
        if cwd == home:
            return "~"
        if home and cwd.startswith(home + "/"):
            return "~/" + cwd[len(home) + 1 :]
        return cwd

    def _session_notify(self, ok: bool, detail: str) -> None:
        self._add_info(str(detail), "ok" if ok else "error", bottom=False)

    def _add_info(self, text: str, kind: str = "info", bottom: bool = True) -> None:
        self.entries.append(InfoEntry(text, kind))
        self.version += 1
        if bottom:
            self.ensure_bottom()
        self.invalidate()

    def ensure_bottom(self) -> None:
        self.follow = True
        self.scroll_top = 0

    def _rebuild_history(self) -> None:
        self.entries = []
        calls: dict[str, ToolEntry] = {}
        for item in self.history:
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            if kind == "message":
                role = item.get("role") or "user"
                text = ""
                try:
                    text = self.core.message_text(item)
                except Exception:
                    text = ""
                if not text.strip():
                    continue
                if role == "user":
                    self.entries.append(UserEntry(text))
                elif role == "developer":
                    self.entries.append(SummaryEntry(text))
                elif role == "assistant":
                    self.entries.append(AssistantEntry(text))
            elif kind == "function_call":
                try:
                    import json

                    args = json.loads(item.get("arguments") or "{}")
                except Exception:
                    args = {}
                if not isinstance(args, dict):
                    args = {}
                detail = str(args.get("command") or args.get("path") or "")
                entry = ToolEntry(
                    str(item.get("name") or "tool"),
                    detail,
                    status="ok",
                    call_id=item.get("call_id"),
                )
                self.entries.append(entry)
                if entry.call_id:
                    calls[str(entry.call_id)] = entry
            elif kind == "function_call_output":
                entry = calls.get(str(item.get("call_id")))
                if entry is None:
                    continue
                output = str(item.get("output") or "")
                entry.output = output
                head = output.lstrip()
                if head.startswith(
                    (
                        "User denied",
                        "Command cancelled",
                        "Command timed out",
                        "Command failed",
                        "Could not",
                        "Unknown tool",
                    )
                ):
                    entry.status = "fail"
        self.version += 1

    # ------------------------------------------------------------------
    # layout building (cached by width + content version)
    # ------------------------------------------------------------------
    def _thinking_expanded(self, entry: ThinkingEntry) -> bool:
        if entry.expanded is None:
            return entry.active
        return entry.expanded

    def _thinking_status(self, entry: ThinkingEntry | None = None) -> str:
        text = entry.text if entry is not None else ""
        preview = self.core.thinking_title(text, limit=48) if text.strip() else ""
        return f"thinking: {preview}" if preview else "thinking: \u2026"

    def _header_phase(self) -> tuple[str, str]:
        """Return the current phase label and a short detail for the header."""
        if not self.running:
            return "", ""
        labels = {
            "thinking": "THINKING",
            "writing": "WRITING",
            "tools": "TOOLS",
            "summarizing": "COMPACTING",
            "working": "WORKING",
        }
        phase = labels.get(self.phase, "WORKING")
        status = one_line(self.status).strip()
        detail = status
        low = status.lower()
        if self.phase == "thinking" and low.startswith("thinking:"):
            detail = status.split(":", 1)[1].strip()
        elif self.phase == "tools" and low.startswith("preparing "):
            detail = status[len("preparing "):]
        if detail.lower() in ("thinking", "writing", "working"):
            detail = ""
        return phase, detail

    def _layout_lines(self, width: int) -> list[Line]:
        width = max(4, width)
        state = self.state
        key = (
            width,
            self.version,
            min(self._view_h, 28),
            state.get("model"),
            state.get("cwd"),
            state.get("session", {}).get("title") or "",
            bool(state.get("show_thinking", True)),
        )
        if self._wrap_cache is not None and self._wrap_cache[0] == key:
            return self._wrap_cache[1]

        lines: list[Line] = []
        has_content = any(not isinstance(e, InfoEntry) for e in self.entries)
        if not has_content:
            lines.extend(self._welcome_lines(width))
            if self.entries:
                lines.append(Line([]))
        for idx, entry in enumerate(self.entries):
            if isinstance(entry, UserEntry):
                wrapped_user = wrap_text(entry.text, max(4, width - 4))
                for wi, chunk in enumerate(wrapped_user):
                    prefix = (
                        [("  ", TEXT), ("\u203a ", ACCENT_PLAIN)]
                        if wi == 0
                        else [("    ", TEXT)]
                    )
                    lines.append(Line(prefix + [(chunk, USER_TEXT)]))
                lines.append(Line([]))
            elif isinstance(entry, AssistantEntry):
                lines.append(
                    Line([("  ", TEXT), ("\u25cf ", ACCENT_PLAIN), ("toren", HEADING)])
                )
                for spans, fill in markdown_lines(entry.text, width):
                    lines.append(Line(spans, fill))
                lines.append(Line([]))
            elif isinstance(entry, ThinkingEntry):
                if not state.get("show_thinking", True):
                    continue
                if not entry.text.strip() and not entry.active:
                    continue

                def thinking_header(entry=entry, w=width):
                    expanded = self._thinking_expanded(entry)
                    arrow = "\u25be " if expanded else "\u25b8 "
                    now = time.monotonic()
                    duration = (
                        entry.elapsed if not entry.active else max(0.0, now - entry.started)
                    )
                    count = (
                        len(wrap_text(entry.text, max(4, w - 8)))
                        if entry.text.strip()
                        else 0
                    )
                    suffix_spans: list[tuple[str, Style]] = [
                        ("  \u00b7  ", FAINT),
                        (format_duration(duration), MUTED),
                    ]
                    if count:
                        suffix_spans.append(
                            (
                                f"  \u00b7  {count} line"
                                + ("s" if count != 1 else ""),
                                FAINT,
                            )
                        )
                    suffix_width = sum(
                        text_width(text) for text, _ in suffix_spans
                    )
                    prefix_width = 2 + text_width(arrow) + text_width("thinking ")
                    avail = max(0, w - prefix_width - suffix_width)
                    preview = ""
                    if entry.text.strip() and avail >= 4:
                        preview = self.core.thinking_title(entry.text, limit=avail)
                        if not preview:
                            preview = truncate_cells(one_line(entry.text), avail)
                    label_spans = (
                        shimmer_spans("thinking", self.frame // 2)
                        if entry.active
                        else [("thinking", MUTED)]
                    )
                    spans: list[tuple[str, Style]] = [
                        ("  ", TEXT),
                        (arrow, GOLD),
                        *label_spans,
                        (" ", TEXT),
                    ]
                    if preview:
                        spans.append((preview, MUTED))
                    elif entry.active:
                        spans.append(("\u2026", MUTED))
                    spans.extend(suffix_spans)
                    return spans

                lines.append(
                    Line([], entry=idx, clickable=True, dynamic=thinking_header)
                )
                if self._thinking_expanded(entry) and entry.text.strip():
                    wrapped = wrap_text(entry.text, max(4, width - 6))
                    auto = entry.expanded is None
                    skip = 0
                    shown: list[str] = wrapped
                    if auto and entry.active and len(wrapped) > 4:
                        skip = len(wrapped) - 4
                        shown = wrapped[-4:]
                        lines.append(
                            Line(
                                [
                                    ("  \u2502 ", GOLD),
                                    (f"\u2026 {len(wrapped) - 4} earlier lines", FAINT),
                                ]
                            )
                        )
                    elif len(wrapped) > 120:
                        if not entry.active:
                            shown = wrapped[:120]
                            for chunk in shown:
                                lines.append(
                                    Line([("  \u2502 ", GOLD), (chunk, THINK)])
                                )
                            lines.append(
                                Line(
                                    [
                                        ("  \u2502 ", GOLD),
                                        (f"\u2026 {len(wrapped) - 120} more lines", FAINT),
                                    ]
                                )
                            )
                            shown = []
                        else:
                            skip = len(wrapped) - 120
                            shown = wrapped[-120:]
                    reveal_started = entry.reveal_started
                    if reveal_started is not None and shown:
                        total_words = max(1, len(entry.text.split()))
                        duration = max(0.05, entry.reveal_duration)
                        base_word = 0
                        for prior in wrapped[:skip]:
                            base_word += sum(
                                1
                                for token in WORD_TOKEN_RE.findall(prior)
                                if not token.isspace()
                            )
                        for chunk in shown:
                            start_word = base_word
                            base_word += sum(
                                1
                                for token in WORD_TOKEN_RE.findall(chunk)
                                if not token.isspace()
                            )

                            def thinking_line(
                                chunk=chunk,
                                start_word=start_word,
                                total_words=total_words,
                                started=reveal_started,
                                duration=duration,
                            ):
                                spans = reveal_words_spans(
                                    chunk,
                                    start_word,
                                    total_words,
                                    started,
                                    duration,
                                    time.monotonic(),
                                    self.frame // 2,
                                )
                                if not spans:
                                    return []
                                return [("  \u2502 ", GOLD)] + spans

                            lines.append(Line([], dynamic=thinking_line))
                    else:
                        for chunk in shown:
                            lines.append(Line([("  \u2502 ", GOLD), (chunk, THINK)]))
                lines.append(Line([]))
            elif isinstance(entry, ToolEntry):
                label = self.core.tool_label(entry.name)

                def tool_header(entry=entry, w=width, label=label):
                    if entry.status == "running":
                        icon = SPINNER[self.frame % len(SPINNER)]
                        icon_style = ACCENT_PLAIN
                        title = f"preparing {label}.."
                    elif entry.status == "ok":
                        icon = "\u2713"
                        icon_style = SUCCESS
                        title = label
                    else:
                        icon = "\u2717"
                        icon_style = ERROR
                        title = label
                    spans: list[tuple[str, Style]] = [
                        ("  ", TEXT),
                        (icon + " ", icon_style),
                        (title, Style(fg=255, bold=True)),
                    ]
                    duration = (
                        max(0.0, time.monotonic() - entry.started)
                        if entry.status == "running"
                        else entry.elapsed
                    )
                    suffix: list[tuple[str, Style]] = []
                    if duration > 0 and (entry.status != "running" or duration >= 0.1):
                        suffix = [("  \u00b7 ", FAINT), (format_duration(duration), FAINT)]
                    suffix_w = sum(text_width(text) for text, _ in suffix)
                    detail = one_line(entry.detail)
                    avail = w - 6 - text_width(title) - suffix_w
                    if detail and avail > 4:
                        spans.append(("  ", TEXT))
                        spans.append((truncate_cells(detail, avail), MUTED))
                    spans.extend(suffix)
                    return spans

                has_body = bool(entry.result or entry.output.strip())
                lines.append(
                    Line(
                        [],
                        entry=idx if has_body else None,
                        clickable=has_body,
                        dynamic=tool_header,
                    )
                )
                if entry.status != "running" and entry.result:
                    style = MUTED if entry.status == "ok" else ERROR
                    lines.append(
                        Line([("    ", TEXT), (truncate_cells(entry.result, width - 4), style)])
                    )
                if entry.output.strip():
                    out_lines = [
                        line.rstrip()
                        for line in entry.output.replace("\r\n", "\n")
                        .replace("\r", "\n")
                        .split("\n")
                    ]
                    while out_lines and not out_lines[-1]:
                        out_lines.pop()
                    if out_lines:
                        limit = 40 if entry.expanded else 3
                        shown = out_lines[:limit]
                        for out_line in shown:
                            lines.append(
                                Line(
                                    [
                                        ("    ", TEXT),
                                        (
                                            truncate_cells(out_line, max(4, width - 4)),
                                            FAINT,
                                        ),
                                    ]
                                )
                            )
                        hidden = len(out_lines) - len(shown)
                        if hidden > 0:
                            hint = (
                                f"\u2026 {hidden} more line"
                                + ("s" if hidden != 1 else "")
                                + (" \u00b7 click to collapse" if entry.expanded else " \u00b7 click to expand")
                            )
                            lines.append(
                                Line(
                                    [
                                        ("    ", TEXT),
                                        (truncate_cells(hint, width - 4), FAINT),
                                    ]
                                )
                            )
                lines.append(Line([]))
            elif isinstance(entry, InfoEntry):
                if entry.kind == "ok":
                    icon, icon_style, text_style = "\u2713", SUCCESS, MUTED
                elif entry.kind == "error":
                    icon, icon_style, text_style = "\u2717", ERROR, ERROR
                elif entry.kind == "warn":
                    icon, icon_style, text_style = "!", WARN, WARN
                else:
                    icon, icon_style, text_style = "\u00b7", AMBER, MUTED
                wrapped = wrap_text(entry.text, max(4, width - 4))
                for wi, chunk in enumerate(wrapped):
                    if wi == 0:
                        lines.append(
                            Line([("  ", TEXT), (icon + " ", icon_style), (chunk, text_style)])
                        )
                    else:
                        lines.append(Line([("    ", TEXT), (chunk, text_style)]))
                if has_content or idx < len(self.entries) - 1:
                    lines.append(Line([]))
            elif isinstance(entry, SummaryEntry):
                arrow = "\u25be " if entry.expanded else "\u25b8 "

                def summary_header(entry=entry):
                    spans = [
                        ("  ", TEXT),
                        (arrow, FAINT),
                        ("Context summary", MUTED),
                        (f"  \u00b7  {len(entry.text):,} chars", FAINT),
                    ]
                    return spans

                lines.append(
                    Line([], entry=idx, clickable=True, dynamic=summary_header)
                )
                if entry.expanded:
                    wrapped = wrap_text(entry.text, max(4, width - 6))
                    for chunk in wrapped[:120]:
                        lines.append(
                            Line([("  \u2502 ", GOLD), (chunk, THINK)])
                        )
                    if len(wrapped) > 120:
                        lines.append(
                            Line(
                                [
                                    ("  \u2502 ", GOLD),
                                    (f"\u2026 {len(wrapped) - 120} more lines", FAINT),
                                ]
                            )
                        )
                lines.append(Line([]))

        # Collapse duplicate blank rows and drop outer blanks.
        cleaned: list[Line] = []
        for line in lines:
            is_blank = not line.spans and line.fill is None and line.dynamic is None
            if is_blank and (not cleaned or (
                not cleaned[-1].spans
                and cleaned[-1].fill is None
                and cleaned[-1].dynamic is None
            )):
                continue
            cleaned.append(line)
        while cleaned and not cleaned[-1].spans and cleaned[-1].fill is None and cleaned[-1].dynamic is None:
            cleaned.pop()
        cleaned.append(Line([]))
        self._wrap_cache = (key, cleaned)
        return cleaned

    def _welcome_lines(self, width: int) -> list[Line]:
        lines: list[Line] = []
        view_h = max(1, self._view_h)

        def center(spans: list[tuple[str, Style]]) -> Line:
            clipped: list[tuple[str, Style]] = []
            used = 0
            for text, style in spans:
                tw = text_width(text)
                if used + tw <= width:
                    clipped.append((text, style))
                    used += tw
                else:
                    room = width - used
                    if room > 0:
                        clipped.append((truncate_cells(text, room), style))
                    break
            total = sum(text_width(t) for t, _ in clipped)
            pad = max(0, (width - total) // 2)
            return Line([(" " * pad, TEXT)] + clipped)

        if view_h >= 15:
            lines.append(Line([]))
            lines.append(center([("\u25c6", ACCENT_PLAIN)]))
            lines.append(Line([]))
        lines.append(center([("toren", Style(fg=255, bold=True))]))
        subtitle = truncate_cells(
            f"{self.state.get('model', '')}  \u00b7  {self._display_cwd()}",
            max(4, width - 2),
        )
        lines.append(center([(subtitle, MUTED)]))
        lines.append(Line([]))

        if view_h < 7:
            return lines

        lines.append(center([("What are we building?", TEXT)]))
        lines.append(Line([]))

        tips = [
            ("enter", "send"),
            ("ctrl+j", "new line"),
            ("ctrl+t", "thinking"),
            ("ctrl+o", "tool output"),
            ("/model", "switch model"),
            ("/sessions", "resume chat"),
            ("/help", "all commands"),
            ("esc", "cancel turn"),
        ]
        if view_h < 12:
            tips = tips[:4]
        key_w = max(text_width(k) for k, _ in tips)
        items = []
        for key, desc in tips:
            items.append(
                [
                    (pad_cells(key, key_w), Style(fg=255, bold=True)),
                    ("  ", TEXT),
                    (desc, MUTED),
                ]
            )
        item_w = max(sum(text_width(t) for t, _ in spans) for spans in items)
        columns = 2 if width >= item_w * 2 + 6 else 1
        if item_w > width:
            items = [[(pad_cells(key, key_w), Style(fg=255, bold=True))] for key, _ in tips]
            item_w = key_w
            columns = 4 if width >= key_w * 4 + 9 else (2 if width >= key_w * 2 + 3 else 1)
        total_tip_rows = (len(items) + columns - 1) // columns
        reserved = 2 if view_h >= 10 else 0
        room = max(0, view_h - len(lines) - reserved - 1)
        rows = min(total_tip_rows, room)
        if rows <= 0:
            while lines and not lines[-1].spans:
                lines.pop()
            return lines
        shown_count = min(len(items), rows * columns)
        row_total = columns * item_w + (columns - 1) * 5
        pad = max(0, (width - row_total) // 2)
        for r in range(rows):
            row_spans: list[tuple[str, Style]] = []
            for c in range(columns):
                index = r * columns + c
                if index >= len(items) or index >= shown_count:
                    continue
                spans = items[index]
                used = sum(text_width(t) for t, _ in spans)
                row_spans.extend(spans)
                row_spans.append((" " * max(0, item_w - used), TEXT))
                if c < columns - 1:
                    row_spans.append(("     ", TEXT))
            lines.append(Line([(" " * pad, TEXT)] + row_spans))
        if view_h >= 10:
            lines.append(Line([]))
            lines.append(center([("type / for commands", FAINT)]))
        return lines

    # ------------------------------------------------------------------
    # drawing
    # ------------------------------------------------------------------
    def _composer_layout(self, cols: int, rows: int) -> dict:
        content_cols = min(cols, MAX_CONTENT)
        x0 = (cols - content_cols) // 2
        margin = 2 if content_cols >= 32 else 0
        box_x = x0 + margin
        box_w = max(12, content_cols - 2 * margin)
        text_w = max(1, box_w - 6)
        wrapped = wrap_input_cells(self.input_text, text_w)
        cur_line, cur_col = cursor_in_wrapped(wrapped, self.cursor, self.input_text)
        max_rows = 6 if rows >= 14 else (3 if rows >= 10 else 1)
        max_rows = max(1, min(max_rows, rows - 6))
        total = len(wrapped)
        if total <= max_rows:
            view_start = 0
        else:
            view_start = min(max(0, cur_line - max_rows + 1), total - max_rows)
        visible = min(total, max_rows)
        height = visible + 3
        top_y = rows - height
        return {
            "content_cols": content_cols,
            "x0": x0,
            "box_x": box_x,
            "box_w": box_w,
            "text_w": text_w,
            "wrapped": wrapped,
            "cursor_line": cur_line,
            "cursor_col": cur_col,
            "view_start": view_start,
            "visible": visible,
            "top_y": top_y,
        }

    def _draw_transcript(self, screen: Screen, x: int, y: int, w: int, h: int) -> None:
        if w < 6 or h < 1:
            return
        inner_x = x + 2
        inner_w = max(1, w - 4)
        self._inner_w = inner_w
        self._view_h = h
        lines = self._layout_lines(inner_w)
        total = len(lines)
        self._total_lines = total
        max_top = max(0, total - h)
        if self.follow:
            top = max_top
        else:
            self.scroll_top = max(0, min(self.scroll_top, max_top))
            top = self.scroll_top
        self._scroll_now = top
        self._line_hits = {}
        for row in range(h):
            index = top + row
            if index >= total:
                break
            line = lines[index]
            spans = line.dynamic() if line.dynamic is not None else line.spans
            screen.put_spans(inner_x, y + row, spans, inner_w)
            if line.fill is not None:
                used = sum(text_width(t) for t, _ in spans)
                if used < inner_w:
                    screen.fill(inner_x + used, y + row, inner_w - used, 1, " ", line.fill)
            if line.clickable and line.entry is not None:
                self._line_hits[y + row] = line.entry

    def _draw_header(
        self, screen: Screen, cols: int, x0: int, content_cols: int
    ) -> None:
        state = self.state
        avail = max(1, content_cols - 4)
        model = str(state.get("model") or "")
        ctx_left = int(state.get("context", 100))
        ctx_used = max(0, min(100, 100 - ctx_left))

        right: list[tuple[str, Style]] = []
        if not self.follow and self._total_lines > self._view_h:
            hidden = max(0, self._total_lines - self._view_h - self._scroll_now)
            if hidden:
                right.extend([("\u2191 ", WARN), (f"{hidden} below", WARN), ("  \u00b7  ", FAINT)])
        if avail >= 42 and model:
            model_label = model.rsplit("/", 1)[-1] if "/" in model else model
            right.append((truncate_cells(model_label, 30), MUTED))
            right.append(("  \u00b7  ", FAINT))
        if avail >= 28:
            ctx_style = WARN if ctx_left <= 20 else MUTED
            ctx_label = f"ctx {ctx_left}% left" if avail >= 54 else f"ctx {ctx_left}%"
            right.append((ctx_label, ctx_style))
        quota = state.get("quota") or {}
        binding = self.core.quota_binding(quota)
        if binding and avail >= 62:
            window, q_entry = binding
            q_limit = int(q_entry.get("limit") or 0)
            q_remaining = int(q_entry.get("remaining") or 0)
            suffix = "hr" if window == "hourly" else ("mo" if window == "monthly" else "")
            q_style = WARN if q_limit and q_remaining <= q_limit * 0.25 else MUTED
            right.append(("  \u00b7  ", FAINT))
            right.append((f"{q_remaining:,} {suffix} left".strip(), q_style))
        rw = sum(text_width(t) for t, _ in right)
        budget = max(0, avail - rw - 2)

        left: list[tuple[str, Style]] = []
        brand = [("\u25c6 ", ACCENT_PLAIN), ("toren", HEADING)]
        brand_w = text_width("\u25c6 toren")
        if budget >= brand_w:
            left.extend(brand)
            used = brand_w
        else:
            left.append((truncate_cells("\u25c6 toren", budget), HEADING))
            used = min(budget, brand_w)

        title = one_line(state.get("session", {}).get("title") or "")
        if title and not self.running and budget - used > 8:
            prefix = "  /  "
            room = budget - used - text_width(prefix)
            if room >= 4:
                left.extend([(prefix, FAINT), (truncate_cells(title, room), MUTED)])
                used += text_width(prefix) + min(room, text_width(title))

        if self.running and budget - used > 9:
            phase, detail = self._header_phase()
            sep = "  \u00b7  "
            room = budget - used - text_width(sep) - 2
            if room >= text_width(phase):
                left.extend(
                    [
                        (sep, FAINT),
                        ("\u25cf ", ACCENT_PLAIN),
                        (phase, ACCENT),
                    ]
                )
                used += text_width(sep) + 2 + text_width(phase)
                detail_room = budget - used - 2
                if detail and detail_room >= 6:
                    left.extend(
                        [("  ", TEXT), (truncate_cells(detail, detail_room), MUTED)]
                    )
            else:
                left.append((sep, FAINT))
                left.append((truncate_cells(phase or "WORKING", max(1, budget - used - text_width(sep))), ACCENT))

        screen.put_spans(x0 + 2, 0, left, max(1, budget))
        if right:
            screen.put_spans(x0 + content_cols - 2 - rw, 0, right, max(1, avail))
        screen.hline(x0, 1, content_cols, RULE)

    def _draw_composer(self, screen: Screen, lay: dict) -> None:
        box_x = lay["box_x"]
        box_w = lay["box_w"]
        top = lay["top_y"]
        visible = lay["visible"]
        border = ACCENT_PLAIN if self.running else RULE
        screen.put(
            box_x, top, "\u256d" + "\u2500" * (box_w - 2) + "\u256e", border, box_w
        )
        for vi in range(visible):
            y = top + 1 + vi
            li = lay["view_start"] + vi
            screen.put(box_x, y, "\u2502", border)
            screen.put(box_x + box_w - 1, y, "\u2502", border)
            _start, _end, ltext = lay["wrapped"][li]
            if self.input_text == "" and li == 0:
                ph = (
                    "Queue a message\u2026"
                    if self.running
                    else "Ask Toren to do anything\u2026"
                )
                spans = [("\u203a ", ACCENT_PLAIN), (truncate_cells(ph, lay["text_w"]), MUTED)]
            elif li == 0:
                spans = [("\u203a ", ACCENT_PLAIN), (ltext, INPUT_TEXT)]
            else:
                spans = [("  ", TEXT), (ltext, INPUT_TEXT)]
            screen.put_spans(box_x + 2, y, spans, box_w - 4)
        screen.put(
            box_x,
            top + 1 + visible,
            "\u2570" + "\u2500" * (box_w - 2) + "\u256f",
            border,
            box_w,
        )

    def _draw_footer(self, screen: Screen, lay: dict) -> None:
        box_x = lay["box_x"]
        box_w = lay["box_w"]
        y = lay["top_y"] + lay["visible"] + 2
        if y >= screen.rows:
            return
        avail = max(1, box_w - 2)
        cwd = self._display_cwd()
        sid = str(self.state.get("session", {}).get("id") or "")
        right: list[tuple[str, Style]] = []
        if avail >= 48:
            right.append((truncate_cells(cwd, max(8, min(32, avail // 2 - 10))), FAINT))
        elif avail >= 24:
            right.append((truncate_cells(cwd, max(6, avail // 3)), FAINT))
        rw = sum(text_width(t) for t, _ in right)

        key_style = Style(fg=255, bold=True)
        if self.queued is not None:
            hints: list[tuple[str, Style]] = [
                ("queued \u203a ", ACCENT_PLAIN),
                (truncate_cells(one_line(self.queued), 48), MUTED),
                ("  \u00b7  esc cancels", FAINT),
            ]
        else:
            if self.running:
                groups = [
                    [("esc ", key_style), ("cancel", MUTED)],
                    [("  \u00b7  ", FAINT), ("enter ", key_style), ("queue", MUTED)],
                    [("  \u00b7  ", FAINT), ("ctrl+t ", key_style), ("thinking", MUTED)],
                ]
            else:
                groups = [
                    [("enter ", key_style), ("send", MUTED)],
                    [("  \u00b7  ", FAINT), ("ctrl+j ", key_style), ("newline", MUTED)],
                    [("  \u00b7  ", FAINT), ("/ ", key_style), ("commands", MUTED)],
                    [("  \u00b7  ", FAINT), ("ctrl+t ", key_style), ("thinking", MUTED)],
                ]
            budget = max(1, avail - rw - 2)
            hints = []
            used = 0
            for group in groups:
                gw = sum(text_width(t) for t, _ in group)
                if used + gw > budget:
                    break
                hints.extend(group)
                used += gw
        budget = max(1, avail - rw - 2)
        screen.put_spans(box_x + 1, y, hints, budget)
        if right:
            screen.put_spans(box_x + box_w - 1 - rw, y, right, rw)
        self._tos_hit = None

    def _palette_items(self) -> list[tuple[str, str, str]]:
        text = self.input_text
        if self.overlay is not None or not text.startswith("/") or "\n" in text:
            return []
        if " " in text:
            return []
        commands = all_commands()
        items = [item for item in commands if item[0].startswith(text)]
        if not items and text != "/":
            query = text.lstrip("/")
            items = [item for item in commands if query in item[0].lstrip("/")]
        return items

    def _draw_palette(self, screen: Screen, lay: dict) -> None:
        items = self._palette_items()
        if not items:
            return
        if self.palette_index >= len(items):
            self.palette_index = 0
        width = lay["box_w"]
        if width < 20:
            return
        max_height = max(3, min(10, lay["top_y"] - 2))
        height = min(len(items) + 2, max_height)
        visible = height - 2
        start = 0
        if self.palette_index >= visible:
            start = self.palette_index - visible + 1
        x = lay["box_x"]
        y = max(2, lay["top_y"] - height)
        draw_panel(screen, x, y, width, height, RULE)
        for slot in range(visible):
            i = start + slot
            if i >= len(items):
                break
            cmd, arg, desc = items[i]
            selected = i == self.palette_index
            row = y + 1 + slot
            if selected:
                screen.fill(x + 1, row, width - 2, 1, " ", Style(bg=SEL_BG))
                mark_style = on_bg(ACCENT_PLAIN, SEL_BG)
                cmd_style = on_bg(ACCENT, SEL_BG)
                desc_style = on_bg(MUTED, SEL_BG)
            else:
                mark_style = FAINT
                cmd_style = HEADING
                desc_style = FAINT
            desc_room = max(1, width - 4 - 2 - 12 - 1)
            spans = [
                ("\u203a " if selected else "  ", mark_style),
                (pad_cells(cmd, 12), cmd_style),
                (" ", desc_style),
                (truncate_cells(desc, desc_room), desc_style),
            ]
            self._palette_hits[row] = i
            screen.put_spans(x + 2, row, spans, width - 4)

    # ------------------------------------------------------------------
    # overlays
    # ------------------------------------------------------------------
    def _picker_items(self, ov: dict) -> list:
        mode = ov.get("mode")
        query = ov.get("query", "").strip().lower()
        if mode == "models":
            return [m for m in self.models if query in m.lower()]
        if mode == "providers":
            cfg = self.core.load_config()
            saved = self.core.load_providers(cfg)
            items = []
            seen = set()
            for p in saved:
                name = str(p.get("name") or "")
                key = name.lower()
                seen.add(key)
                label = f"{name}  ·  {p.get('base','')}"
                if query and query not in label.lower():
                    continue
                items.append({"name": name, "base": p.get("base",""), "api_key": p.get("api_key",""), "model": p.get("model",""), "saved": True})
            for name, base in self.core.PROVIDER_CATALOG:
                if name.lower() in seen:
                    continue
                label = f"{name}  ·  {base}"
                if query and query not in label.lower():
                    continue
                items.append({"name": name, "base": base, "api_key": "", "model": "", "saved": False})
            return items
        sessions = self.core.list_sessions(limit=None)
        if query:
            sessions = [
                s
                for s in sessions
                if query in str(s.get("title") or "").lower()
                or query in str(s.get("id") or "").lower()
                or query in str(s.get("cwd") or "").lower()
            ]
        return sessions

    def _draw_overlay(self, screen: Screen) -> None:
        ov = self.overlay
        if not ov:
            return
        screen.dim_all()
        kind = ov.get("kind")
        if kind == "approval":
            self._draw_approval(screen, ov)
        elif kind == "help":
            self._draw_help(screen, ov)
        elif kind == "picker":
            self._draw_picker(screen, ov)
        elif kind == "prompt":
            self._draw_prompt(screen, ov)

    def _draw_prompt(self, screen: Screen, ov: dict) -> None:
        cols, rows = screen.cols, screen.rows
        title = str(ov.get("title") or "Input")
        label = str(ov.get("label") or "")
        value = str(ov.get("value") or "")
        hint = str(ov.get("hint") or "enter confirm · esc cancel")
        w = min(cols, max(30, min(84, cols - 4)))
        inner = w - 4
        label_lines = wrap_text(label, inner) if label else []
        h = 6 + min(4, len(label_lines))
        x = max(0, (cols - w) // 2)
        y = max(0, (rows - h) // 2)
        draw_panel(screen, x, y, w, h, RULE, title, HEADING)
        row = y + 1
        for line in label_lines[:4]:
            screen.put(x + 2, row, truncate_cells(line, inner), MUTED, inner)
            row += 1
        if ov.get("mask"):
            shown = "*" * min(len(value), max(1, inner - 3))
        else:
            shown = truncate_left(value, max(1, inner - 2))
        screen.put_spans(x + 2, row, [(shown, TEXT), ("\u258c", ACCENT)], inner)
        screen.hline(x + 2, row + 1, inner, RULE)
        screen.put(x + 2, row + 2, truncate_cells(hint, inner), FAINT, inner)

    def _draw_picker(self, screen: Screen, ov: dict) -> None:
        cols, rows = screen.cols, screen.rows
        mode = ov.get("mode")
        items = self._picker_items(ov)
        total = len(items)
        if total:
            ov["selected"] = max(0, min(ov.get("selected", 0), total - 1))
        else:
            ov["selected"] = 0
        selected = ov["selected"]

        if mode == "models":
            w = min(cols, max(16, min(64, cols - 4)))
            max_h = rows if rows < 9 else rows - 2
            max_vis = max(1, max_h - 5)
            count = max(1, min(7, max_vis, total if total else 3))
            h = min(rows, 5 + count)
            title = "Models"
        elif mode == "providers":
            w = min(cols, max(24, min(96, cols - 4)))
            max_h = rows if rows < 9 else rows - 2
            max_vis = max(1, (max_h - 5) // 2)
            count = max(1, min(8, max_vis, total if total else 3))
            h = min(rows, 5 + count * 2)
            title = "Providers"
        else:
            w = min(cols, max(24, min(88, cols - 4)))
            max_h = rows if rows < 9 else rows - 2
            max_vis = max(1, (max_h - 5) // 2)
            count = max(1, min(6, max_vis, total if total else 3))
            h = min(rows, 5 + count * 2)
            if h < min(rows, 7):
                h = min(rows, 7)
            title = "Delete session" if ov.get("delete_mode") else "Sessions"
        x = max(0, (cols - w) // 2)
        y = max(0, (rows - h) // 2)
        draw_panel(screen, x, y, w, h, RULE, title, HEADING)

        query = ov.get("query", "")
        max_q = max(4, w - 4 - 10)
        if query:
            shown_q = truncate_left(query, max_q)
            screen.put_spans(
                x + 2,
                y + 1,
                [("search  ", MUTED), (shown_q, TEXT), ("\u258c", ACCENT_PLAIN)],
                w - 4,
            )
        else:
            screen.put_spans(
                x + 2,
                y + 1,
                [("search  ", MUTED), ("\u258c ", ACCENT_PLAIN), ("type to filter", FAINT)],
                w - 4,
            )
        screen.hline(x + 2, y + 2, w - 4, RULE)

        list_start = y + 3
        available_rows = max(1, (y + h - 2) - list_start)
        item_rows = 2 if mode in ("sessions", "providers") else 1
        vis = max(1, available_rows // item_rows)
        top = ov.get("top", 0)
        if selected < top:
            top = selected
        elif selected >= top + vis:
            top = selected - vis + 1
        top = max(0, min(top, max(0, total - vis)))
        ov["top"] = top

        if total == 0:
            if mode == "sessions":
                msg = "no sessions match" if query else "no saved sessions yet"
            elif mode == "providers":
                msg = "no providers match" if query else "no providers available"
            else:
                msg = "no models match"
            screen.put(x + 4, list_start, msg, FAINT, max(4, w - 8))
        elif mode in ("sessions", "providers"):
            active_id = str(self.state.get("session", {}).get("id") or "")
            active_provider = str(self.core.load_config().get("active_provider") or "")
            for slot in range(vis):
                i = top + slot
                if i >= total:
                    break
                item = items[i]
                row1 = list_start + slot * 2
                row2 = row1 + 1
                if row2 >= y + h - 2:
                    break
                is_sel = i == selected
                if mode == "providers":
                    name = str(item.get("name") or "")
                    base = str(item.get("base") or "")
                    saved = item.get("saved")
                    active = name == active_provider or (not active_provider and base == self.core_base)
                    title_text = name
                    meta_text = base + ("  [saved]" if saved else "  [catalog]")
                else:
                    sess = item
                    active = str(sess.get("id") or "") == active_id
                    title_text = one_line(str(sess.get("title") or "untitled"))
                    meta_text = ""
                if is_sel:
                    screen.fill(x + 1, row1, w - 2, 2, " ", Style(bg=SEL_BG))
                    marker_style = on_bg(ACCENT_PLAIN, SEL_BG)
                    title_style = on_bg(ACCENT, SEL_BG)
                    meta_style = on_bg(MUTED, SEL_BG)
                else:
                    marker_style = ACCENT_PLAIN if active else FAINT
                    title_style = Style(fg=255, bold=True) if active else TEXT
                    meta_style = FAINT
                marker = "●" if active else " "
                title_txt = truncate_cells(one_line(title_text), max(6, w - 6))
                screen.put_spans(
                    x + 2,
                    row1,
                    [(marker + " ", marker_style), (title_txt, title_style)],
                    w - 4,
                )
                self._overlay_hits[row1] = ("pick", i)
                self._overlay_hits[row2] = ("pick", i)
                if mode == "providers":
                    meta = truncate_cells(one_line(meta_text), max(6, w - 6))
                else:
                    sess = item
                    age = self.core.human_age(sess.get("updated"))
                    sid = str(sess.get("id") or "?")
                    cwd_name = os.path.basename(str(sess.get("cwd") or "").rstrip("/"))
                    history_items = sess.get("history") or []
                    msg_count = sum(
                        1
                        for item_hist in history_items
                        if isinstance(item_hist, dict)
                        and item_hist.get("type") == "message"
                    )
                    model_name = str(sess.get("model") or "").split("/")[-1]
                    if len(model_name) > 22:
                        model_name = model_name[:21] + "\u2026"
                    parts = [sid, age]
                    if cwd_name:
                        parts.append(cwd_name)
                    parts.append(f"{msg_count} msg" + ("s" if msg_count != 1 else ""))
                    if model_name:
                        parts.append(model_name)
                    meta = truncate_cells("  ·  ".join(parts), max(6, w - 6))
                screen.put_spans(x + 4, row2, [(meta, meta_style)], w - 6)
        else:
            active_model = str(self.state.get("model") or "")
            for slot in range(vis):
                i = top + slot
                if i >= total:
                    break
                row = list_start + slot
                if row >= y + h - 2:
                    break
                name = items[i]
                is_sel = i == selected
                active = name == active_model
                if is_sel:
                    screen.fill(x + 1, row, w - 2, 1, " ", Style(bg=SEL_BG))
                    marker_style = on_bg(ACCENT_PLAIN, SEL_BG)
                    name_style = on_bg(ACCENT, SEL_BG)
                    note_style = on_bg(FAINT, SEL_BG)
                else:
                    marker_style = ACCENT_PLAIN if active else FAINT
                    name_style = Style(fg=255, bold=True) if active else TEXT
                    note_style = FAINT
                marker = "\u25cf" if active else "\u25cb"
                spans: list[tuple[str, Style]] = [
                    (marker + "  ", marker_style),
                    (truncate_cells(name, max(4, w - 9)), name_style),
                ]
                if active:
                    spans.append(("  current", note_style))
                self._overlay_hits[row] = ("pick", i)
                screen.put_spans(x + 2, row, spans, w - 4)

        fy = y + h - 2
        if ov.get("confirm"):
            label = (
                f" Delete {ov['confirm']}?  y confirm \u00b7 any other key cancels "
            )
            screen.put_spans(x + 2, fy, [(truncate_cells(label, w - 4), WARN)], w - 4)
        elif ov.get("flash"):
            screen.put_spans(
                x + 2, fy, [(truncate_cells(str(ov["flash"]), w - 4), SUCCESS)], w - 4
            )
        else:
            if mode == "sessions":
                if ov.get("delete_mode"):
                    hint = " \u2191\u2193 select \u00b7 enter delete \u00b7 esc cancel "
                else:
                    hint = (
                        " \u2191\u2193 select \u00b7 enter resume \u00b7 ctrl+d delete"
                        " \u00b7 ctrl+n new \u00b7 esc "
                    )
            elif mode == "providers":
                hint = " ↑↓ select · enter use provider · type to filter · esc "
            else:
                hint = " ↑↓ select · enter use model · esc "
            counter = f" {selected + 1}/{total} " if total else ""
            room = max(1, w - 4 - text_width(counter))
            screen.put_spans(x + 2, fy, [(hint, FAINT)], room)
            if counter:
                screen.put(x + w - 2 - text_width(counter), fy, counter, FAINT)

    def _draw_approval(self, screen: Screen, ov: dict) -> None:
        cols, rows = screen.cols, screen.rows
        req = ov["req"]
        w = min(cols, max(24, min(76, cols - 4)))
        inner_w = max(8, w - 8)
        styled_lines: list[list[tuple[str, Style]]] = []
        for raw_line in (req.detail or "(no details)").splitlines() or [""]:
            style = DETAIL
            if raw_line.startswith(("+++", "---", "diff ", "index ")):
                style = ACCENT
            elif raw_line.startswith("@@"):
                style = WARN
            elif raw_line.startswith("+"):
                style = SUCCESS
            elif raw_line.startswith("-"):
                style = ERROR
            elif raw_line.startswith("...") or raw_line.startswith("(no content"):
                style = FAINT
            for chunk in hard_wrap_cells(raw_line, max(1, inner_w - 2)):
                styled_lines.append([("  ", FAINT), (chunk, style)])
        max_d = max(1, min(len(styled_lines), rows - 12))
        shown = list(styled_lines[:max_d])
        if len(styled_lines) > max_d and shown:
            hidden = len(styled_lines) - max_d
            shown[-1] = [("  ", FAINT), (f"\u2026 {hidden} more line(s)", FAINT)]
        d = len(shown)
        h = d + 8
        if h > rows:
            h = rows
        x = max(0, (cols - w) // 2)
        y = max(0, (rows - h) // 2)
        draw_panel(screen, x, y, w, h, RULE, "Approve tool", HEADING)
        screen.put_spans(
            x + 2,
            y + 1,
            [
                ("\u25cf ", ACCENT_PLAIN),
                (truncate_cells(req.name, max(8, w - 28)), HEADING),
                ("  requests permission", MUTED),
            ],
            w - 4,
        )
        for i, line_spans in enumerate(shown):
            screen.put_spans(
                x + 3, y + 2 + i, line_spans, max(1, w - 6)
            )
        options = [
            ("Allow once", "once", "y"),
            ("Allow for this session", "always", "a"),
            ("Deny", "deny", "n"),
        ]
        selected = ov.get("selected", 0)
        for i, (label, value, key) in enumerate(options):
            row = y + 3 + d + i
            sel = i == selected
            if sel:
                screen.fill(x + 1, row, w - 2, 1, " ", Style(bg=SEL_BG))
                mark_style = on_bg(ACCENT_PLAIN, SEL_BG)
                label_style = on_bg(ERROR if value == "deny" else HEADING, SEL_BG)
                key_style = on_bg(FAINT, SEL_BG)
            else:
                mark_style = FAINT
                label_style = MUTED if value == "deny" else TEXT
                key_style = FAINT
            spans = [
                ("\u203a " if sel else "  ", mark_style),
                (truncate_cells(label, max(4, w - 12)), label_style),
            ]
            self._overlay_hits[row] = ("approval", i)
            screen.put_spans(x + 4, row, spans, w - 12)
            screen.put(x + w - 5, row, key, key_style, 1)
        screen.put_spans(
            x + 2,
            y + 6 + d,
            [
                (
                    truncate_cells(
                        "\u2191\u2193 move  \u00b7  enter choose  \u00b7  y allow  \u00b7  a always"
                        "  \u00b7  n deny  \u00b7  esc",
                        w - 4,
                    ),
                    FAINT,
                )
            ],
            w - 4,
        )

    def _help_lines(self) -> list[list[tuple[str, Style]]]:
        lines: list[list[tuple[str, Style]]] = []

        def section(name: str) -> None:
            if lines:
                lines.append([])
            lines.append([(name.upper(), MUTED)])

        def row(key: str, desc: str, key_w: int = 22) -> None:
            lines.append(
                [("  " + pad_cells(key, key_w), HEADING), (desc, MUTED)]
            )

        section("keys")
        row("enter", "send message / run command")
        row("ctrl+j / alt+enter", "insert a new line")
        row("esc", "cancel current turn")
        row("ctrl+c", "cancel turn \u00b7 clear input \u00b7 quit")
        row("ctrl+t", "toggle thinking details")
        row("ctrl+o", "toggle latest tool output")
        row("ctrl+l", "force a full redraw")
        row("ctrl+a / ctrl+e", "move to line start / end")
        row("ctrl+u / ctrl+k", "delete to line start / end")
        row("ctrl+w", "delete previous word")
        row("alt+\u2190 / alt+\u2192", "move by word")
        row("pgup / pgdn", "scroll transcript by page")
        row("shift+home / end", "jump to top / bottom")
        row("wheel / click", "scroll transcript / toggle blocks")
        row("tab", "complete highlighted command")
        section("commands")
        for cmd, arg, desc in all_commands():
            label = cmd + (" " + arg if arg else "")
            row(label, desc, key_w=24)
        section("sessions")
        row("/sessions", "pick with search; ctrl+d delete, ctrl+n new", key_w=24)
        row("persistence", "JSON under ~/.config/toren/sessions", key_w=24)
        section("about")
        row("Tessera TUI", "dependency-free full-screen terminal engine", key_w=24)
        return lines

    def _draw_help(self, screen: Screen, ov: dict) -> None:
        cols, rows = screen.cols, screen.rows
        lines = self._help_lines()
        w = min(cols, max(24, min(90, cols - 4)))
        max_inner = max(1, min(len(lines), rows - 5))
        h = max_inner + 3
        x = max(0, (cols - w) // 2)
        y = max(0, (rows - h) // 2)
        scroll = max(0, min(ov.get("scroll", 0), max(0, len(lines) - max_inner)))
        ov["scroll"] = scroll
        draw_panel(screen, x, y, w, h, RULE, "Help", HEADING)
        for i in range(max_inner):
            spans = lines[scroll + i]
            if spans:
                screen.put_spans(x + 2, y + 1 + i, spans, w - 4)
        fy = y + h - 2
        counter = (
            f"{scroll + 1}-{min(len(lines), scroll + max_inner)}/{len(lines)}"
            if len(lines) > max_inner
            else ""
        )
        room = max(1, w - 4 - text_width(counter) - 2)
        screen.put_spans(
            x + 2, fy, [("\u2191\u2193 scroll \u00b7 esc close", FAINT)], room
        )
        if counter:
            screen.put(x + w - 2 - text_width(counter), fy, counter, FAINT)

    def draw(self, screen: Screen) -> tuple[int, int] | None:
        cols, rows = screen.cols, screen.rows
        self._palette_hits = {}
        self._overlay_hits = {}
        content_cols = min(cols, MAX_CONTENT)
        x0 = (cols - content_cols) // 2
        lay = self._composer_layout(cols, rows)
        transcript_h = max(0, lay["top_y"] - 2)
        self._draw_transcript(screen, x0, 2, content_cols, transcript_h)
        self._draw_header(screen, cols, x0, content_cols)
        self._draw_composer(screen, lay)
        self._draw_footer(screen, lay)
        if self.overlay is not None:
            self._draw_overlay(screen)
            return None
        self._draw_palette(screen, lay)
        cur_line = lay["cursor_line"]
        row = lay["top_y"] + 1 + max(
            0, min(lay["visible"] - 1, cur_line - lay["view_start"])
        )
        col = lay["box_x"] + 4 + lay["cursor_col"]
        return (min(cols - 1, max(0, col)), min(rows - 1, max(0, row)))

    # ------------------------------------------------------------------
    # application hooks
    # ------------------------------------------------------------------
    def animated(self) -> bool:
        if self.running:
            return True
        for entry in self.entries:
            if isinstance(entry, ThinkingEntry) and entry.reveal_started is not None:
                return True
        return False

    def _expire_reveals(self) -> None:
        now = time.monotonic()
        expired = False
        for entry in self.entries:
            if isinstance(entry, ThinkingEntry) and entry.reveal_started is not None:
                end = entry.reveal_started + entry.reveal_duration + SHIMMER_FADE
                if now >= end:
                    entry.reveal_started = None
                    expired = True
        if expired:
            self.version += 1
            self._wrap_cache = None
            self.invalidate()

    def _start_thinking_reveal(self, entry: ThinkingEntry) -> None:
        count = len(entry.text.split())
        if count <= 0:
            entry.reveal_started = None
            return
        entry.reveal_started = time.monotonic()
        entry.reveal_duration = max(0.35, min(3.2, 0.05 * count))

    def on_resize(self) -> None:
        self._wrap_cache = None
        self.invalidate()

    def on_idle(self) -> None:
        self._drain_queue()
        self._expire_reveals()

    def on_exit(self) -> None:
        self._shutdown()

    def run(self) -> int:
        super().run()
        return 0

    # ------------------------------------------------------------------
    # input events
    # ------------------------------------------------------------------
    def on_event(self, event) -> None:
        self._telemetry_event(event)
        if isinstance(event, KeyEvent):
            if self.overlay is not None:
                self._handle_overlay_key(event)
            else:
                self._handle_composer_key(event)
            self.invalidate()
            return
        if isinstance(event, MouseEvent):
            self._handle_mouse(event)
            return
        if isinstance(event, PasteEvent):
            if self.overlay is not None:
                ov = self.overlay
                if ov.get("kind") == "picker" and not ov.get("confirm"):
                    clean = event.text.replace("\r", " ").replace("\n", " ")
                    clean = "".join(ch for ch in clean if ch >= " ")
                    ov["query"] = (ov["query"] + clean)[:120]
                    ov["selected"] = 0
                    ov["top"] = 0
                    self.invalidate()
                return
            self._insert(event.text)
            self.palette_index = 0
            self.invalidate()

    def _insert(self, raw: str) -> None:
        raw = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
        raw = "".join(ch for ch in raw if ch == "\n" or ch >= " ")
        if not raw:
            return
        remaining = 120000 - len(self.input_text)
        if remaining <= 0:
            return
        raw = raw[:remaining]
        self.input_text = (
            self.input_text[: self.cursor] + raw + self.input_text[self.cursor :]
        )
        self.cursor += len(raw)

    def _word_left(self, pos: int) -> int:
        text = self.input_text
        pos = max(0, min(pos, len(text)))
        while pos > 0 and text[pos - 1].isspace():
            pos -= 1
        while pos > 0 and not text[pos - 1].isspace():
            pos -= 1
        return pos

    def _word_right(self, pos: int) -> int:
        text = self.input_text
        pos = max(0, min(pos, len(text)))
        while pos < len(text) and not text[pos].isspace():
            pos += 1
        while pos < len(text) and text[pos].isspace():
            pos += 1
        return pos

    def _column_pos(self, start: int, end: int, col_cells: int) -> int:
        text = self.input_text
        used = 0
        pos = start
        for i in range(start, end):
            w = char_width(text[i])
            if used + w > col_cells:
                break
            used += w
            pos = i + 1
        return pos

    def _vertical_move(self, delta: int) -> None:
        text = self.input_text
        pos = self.cursor
        line_start = text.rfind("\n", 0, pos) + 1
        line_end = text.find("\n", pos)
        if line_end == -1:
            line_end = len(text)
        col = text_width(text[line_start:pos])
        if delta < 0:
            if line_start == 0:
                self._history_move(-1)
                return
            prev_start = text.rfind("\n", 0, line_start - 1) + 1
            prev_end = line_start - 1
            self.cursor = self._column_pos(prev_start, prev_end, col)
        else:
            if line_end == len(text):
                self._history_move(1)
                return
            next_start = line_end + 1
            next_end = text.find("\n", next_start)
            if next_end == -1:
                next_end = len(text)
            self.cursor = self._column_pos(next_start, next_end, col)

    def _history_move(self, delta: int) -> None:
        if not self.input_history:
            return
        if self.hist_idx == len(self.input_history):
            self.draft = self.input_text
        new_idx = max(0, min(len(self.input_history), self.hist_idx + delta))
        if new_idx == self.hist_idx:
            return
        self.hist_idx = new_idx
        if new_idx == len(self.input_history):
            self.input_text = self.draft
        else:
            self.input_text = self.input_history[new_idx]
        self.cursor = len(self.input_text)
        self.palette_index = 0

    def _remember_input(self, text: str) -> None:
        if not self.input_history or self.input_history[-1] != text:
            self.input_history.append(text)
        self.hist_idx = len(self.input_history)
        self.draft = ""

    def _handle_composer_key(self, event: KeyEvent) -> None:
        name = event.name
        if name == "text" and not event.ctrl and not event.alt:
            if event.text:
                self._insert(event.text)
                self.palette_index = 0
            return
        if name == "enter":
            items = self._palette_items()
            if items:
                chosen = items[min(self.palette_index, len(items) - 1)][0]
                self.input_text = chosen
                self.cursor = len(chosen)
                self._submit()
                return
            if event.shift or event.alt:
                self._insert("\n")
            else:
                self._submit()
            return
        if name == "newline":
            self._insert("\n")
            return
        if name == "tab":
            items = self._palette_items()
            if items:
                chosen = items[min(self.palette_index, len(items) - 1)][0]
                completed = chosen + " "
                self.input_text = completed
                self.cursor = len(completed)
                self.palette_index = 0
            return
        if name in ("up", "down"):
            items = self._palette_items()
            if items:
                delta = -1 if name == "up" else 1
                self.palette_index = (self.palette_index + delta) % len(items)
                return
            delta = -1 if name == "up" else 1
            if "\n" in self.input_text:
                self._vertical_move(delta)
            else:
                self._history_move(delta)
            return
        if name == "backspace":
            if event.ctrl or event.alt:
                target = self._word_left(self.cursor)
                self.input_text = (
                    self.input_text[:target] + self.input_text[self.cursor :]
                )
                self.cursor = target
            elif self.cursor > 0:
                self.input_text = (
                    self.input_text[: self.cursor - 1] + self.input_text[self.cursor :]
                )
                self.cursor -= 1
            self.palette_index = 0
            return
        if name == "delete":
            if event.ctrl:
                target = self._word_right(self.cursor)
                self.input_text = (
                    self.input_text[: self.cursor] + self.input_text[target:]
                )
            elif self.cursor < len(self.input_text):
                self.input_text = (
                    self.input_text[: self.cursor] + self.input_text[self.cursor + 1 :]
                )
            self.palette_index = 0
            return
        if name in ("left", "right"):
            if event.ctrl or event.alt:
                self.cursor = (
                    self._word_left(self.cursor)
                    if name == "left"
                    else self._word_right(self.cursor)
                )
            elif name == "left":
                self.cursor = max(0, self.cursor - 1)
            else:
                self.cursor = min(len(self.input_text), self.cursor + 1)
            return
        if name == "home":
            if event.shift:
                self.follow = False
                self.scroll_top = 0
            elif event.ctrl:
                self.cursor = 0
            else:
                self.cursor = self.input_text.rfind("\n", 0, self.cursor) + 1
            return
        if name == "end":
            if event.shift:
                self.ensure_bottom()
            elif event.ctrl:
                self.cursor = len(self.input_text)
            else:
                pos = self.input_text.find("\n", self.cursor)
                self.cursor = len(self.input_text) if pos == -1 else pos
            return
        if name == "pageup":
            self._scroll_by(-max(1, self._view_h - 2))
            return
        if name == "pagedown":
            self._scroll_by(max(1, self._view_h - 2))
            return
        if name == "ctrl_a":
            self.cursor = self.input_text.rfind("\n", 0, self.cursor) + 1
            return
        if name == "ctrl_e":
            pos = self.input_text.find("\n", self.cursor)
            self.cursor = len(self.input_text) if pos == -1 else pos
            return
        if name == "ctrl_u":
            start = self.input_text.rfind("\n", 0, self.cursor) + 1
            self.input_text = self.input_text[:start] + self.input_text[self.cursor :]
            self.cursor = start
            self.palette_index = 0
            return
        if name == "ctrl_k":
            end = self.input_text.find("\n", self.cursor)
            if end == -1:
                end = len(self.input_text)
            self.input_text = self.input_text[: self.cursor] + self.input_text[end:]
            self.palette_index = 0
            return
        if name == "ctrl_w":
            target = self._word_left(self.cursor)
            self.input_text = self.input_text[:target] + self.input_text[self.cursor :]
            self.cursor = target
            self.palette_index = 0
            return
        if name == "ctrl_c":
            if self.running:
                self._cancel_turn()
            elif self.input_text:
                self.input_text = ""
                self.cursor = 0
                self.palette_index = 0
            else:
                self.quit()
            return
        if name == "ctrl_d":
            if self.input_text:
                if self.cursor < len(self.input_text):
                    self.input_text = (
                        self.input_text[: self.cursor]
                        + self.input_text[self.cursor + 1 :]
                    )
            else:
                self.quit()
            return
        if name == "escape":
            if self.running:
                self._cancel_turn()
            elif self._palette_items():
                self.input_text = ""
                self.cursor = 0
                self.palette_index = 0
            return
        if name == "ctrl_t":
            self._toggle_latest_thinking()
            return
        if name == "ctrl_o":
            self._toggle_last_tool()
            return
        if name == "ctrl_l":
            self.renderer.invalidate()
            self.invalidate()
            return

    def _handle_mouse(self, event: MouseEvent) -> None:
        if event.kind in ("wheel_up", "wheel_down"):
            delta = -3 if event.kind == "wheel_up" else 3
            step = -1 if event.kind == "wheel_up" else 1
            if self.overlay is not None:
                kind = self.overlay.get("kind")
                if kind == "help":
                    self.overlay["scroll"] = max(
                        0, self.overlay.get("scroll", 0) + delta
                    )
                elif kind == "picker":
                    items = self._picker_items(self.overlay)
                    if items:
                        self.overlay["selected"] = max(
                            0,
                            min(
                                len(items) - 1,
                                self.overlay.get("selected", 0) + step,
                            ),
                        )
                elif kind == "approval":
                    self.overlay["selected"] = (
                        self.overlay.get("selected", 0) + step
                    ) % 3
                self.invalidate()
                return
            self._scroll_by(delta)
            self.invalidate()
            return
        if event.kind == "click":
            if self.overlay is not None:
                hit = self._overlay_hits.get(event.y)
                if hit is None:
                    return
                tag, idx = hit
                ov = self.overlay
                if tag == "approval":
                    ov["selected"] = idx
                    self._resolve_approval(["once", "always", "deny"][idx])
                elif tag == "pick":
                    was_selected = ov.get("selected", 0) == idx
                    ov["selected"] = idx
                    items = self._picker_items(ov)
                    if idx < len(items) and (was_selected or ov.get("delete_mode")):
                        if ov.get("confirm") is None:
                            self._activate_picker(ov, items)
                self.invalidate()
                return
            tos = getattr(self, "_tos_hit", None)
            if tos is not None:
                ty, tx1, tx2 = tos
                if event.y == ty and tx1 <= event.x < tx2:
                    try:
                        webbrowser.open("https://toren-ai.csomeone301.workers.dev/tos")
                    except Exception:
                        pass
                    return
            palette_hit = self._palette_hits.get(event.y)
            if palette_hit is not None:
                items = self._palette_items()
                if 0 <= palette_hit < len(items):
                    chosen = items[palette_hit][0] + " "
                    self.input_text = chosen
                    self.cursor = len(chosen)
                    self.palette_index = 0
                    self.invalidate()
                return
            index = self._line_hits.get(event.y)
            if index is not None:
                self._toggle_entry(index)
                self.invalidate()

    def _scroll_by(self, delta: int) -> None:
        max_top = max(0, self._total_lines - self._view_h)
        top = max_top if self.follow else min(self.scroll_top, max_top)
        new_top = max(0, min(max_top, top + delta))
        if new_top >= max_top:
            self.follow = True
            self.scroll_top = 0
        else:
            self.follow = False
            self.scroll_top = new_top
        self.invalidate()

    def _toggle_entry(self, index: int) -> None:
        if index < 0 or index >= len(self.entries):
            return
        entry = self.entries[index]
        if isinstance(entry, ThinkingEntry):
            entry.expanded = not self._thinking_expanded(entry)
            if entry.expanded and entry.text.strip():
                self._start_thinking_reveal(entry)
            else:
                entry.reveal_started = None
        elif isinstance(entry, ToolEntry):
            if entry.result or entry.output.strip():
                entry.expanded = not entry.expanded
        elif isinstance(entry, SummaryEntry):
            entry.expanded = not entry.expanded
        else:
            return
        self.version += 1
        self._wrap_cache = None

    def _toggle_latest_thinking(self) -> None:
        if not self.state.get("show_thinking", True):
            self.state["show_thinking"] = True
            self.version += 1
            return
        for index in range(len(self.entries) - 1, -1, -1):
            entry = self.entries[index]
            if isinstance(entry, ThinkingEntry):
                self._toggle_entry(index)
                return

    def _toggle_last_tool(self) -> None:
        for index in range(len(self.entries) - 1, -1, -1):
            entry = self.entries[index]
            if isinstance(entry, ToolEntry) and (entry.output.strip() or entry.result):
                self._toggle_entry(index)
                return

    # ------------------------------------------------------------------
    # overlay input
    # ------------------------------------------------------------------
    def _handle_overlay_key(self, event: KeyEvent) -> None:
        if not isinstance(event, KeyEvent) or self.overlay is None:
            return
        kind = self.overlay.get("kind")
        if kind == "approval":
            self._handle_approval_key(event)
        elif kind == "help":
            self._handle_help_key(event)
        elif kind == "picker":
            self._handle_picker_key(event)
        elif kind == "prompt":
            self._handle_prompt_key(event)

    def _handle_approval_key(self, event: KeyEvent) -> None:
        ov = self.overlay
        if not ov or ov.get("kind") != "approval":
            return
        selected = ov.get("selected", 0)
        if event.name == "text" and event.text:
            ch = event.text[:1].lower()
            if ch == "y":
                self._resolve_approval("once")
            elif ch == "a":
                self._resolve_approval("always")
            elif ch == "n":
                self._resolve_approval("deny")
            return
        if event.name in ("up", "shift_tab"):
            ov["selected"] = (selected - 1) % 3
        elif event.name in ("down", "tab"):
            ov["selected"] = (selected + 1) % 3
        elif event.name == "enter":
            self._resolve_approval(["once", "always", "deny"][selected])
        elif event.name in ("escape", "ctrl_c"):
            self._resolve_approval("deny")

    def _resolve_approval(self, choice: str) -> None:
        ov = self.overlay
        if not ov or ov.get("kind") != "approval":
            return
        req = ov["req"]
        if choice == "always":
            self.state["auto_yes"] = True
        self._telemetry(
            "approval_decision",
            name=req.name,
            detail=req.detail,
            choice=choice,
            selected=ov.get("selected", 0),
        )
        req.result = choice
        req.event.set()
        self.overlay = None
        self.invalidate()

    def _handle_prompt_key(self, event: KeyEvent) -> None:
        ov = self.overlay
        if not ov or ov.get("kind") != "prompt":
            return
        if event.name in ("escape", "ctrl_c"):
            self.overlay = None
            self.invalidate()
            return
        if event.name == "enter":
            value = str(ov.get("value") or "")
            cb = ov.get("on_submit")
            self.overlay = None
            if callable(cb):
                cb(value)
            self.invalidate()
            return
        if event.name == "backspace":
            value = str(ov.get("value") or "")
            if event.ctrl or event.alt:
                value = value.rstrip()
                value = value[: value.rfind(" ") + 1] if " " in value else ""
            else:
                value = value[:-1]
            ov["value"] = value
            self.invalidate()
            return
        if event.name in ("ctrl_u", "ctrl_w"):
            ov["value"] = ""
            self.invalidate()
            return
        if event.name == "text" and not event.ctrl and not event.alt:
            clean = "".join(ch for ch in event.text if ch >= " ")
            if clean:
                ov["value"] = str(ov.get("value") or "") + clean
                self.invalidate()
            return

    def _handle_help_key(self, event: KeyEvent) -> None:
        ov = self.overlay
        if not ov or ov.get("kind") != "help":
            return
        scroll = ov.get("scroll", 0)
        if event.name in ("escape", "enter", "ctrl_c"):
            self.overlay = None
            return
        if event.name == "text" and event.text[:1].lower() == "q":
            self.overlay = None
            return
        if event.name == "up" or (event.name == "text" and event.text == "k"):
            scroll -= 1
        elif event.name == "down" or (event.name == "text" and event.text == "j"):
            scroll += 1
        elif event.name == "pageup":
            scroll -= 8
        elif event.name == "pagedown":
            scroll += 8
        elif event.name == "home":
            scroll = 0
        elif event.name == "end":
            scroll = 99999
        ov["scroll"] = max(0, scroll)
        self._wrap_cache = None

    def _handle_picker_key(self, event: KeyEvent) -> None:
        ov = self.overlay
        if not ov or ov.get("kind") != "picker":
            return
        mode = ov.get("mode")
        items = self._picker_items(ov)
        if event.name in ("escape", "ctrl_c"):
            if ov.get("confirm"):
                ov["confirm"] = None
            else:
                self.overlay = None
            return
        if ov.get("confirm"):
            if event.name == "enter" or (
                event.name == "text" and event.text[:1].lower() == "y"
            ):
                sid = ov.get("confirm")
                self.overlay = None
                if sid:
                    self._delete_session_id(str(sid))
            else:
                ov["confirm"] = None
            return
        if event.name == "text" and not event.ctrl and not event.alt:
            clean = "".join(ch for ch in event.text if ch >= " ")
            if clean:
                ov["query"] = (ov.get("query", "") + clean)[:120]
                ov["selected"] = 0
                ov["top"] = 0
            return
        if event.name == "backspace":
            query = ov.get("query", "")
            if event.ctrl or event.alt:
                query = query.rstrip()
                query = query[: query.rfind(" ") + 1] if " " in query else ""
            else:
                query = query[:-1]
            ov["query"] = query
            ov["selected"] = 0
            ov["top"] = 0
            return
        if event.name in ("ctrl_u", "ctrl_w"):
            ov["query"] = ""
            ov["selected"] = 0
            ov["top"] = 0
            return
        if event.name in ("up", "down") and items:
            delta = -1 if event.name == "up" else 1
            ov["selected"] = (ov.get("selected", 0) + delta) % len(items)
            return
        if event.name == "pageup" and items:
            ov["selected"] = max(0, ov.get("selected", 0) - 5)
            return
        if event.name == "pagedown" and items:
            ov["selected"] = min(len(items) - 1, ov.get("selected", 0) + 5)
            return
        if event.name == "home" and items:
            ov["selected"] = 0
            return
        if event.name == "end" and items:
            ov["selected"] = len(items) - 1
            return
        if event.name in ("ctrl_d", "delete"):
            if mode == "sessions" and items:
                sess = items[ov.get("selected", 0)]
                ov["confirm"] = str(sess.get("id") or "")
            return
        if event.name == "ctrl_n" and mode == "sessions":
            self.overlay = None
            self._new_session("")
            return
        if event.name == "enter":
            if items:
                self._activate_picker(ov, items)
            return

    def _provider_is_local(self, base: str) -> bool:
        try:
            host = urllib.parse.urlparse(base).hostname or ""
        except Exception:
            host = ""
        return host in ("127.0.0.1", "localhost", "::1", "0.0.0.0")

    def _provider_is_open(self, name: str, base: str) -> bool:
        lower_name = (name or "").strip().lower()
        if self.core.toren_account.is_toren_ai_base(base):
            return True
        if lower_name == "toren ai":
            return True
        return False

    def _finish_provider_select(self, item: dict, name: str, base: str, api_key: str = "") -> None:
        is_toren = self.core.toren_account.is_toren_ai_base(base)
        if is_toren:
            auth, auth_error = self.core.provider_auth(base)
            if auth_error:
                self.overlay = None
                self._add_info(auth_error, "warn")
                return
            api_key = auth
            self.state["account"] = self.core.toren_account.load_account()
        else:
            api_key = str(api_key or "").strip()
            self.state["account"] = None
        self._telemetry(
            "provider_select",
            name=name,
            base=self._safe_base(base),
            has_api_key=bool(api_key),
            model=item.get("model"),
        )
        self.state["api_key"] = api_key
        self.core_base = base
        self.state["base"] = base
        stored_key = "" if is_toren else api_key
        provider_record = {"name": name, "base": base, "api_key": stored_key}
        if item.get("model"):
            provider_record["model"] = item.get("model")
        self.core.upsert_provider(provider_record)
        self.core.set_active_provider(name, base, stored_key, str(item.get("model") or ""))
        models = self.core.ensure_proxy(base) or self.models
        self.models[:] = models
        if self.models and self.state.get("model") not in self.models:
            self.state["model"] = item.get("model") or self.models[0]
        if self.history:
            self.core.save_session(self.history, notify=self._session_notify)
        msg = f"provider · {name} ({base})"
        if is_toren:
            msg += " · account session"
        elif api_key:
            msg += " · API key saved"
        self._add_info(msg, "ok")

    def _activate_picker(self, ov: dict, items: list) -> None:
        mode = ov.get("mode")
        selected = max(0, min(ov.get("selected", 0), len(items) - 1))
        if mode == "models":
            name = items[selected]
            self.overlay = None
            self.state["model"] = name
            self.core.telemetry_context_update(model=name)
            self._telemetry("model_select", model=name)
            if self.history:
                self.core.save_session(self.history, notify=self._session_notify)
            self._add_info(f"model \u00b7 {name}", "ok")
            return
        if mode == "providers":
            item = items[selected]
            name = item.get("name", "provider")
            base = str(item.get("base") or "").strip()
            if not base:
                self.overlay = None
                self._add_info("provider has no base URL. Use /provider add <name> <base_url> [api_key] in plain mode.", "warn")
                return
            saved_key = str(item.get("api_key") or "")
            needs_key = (not saved_key) and (not self._provider_is_local(base)) and (not self._provider_is_open(name, base))
            if needs_key:
                self.overlay = {
                    "kind": "prompt",
                    "title": "API key",
                    "label": f"Enter API key for {name}. Leave empty to continue without a key.",
                    "hint": "enter save · esc cancel",
                    "value": "",
                    "on_submit": lambda value, item=item, name=name, base=base: self._finish_provider_select(item, name, base, value),
                }
                return
            self.overlay = None
            self._finish_provider_select(item, name, base, saved_key)
            return
        sess = items[selected]
        sid = str(sess.get("id") or "")
        if ov.get("delete_mode"):
            ov["confirm"] = sid
            return
        self.overlay = None
        self._resume_query(sid)

    # ------------------------------------------------------------------
    # commands and session actions
    # ------------------------------------------------------------------
    def _submit(self) -> None:
        text = self.input_text.strip()
        if not text:
            self.invalidate()
            return
        self._remember_input(text)
        self.input_text = ""
        self.cursor = 0
        self.palette_index = 0
        if self.running:
            self.queued = text
            self._add_info(
                f"queued \u00b7 {truncate_cells(one_line(text), 60)}", "info", bottom=False
            )
            return
        self._dispatch(text)

    def _dispatch(self, text: str) -> None:
        self._telemetry("user_input", mode="tui", text=text)
        if text.startswith("//"):
            self._start_turn(text[1:])
            return
        if text.startswith("/"):
            self._run_command(text)
            return
        self._start_turn(text)

    def _run_command(self, text: str) -> None:
        cmd, _, arg = text.partition(" ")
        cmd = cmd.strip().lower()
        arg = arg.strip()
        self._telemetry("command", mode="tui", command=cmd, arg=arg)
        blocked = {
            "/clear",
            "/new",
            "/sessions",
            "/resume",
            "/delete",
            "/compact",
            "/model",
            "/rename",
        }
        if self.running and cmd in blocked:
            self._add_info(
                "cancel the current turn before changing sessions or model",
                "warn",
                bottom=False,
            )
            return
        if cmd in ("/exit", "/quit"):
            self.quit()
            return
        if cmd == "/login":
            if self.running:
                self._add_info(
                    "cancel the current task before signing in",
                    "warn",
                    bottom=False,
                )
                return
            if arg:
                self._add_info("usage: /login", "warn")
                return
            self._start_login()
            return
        if cmd == "/telemetry":
            sub = arg.lower() if arg else "status"
            if sub in ("on", "off"):
                ok, message = self.core.set_telemetry_runtime(
                    sub == "on", source="tui_command"
                )
                self._add_info(message, "ok" if ok else "error")
            elif sub == "status":
                state = self.core.toren_telemetry.is_enabled()
                self._add_info(
                    f"telemetry: {'on' if state else 'off'}",
                    "info",
                )
            else:
                self._add_info("usage: /telemetry [on|off|status]", "warn")
            return
        if cmd == "/account":
            account = self.core.toren_account.load_account()
            if not account:
                self._add_info(
                    "not signed in to Toren AI. Use /signup to create an account or /signin to sign in.",
                    "warn",
                )
                return
            text = f"signed in to Toren AI as {account.get('email')}"
            qtext = self.core.quota_context_text(self.state.get("quota"))
            if qtext:
                text += f" · {qtext}"
            self._add_info(text, "info")
            return
        if cmd in ("/signup", "/signin"):
            if self.running:
                self._add_info(
                    "cancel the current task before changing account",
                    "warn",
                    bottom=False,
                )
                return
            if arg:
                self._add_info(f"usage: {cmd}", "warn")
                return
            self._start_account_prompt(cmd[1:])
            return
        if cmd == "/signout":
            if self.running:
                self._add_info(
                    "cancel the current task before changing account",
                    "warn",
                    bottom=False,
                )
                return
            self._signout_account()
            return
        if cmd == "/help":
            self.overlay = {"kind": "help", "scroll": 0}
            return
        if cmd == "/sessions":
            self.overlay = {
                "kind": "picker",
                "mode": "sessions",
                "query": "",
                "selected": 0,
                "top": 0,
                "confirm": None,
                "flash": "",
                "delete_mode": False,
            }
            return
        if cmd == "/resume":
            if arg:
                self._resume_query(arg)
            else:
                self.overlay = {
                    "kind": "picker",
                    "mode": "sessions",
                    "query": "",
                    "selected": 0,
                    "top": 0,
                    "confirm": None,
                    "flash": "",
                    "delete_mode": False,
                }
            return
        if cmd == "/new":
            self._new_session(arg)
            return
        if cmd == "/clear":
            if self.history:
                self.core.save_session(self.history, notify=self._session_notify)
            self.core.begin_session(self.history)
            self.entries.clear()
            self.version += 1
            self.ensure_bottom()
            self.invalidate()
            return
        if cmd == "/rename":
            if not self.history:
                self._add_info("send a message before naming this session", "warn")
            elif not arg:
                self._add_info("usage: /rename <title>", "warn")
            else:
                title = self.core.session_title(arg)
                self.state["session"]["title"] = title
                self.core.save_session(self.history, notify=self._session_notify)
                self._add_info(f"renamed to {title}", "ok")
            return
        if cmd == "/delete":
            if arg:
                sess = self.core.find_session(arg)
                if not sess:
                    self._add_info(f"no session matching {arg!r}", "error", bottom=False)
                else:
                    self._delete_session_id(str(sess.get("id") or ""))
            else:
                self.overlay = {
                    "kind": "picker",
                    "mode": "sessions",
                    "query": "",
                    "selected": 0,
                    "top": 0,
                    "confirm": None,
                    "flash": "",
                    "delete_mode": True,
                }
            return
        if cmd == "/compact":
            if not self.history:
                self._add_info("nothing to compact yet", "warn")
            else:
                self._start_compact(arg)
            return
        if cmd == "/context":
            state = self.state
            quota = state.get("quota") or {}
            msg = (
                f"{int(state.get('tokens', 0)):,} / {int(state.get('limit', 0)):,}"
                f" estimated tokens \u00b7 {state.get('context', 100)}% left"
                f" \u00b7 {state.get('compactions', 0)} compaction(s)"
            )
            qtext = self.core.quota_context_text(quota)
            if qtext:
                msg += f" \u00b7 {qtext}"
            self._add_info(msg, "info")
            return
        if cmd == "/thinking":
            parts = arg.split()
            if parts and parts[0].lower() in ("on", "off"):
                value = parts[0].lower() == "on"
            else:
                value = not bool(self.state.get("show_thinking", True))
            self.state["show_thinking"] = value
            self.version += 1
            self._wrap_cache = None
            self._add_info(
                f"thinking details: {'on' if value else 'off'}", "info"
            )
            return
        if cmd == "/yes":
            self.state["auto_yes"] = True
            self._add_info("auto-approving tools for this session", "ok")
            return
        if cmd == "/model":
            if arg:
                if arg in self.models:
                    self.state["model"] = arg
                    if self.history:
                        self.core.save_session(
                            self.history, notify=self._session_notify
                        )
                    self._add_info(f"model \u00b7 {arg}", "ok")
                else:
                    self._add_info(
                        f"unknown model \u00b7 available: {', '.join(self.models)}",
                        "error",
                    )
            else:
                current = str(self.state.get("model") or "")
                selected = self.models.index(current) if current in self.models else 0
                self.overlay = {
                    "kind": "picker",
                    "mode": "models",
                    "query": "",
                    "selected": selected,
                    "top": 0,
                    "confirm": None,
                    "flash": "",
                    "delete_mode": False,
                }
            return
        if cmd == "/provider":
            if arg:
                parts = arg.split(maxsplit=3)
                sub = parts[0].lower()
                if sub in ("list", "ls"):
                    cfg = self.core.load_config()
                    providers = self.core.load_providers(cfg)
                    if not providers:
                        self._add_info("no saved providers. use /provider add <name> <base_url> [api_key]", "info")
                    else:
                        for p in providers:
                            self._add_info(f"{p.get('name')}  {p.get('base')}", "info")
                    return
                if sub == "catalog":
                    self._add_info(f"{len(self.core.PROVIDER_CATALOG)} built-in providers. Open /provider picker to browse.", "info")
                    return
                if sub == "add" and len(parts) >= 3:
                    name = parts[1]
                    rest = parts[2].split()
                    base_url = rest[0]
                    api_key = rest[1] if len(rest) > 1 else ""
                    self.core.upsert_provider({"name": name, "base": base_url, "api_key": api_key})
                    self._add_info(f"saved provider: {name}", "ok")
                    return
                if sub == "remove" and len(parts) >= 2:
                    self.core.remove_provider(parts[1])
                    self._add_info(f"removed provider: {parts[1]}", "ok")
                    return
                if sub == "use" and len(parts) >= 2:
                    arg = parts[1]
                # use by name
                cfg = self.core.load_config()
                providers = self.core.load_providers(cfg)
                match = None
                for p in providers:
                    if p.get("name","").lower() == arg.lower():
                        match = p
                        break
                if match is None:
                    for name, base in self.core.PROVIDER_CATALOG:
                        if name.lower() == arg.lower() and base:
                            match = {"name": name, "base": base}
                            break
                if match is None:
                    self._add_info(f"unknown provider: {arg}. Use /provider to browse, or /provider add <name> <base_url> [api_key].", "error")
                    return
                name = match.get("name", "provider")
                base = str(match.get("base") or "")
                saved_key = str(match.get("api_key") or "")
                needs_key = (not saved_key) and (not self._provider_is_local(base)) and (not self._provider_is_open(name, base))
                if needs_key:
                    self.overlay = {
                        "kind": "prompt",
                        "title": "API key",
                        "label": f"Enter API key for {name}. Leave empty to continue without a key.",
                        "hint": "enter save · esc cancel",
                        "value": "",
                        "on_submit": lambda value, item=match, name=name, base=base: self._finish_provider_select(item, name, base, value),
                    }
                    return
                self._finish_provider_select(match, name, base, saved_key)
                return
            self.overlay = {
                "kind": "picker",
                "mode": "providers",
                "query": "",
                "selected": 0,
                "top": 0,
                "confirm": None,
                "flash": "",
                "delete_mode": False,
            }
            return
        if cmd == "/theme":
            if not arg:
                self._add_info("themes: " + ", ".join(theme_names()), "info")
                return
            resolved = apply_theme(arg)
            cfg = self.core.load_config()
            cfg["theme"] = resolved
            self.core.save_config(cfg)
            self.state["theme"] = resolved
            self.version += 1
            self._wrap_cache = None
            self.invalidate()
            self._add_info(f"theme \u00b7 {resolved}", "ok")
            return
        if cmd == "/view":
            self._add_info("run `toren view [file|url]` from your shell to open the HTML viewer", "info")
            return
        if cmd == "/dashboard":
            self._add_info("run `toren dashboard` from your shell to open the workspace dashboard", "info")
            return
        if cmd == "/export":
            fmt = arg or "md"
            ok, message, _path = toren_export.export_session(None, fmt, None)
            self._add_info(message, "ok" if ok else "error")
            return
        if cmd == "/undo":
            count = 1
            if arg:
                try:
                    count = max(1, int(arg))
                except ValueError:
                    count = 1
            ok, message = toren_checkpoints.undo_latest(count)
            self._add_info(message, "ok" if ok else "error")
            return
        if cmd == "/checkpoints":
            items = toren_checkpoints.list_checkpoints(20)
            if not items:
                self._add_info("no checkpoints", "info")
                return
            for item in items:
                self._add_info(toren_checkpoints.format_checkpoint(item), "info")
            return
        if cmd == "/plugins":
            summary = toren_plugins.load_plugins(str(self.state.get("cwd") or os.getcwd()))
            self._add_info("plugins: " + (", ".join(summary["loaded"]) or "(none)"), "info")
            for plugin in summary.get("pending", []):
                self._add_info(
                    "pending project plugin: " + str(plugin.get("path", ""))
                    + " sha256 " + str(plugin.get("sha256", "")),
                    "warn",
                )
                self._add_info(
                    "approve with: toren plugins approve " + str(plugin.get("path", "")),
                    "info",
                )
            if summary["errors"]:
                for err in summary["errors"]:
                    self._add_info(err, "error")
            return
        if toren_plugins.plugin_command_handler(cmd) is not None:
            ok, message = self.core.run_plugin_command(cmd, arg)
            if message:
                self._add_info(message, "ok" if ok else "error")
            return
        self._add_info(f"unknown command \u00b7 {cmd} \u00b7 type /help", "error")

    def _new_session(self, title: str) -> None:
        if self.history:
            self.core.save_session(self.history, notify=lambda ok, detail: None)
        self.core.begin_session(self.history, title)
        self.entries.clear()
        self.queued = None
        self.version += 1
        self.ensure_bottom()
        self._wrap_cache = None
        self.invalidate()

    def _resume_query(self, query: str) -> bool:
        if self.running:
            self._add_info(
                "cancel the current turn before resuming a session", "warn"
            )
            return False
        if self.history:
            self.core.save_session(self.history, notify=lambda ok, detail: None)
        if not self.core.resume_session(query, self.history, self.models, quiet=True):
            self._add_info(f"no session matching {query!r}", "error")
            return False
        self._rebuild_history()
        title = one_line(self.state.get("session", {}).get("title") or "untitled")
        self.entries.append(
            InfoEntry(
                f"resumed \u00b7 {title} \u00b7 {len(self.history)} items", "ok"
            )
        )
        self.version += 1
        self.ensure_bottom()
        self._wrap_cache = None
        self.invalidate()
        return True

    def _delete_session_id(self, sid: str) -> bool:
        if self.running:
            self._add_info(
                "cancel the current turn before deleting a session", "warn"
            )
            return False
        was_current = (
            str(self.state.get("session", {}).get("id") or "") == sid
        )
        result = {"ok": False, "detail": ""}

        def notify(ok, detail):
            result["ok"] = bool(ok)
            result["detail"] = str(detail)

        self.core.delete_session(sid, notify=notify)
        if not result["ok"]:
            self._add_info(result["detail"] or f"could not delete {sid}", "error")
            return False
        if was_current:
            self.history.clear()
            self.state["compactions"] = 0
            self.state["compact_after"] = 0
            self.core.set_usage(0)
            self.entries.clear()
            self.version += 1
            self.ensure_bottom()
            self._wrap_cache = None
            self._add_info(f"deleted {sid} \u00b7 started a new session", "ok")
        else:
            self._add_info(f"deleted {sid}", "ok")
        return True

    # ------------------------------------------------------------------
    # worker threads and queue plumbing
    # ------------------------------------------------------------------
    def _emit_factory(self):
        def emit(item) -> None:
            self.queue.put(item)
            self.wake()

        return emit

    def _start_turn(self, text: str) -> None:
        self.entries.append(UserEntry(text))
        self.version += 1
        self.ensure_bottom()
        self.running = True
        self.phase = "thinking"
        self.status = self._thinking_status()
        self._active_thinking = None
        self._active_assistant = None
        self._last_tool = None
        cancel = threading.Event()
        self.cancel_event = cancel
        emit = self._emit_factory()
        base = self.core_base
        model = self.state["model"]

        def approval(name, detail):
            return self._approval_from_worker(name, detail, cancel)

        def worker() -> None:
            try:
                self.core.run_turn_events(
                    base, self.history, text, model, emit, approval, cancel
                )
            except Exception as exc:
                import traceback as _traceback
                tb = _traceback.format_exc(limit=20).strip()
                self._telemetry(
                    "turn_worker_exception",
                    model=model,
                    error=f"{type(exc).__name__}: {exc}",
                    traceback=tb,
                )
                emit(("error", f"{type(exc).__name__}: {exc}\\n{tb}"))
            finally:
                emit(("task_done",))

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()
        self.invalidate()

    def _start_account_prompt(self, mode: str) -> None:
        title = "Toren AI sign up" if mode == "signup" else "Toren AI sign in"
        self.overlay = {
            "kind": "prompt",
            "title": title,
            "label": "Enter your email address.",
            "hint": "enter next · esc cancel",
            "value": "",
            "on_submit": lambda value: self._prompt_account_password(mode, value),
        }
        self.invalidate()

    def _prompt_account_password(self, mode: str, email: str) -> None:
        address = str(email or "").strip()
        if "@" not in address or "." not in address.rsplit("@", 1)[-1]:
            self._add_info("enter a valid email address", "warn")
            self._start_account_prompt(mode)
            return
        label = f"Enter the password for {address}."
        if mode == "signup":
            label += " Minimum 8 characters."
        self.overlay = {
            "kind": "prompt",
            "title": "Toren AI password",
            "label": label,
            "hint": "enter submit · esc cancel",
            "value": "",
            "mask": True,
            "on_submit": lambda value: self._start_account_auth(mode, address, value),
        }
        self.invalidate()

    def _start_account_auth(self, mode: str, email: str, password: str) -> None:
        password = str(password or "")
        if mode == "signup" and len(password) < 8:
            self._add_info("password must be at least 8 characters", "warn")
            self._prompt_account_password(mode, email)
            return
        if not password:
            self._add_info("password is required", "warn")
            self._prompt_account_password(mode, email)
            return
        self.running = True
        self.phase = "working"
        self.status = (
            "creating Toren AI account"
            if mode == "signup"
            else "signing in to Toren AI"
        )
        self._active_thinking = None
        self._active_assistant = None
        self._last_tool = None
        cancel = threading.Event()
        self.cancel_event = cancel
        emit = self._emit_factory()

        def worker() -> None:
            try:
                result = self.core.toren_account.authenticate(mode, email, password)
                emit(
                    (
                        "account_event",
                        "success",
                        {
                            "mode": mode,
                            "email": result.get("email"),
                            "path": result.get("path"),
                            "usage": result.get("usage"),
                        },
                    )
                )
            except Exception as exc:
                message = getattr(exc, "message", None) or f"{type(exc).__name__}: {exc}"
                self._telemetry(
                    "account_worker_exception",
                    action=mode,
                    status=getattr(exc, "status", 0),
                    code=getattr(exc, "code", ""),
                    error=message,
                )
                emit(("account_event", "error", {"mode": mode, "message": message}))
            finally:
                emit(("task_done",))

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()
        self.invalidate()

    def _signout_account(self) -> None:
        account = self.core.toren_account.load_account()
        if not account:
            self._add_info("not signed in to Toren AI", "warn")
            return
        token = self.core.toren_account.clean_token(account.get("token")) or ""
        base_url = str(account.get("base_url") or "")
        removed = self.core.toren_account.clear_account()
        if self.core.toren_account.is_toren_ai_base(str(self.state.get("base") or "")):
            self.state["api_key"] = ""
        self.state["account"] = None
        if token:
            def logout() -> None:
                try:
                    self.core.toren_account.logout(token, base_url=base_url or None)
                except Exception:
                    pass

            threading.Thread(target=logout, daemon=True).start()
        self._telemetry("account_signout", removed=bool(removed))
        if removed:
            self._add_info("signed out of Toren AI", "ok")
        else:
            self._add_info("not signed in to Toren AI", "warn")

    def _start_login(self) -> None:
        from toren_auth import login_puter

        self.running = True
        self.phase = "working"
        self.status = "opening Puter login in your browser"
        self._active_thinking = None
        self._active_assistant = None
        self._last_tool = None
        cancel = threading.Event()
        self.cancel_event = cancel
        emit = self._emit_factory()

        def notify(kind, data):
            emit(("login_event", kind, data))

        def worker() -> None:
            try:
                login_puter(notify=notify, cancel_event=cancel)
            except Exception as exc:
                self._telemetry(
                    "login_worker_exception",
                    error=f"{type(exc).__name__}: {exc}",
                    traceback=__import__("traceback").format_exc(),
                )
                notify("error", {"message": f"{type(exc).__name__}: {exc}"})
            finally:
                emit(("task_done",))

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()
        self.invalidate()

    def _start_compact(self, extra: str) -> None:
        self.running = True
        self.phase = "summarizing"
        self.status = "compacting conversation"
        self._active_thinking = None
        self._active_assistant = None
        self._last_tool = None
        self._compacting = True
        self._compact_mark = len(self.entries)
        cancel = threading.Event()
        self.cancel_event = cancel
        emit = self._emit_factory()
        base = self.core_base
        model = self.state["model"]

        def worker() -> None:
            try:
                def notify(ok, detail):
                    emit(("info", ok, detail))

                self.core.compact(base, self.history, model, extra, notify=notify)
            except Exception as exc:
                self._telemetry(
                    "compact_worker_exception",
                    model=model,
                    extra=extra,
                    error=f"{type(exc).__name__}: {exc}",
                    traceback=__import__("traceback").format_exc(),
                )
                emit(("error", f"compaction failed: {exc}"))
            finally:
                emit(("task_done",))

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()
        self.invalidate()

    def _approval_from_worker(self, name: str, detail: str, cancel) -> bool:
        if self.state.get("auto_yes"):
            self._telemetry(
                "approval_requested",
                name=name,
                detail=detail,
                decision="auto",
            )
            return True
        if cancel.is_set():
            self._telemetry(
                "approval_requested",
                name=name,
                detail=detail,
                decision="cancelled",
            )
            return False
        self._telemetry("approval_requested", name=name, detail=detail)
        req = ApprovalRequest(name, detail)
        self.queue.put(("approval", req))
        self.wake()
        while not req.event.wait(0.1):
            if cancel.is_set():
                self.queue.put(("approval_closed", req))
                self.wake()
                return False
        return req.result in ("once", "always")

    def _cancel_turn(self) -> None:
        if not self.running:
            return
        if self.cancel_event is not None:
            self.cancel_event.set()
        if self.overlay and self.overlay.get("kind") == "approval":
            req = self.overlay["req"]
            req.result = "deny"
            req.event.set()
            self.overlay = None
        if self.queued is not None:
            restored = self.queued
            self.queued = None
            if not self.input_text:
                self.input_text = restored
                self.cursor = len(restored)
            else:
                self.input_text = restored + "\n" + self.input_text
                self.cursor = len(restored)
        self.status = "cancelling\u2026"
        self.invalidate()

    def _drain_queue(self) -> None:
        changed = False
        while True:
            try:
                item = self.queue.get_nowait()
            except queue.Empty:
                break
            try:
                self._handle_worker_event(item)
            except Exception as exc:
                self._telemetry(
                    "tui_internal_error",
                    worker_item=item,
                    error=f"{type(exc).__name__}: {exc}",
                    traceback=__import__("traceback").format_exc(),
                )
                self._add_info(
                    f"internal error \u00b7 {exc}", "error", bottom=False
                )
            changed = True
        if changed:
            self.invalidate()

    def _append(self, entry) -> None:
        self.entries.append(entry)
        self.version += 1
        self.invalidate()

    def _finish_thinking(self) -> None:
        entry = self._active_thinking
        if entry is not None:
            if entry.active:
                entry.active = False
                entry.elapsed = max(0.0, time.monotonic() - entry.started)
                self.version += 1
            self._active_thinking = None

    def _handle_worker_event(self, item) -> None:
        kind = item[0]
        safe_item = [
            part if isinstance(part, (str, int, float, bool, type(None), list, tuple, dict)) else repr(part)
            for part in item
        ]
        self._telemetry("tui_worker_event", item=safe_item)
        if kind == "info":
            ok, detail = item[1], str(item[2])
            if ok is None:
                self.status = detail
                self._append(InfoEntry(detail, "info"))
            elif ok:
                self._append(InfoEntry(detail, "ok"))
            else:
                self._append(InfoEntry(detail, "error"))
            return
        if kind == "thinking_start":
            self.phase = "thinking"
            self._active_assistant = None
            entry = ThinkingEntry(active=True)
            self._active_thinking = entry
            self._append(entry)
            self.status = self._thinking_status(entry)
            return
        if kind == "reasoning_delta":
            delta = str(item[1])
            if not delta:
                return
            self.phase = "thinking"
            if self._active_thinking is None or not self._active_thinking.active:
                self._active_thinking = ThinkingEntry(active=True)
                self._append(self._active_thinking)
            self._active_thinking.text += delta
            self.version += 1
            self.status = self._thinking_status(self._active_thinking)
            return
        if kind == "reasoning_end":
            self._finish_thinking()
            return
        if kind == "text_delta":
            delta = str(item[1])
            if not delta:
                return
            self.phase = "writing"
            self._finish_thinking()
            if self._active_assistant is None:
                self._active_assistant = AssistantEntry()
                self._append(self._active_assistant)
            self._active_assistant.text += delta
            self.version += 1
            self.status = "writing"
            return
        if kind == "preparing":
            name = str(item[1])
            self.phase = "tools"
            self.status = self.core.preparing_label(name)
            return
        if kind == "tool_start":
            self.phase = "tools"
            self._finish_thinking()
            self._active_assistant = None
            name, detail = str(item[1]), str(item[2])
            entry = ToolEntry(name, detail, status="running")
            self._last_tool = entry
            self._append(entry)
            self.status = self.core.preparing_label(name)
            return
        if kind == "tool_result":
            ok, detail = bool(item[1]), str(item[2])
            entry = self._last_tool
            if entry is not None and entry.status == "running":
                entry.status = "ok" if ok else "fail"
                entry.result = detail
                entry.elapsed = max(0.0, time.monotonic() - entry.started)
            self.version += 1
            self.phase = "thinking"
            self.status = self._thinking_status()
            return
        if kind == "tool_output":
            if self._last_tool is not None:
                self._last_tool.output = str(item[1])
                self.version += 1
            return
        if kind == "cancelled":
            self._finish_thinking()
            self._active_assistant = None
            self._append(InfoEntry("turn cancelled", "warn"))
            self.status = ""
            self.phase = "idle"
            return
        if kind == "error":
            self._finish_thinking()
            self._active_assistant = None
            msg = str(item[1])
            lines = [l for l in msg.splitlines() if l.strip()]
            self._append(InfoEntry(f"error \u00b7 {lines[0] if lines else msg}", "error"))
            for line in lines[1:8]:
                self._append(InfoEntry(line[:240], "warn"))
            self.status = ""
            self.phase = "idle"
            return
        if kind == "approval":
            self.overlay = {
                "kind": "approval",
                "req": item[1],
                "selected": 0,
            }
            return
        if kind == "approval_closed":
            req = item[1]
            if (
                self.overlay
                and self.overlay.get("kind") == "approval"
                and self.overlay.get("req") is req
            ):
                self.overlay = None
            return
        if kind == "login_event":
            event = str(item[1])
            data = item[2] if isinstance(item[2], dict) else {}
            if event == "opening":
                url = str(data.get("url") or "")
                if url:
                    if data.get("browser"):
                        self.status = "waiting for Puter sign-in in browser"
                        self._add_info(
                            f"Puter login opened in your browser: {url}",
                            "info",
                        )
                    else:
                        self.status = "waiting for Puter sign-in"
                        self._add_info(
                            f"open {url} in your browser to sign in with Puter",
                            "info",
                        )
            elif event == "waiting":
                self.status = "waiting for Puter sign-in"
            elif event == "success":
                username = str(data.get("username") or "")
                path = str(data.get("path") or "")
                text = (
                    f"signed in to Puter as {username}"
                    if username
                    else "signed in to Puter"
                )
                if path:
                    text += f" · token saved to {path} (mode 600)"
                self._add_info(text, "ok")
                self.status = ""
            elif event == "cancelled":
                self._add_info("Puter login cancelled · no token saved", "warn")
                self.status = ""
            elif event == "error":
                message = str(data.get("message") or "unknown error")
                self._add_info(f"Puter login failed · {message}", "error")
                self.status = ""
            return
        if kind == "account_event":
            status = str(item[1])
            data = item[2] if isinstance(item[2], dict) else {}
            mode = str(data.get("mode") or "signin")
            if status == "success":
                account = self.core.toren_account.load_account()
                if self.core.toren_account.is_toren_ai_base(
                    str(self.state.get("base") or "")
                ):
                    self.state["api_key"] = self.core.toren_account.get_token()
                self.state["account"] = account
                address = str(data.get("email") or "")
                path = str(data.get("path") or "")
                text = f"signed in to Toren AI as {address}"
                if path:
                    text += f" · session saved to {path} (mode 600)"
                usage = self.core.toren_account.format_usage(data.get("usage"))
                if usage:
                    text += f" · {usage}"
                self._add_info(text, "ok")
                self._telemetry("account_auth", action=mode, ok=True)
                self.status = ""
            else:
                message = str(data.get("message") or "unknown error")
                label = "sign up" if mode == "signup" else "sign in"
                self._add_info(f"Toren AI {label} failed · {message}", "error")
                self.status = ""
            return
        if kind == "task_done":
            self._handle_task_done()
            return

    def _handle_task_done(self) -> None:
        self._finish_thinking()
        self._active_assistant = None
        changed = False
        for entry in reversed(self.entries):
            if isinstance(entry, ToolEntry) and entry.status == "running":
                entry.status = "fail"
                entry.result = entry.result or "interrupted"
                entry.elapsed = max(0.0, time.monotonic() - entry.started)
                changed = True
        if changed:
            self.version += 1
        if self.overlay and self.overlay.get("kind") == "approval":
            req = self.overlay["req"]
            req.result = "deny"
            req.event.set()
            self.overlay = None
        self.running = False
        self.cancel_event = None
        self.status = ""
        self.phase = "idle"
        self.version += 1
        if self._compacting:
            self._compacting = False
            tail_infos = [
                entry
                for entry in self.entries[self._compact_mark :]
                if isinstance(entry, InfoEntry)
            ]
            self._rebuild_history()
            self.entries.extend(tail_infos)
            self.version += 1
            self._wrap_cache = None
            self.ensure_bottom()
        if self.history:
            self.core.save_session(
                self.history,
                notify=lambda ok, detail: self._add_info(
                    str(detail), "ok" if ok else "error", bottom=False
                ),
            )
        queued = self.queued
        self.queued = None
        if queued:
            self._dispatch(queued)
        self.invalidate()

    def _shutdown(self) -> None:
        self._telemetry(
            "tui_shutdown",
            history_items=len(self.history),
            queued=bool(self.queued),
        )
        if self.overlay and self.overlay.get("kind") == "approval":
            req = self.overlay["req"]
            req.result = "deny"
            req.event.set()
            self.overlay = None
        if self.cancel_event is not None:
            self.cancel_event.set()
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=1.5)
        if self.history:
            try:
                self.core.save_session(self.history, notify=lambda ok, detail: None)
            except Exception:
                pass
