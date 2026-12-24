/* Toren CLI — scripted web recreation of the Tessera TUI.
 *
 * The whole animation is a pure function of time: `render(t)` derives every
 * pixel from `t` (milliseconds). That makes the page pleasant to watch live
 * and frame-exact when recorded in headless Chromium by record_demo.py.
 * No network requests, model calls, or credentials are involved.
 */
(() => {
  "use strict";

  const params = new URLSearchParams(location.search);
  const RECORDING = params.has("record");
  if (RECORDING) document.body.classList.add("recording");

  // -- script ---------------------------------------------------------------

  const CFG = {
    model: "deepseek-v4.1-flash",
    cwd: "~/projects/aurora",
    sessionId: "20261224-9f3a",
    prompt: "Add timeouts and retry to fetch_json in client.py",
    reasoning:
      "The user wants me to add timeouts and retry to fetch_json.\n" +
      "I'll inspect client.py first, then update it and run the tests.",
    sessionTitle: "Add timeouts and retry to fetch_json",
    answer: [
      "Updated **client.py** with a 10s timeout and exponential backoff retry (3 attempts, 0.5s base). Added focused tests for retry and timeout.",
      "- `fetch_json()` now passes `timeout=10` to `urlopen()`",
      "- retries on `URLError` / `TimeoutError` with jittered backoff",
      "- `pytest -q` passes: `4 passed in 0.41s`",
      "Want me to commit this on a new branch?",
    ].join("\n\n"),
  };

  // Timeline (ms). Everything is derived from these marks.
  const TL = {
    fadeIn: 500,
    typeStart: 650,
    typeEnd: 2030,
    send: 2290,
    userIn: 2325,
    welcomeOut: 250,
    thinkStart: 2780,
    thinkDone: 4370,
    thinkCollapse: 260,
    readStart: 4800,
    readDone: 5480,
    editStart: 5840,
    editAsk: 6100,
    editAllow: 7180,
    closeDur: 180,
    editDone: 7720,
    shellStart: 8080,
    shellAsk: 8400,
    shellAllow: 9400,
    shellDone: 10200,
    writeStart: 10500,
    writeDone: 12950,
    fadeOut: 14020,
    total: 14520,
    loopPause: 300,
  };

  const TOOLS = [
    {
      label: "read",
      detail: "client.py",
      start: TL.readStart,
      done: TL.readDone,
      result: "read client.py",
      outputs: ["import json", "import time"],
      more: "… +21 lines",
    },
    {
      label: "edit",
      detail: "client.py",
      start: TL.editStart,
      ask: TL.editAsk,
      allow: TL.editAllow,
      done: TL.editDone,
      result: "edited client.py · 1 replacement(s)",
      outputs: [],
      more: "",
    },
    {
      label: "shell",
      detail: "python -m pytest -q",
      start: TL.shellStart,
      ask: TL.shellAsk,
      allow: TL.shellAllow,
      done: TL.shellDone,
      result: "exit 0",
      outputs: [
        "....                                                                 [100%]",
        "4 passed in 0.41s",
      ],
      more: "",
    },
  ];

  const HINTS_IDLE = [
    ["enter", "send"],
    ["ctrl+j", "newline"],
    ["/", "commands"],
    ["ctrl+t", "thinking"],
  ];
  const HINTS_RUN = [
    ["esc", "cancel"],
    ["enter", "queue"],
    ["ctrl+t", "thinking"],
  ];

  const LOGO_BITS = [
    "111111111111111",
    "111111111111111",
    "......111......",
    "......111......",
    "......111......",
    "......111......",
    "......111......",
  ];

  const THINK_PREFIXES = [
    "the user wants me to ",
    "the user asks me to ",
    "the user asked me to ",
    "the user wants ",
    "the user is asking ",
    "i need to ",
    "i should ",
    "i will ",
    "i'll ",
    "i am going to ",
    "i'm going to ",
    "we need to ",
    "we need ",
    "we should ",
    "we can ",
    "i need ",
    "i can ",
    "let me ",
  ];
  const THINK_FILLERS = ["okay, ", "ok, ", "alright, ", "first, ", "so, "];
  const SHINE_FADE = 0.62; // seconds

  // -- math and text helpers ------------------------------------------------

  const clamp = (v, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
  const norm = (t, a, b) => clamp((t - a) / (b - a));
  const lerp = (a, b, p) => a + (b - a) * p;

  function easeOutCubic(p) {
    p = clamp(p);
    return 1 - Math.pow(1 - p, 3);
  }

  function easeInCubic(p) {
    p = clamp(p);
    return p * p * p;
  }

  function easeInOutCubic(p) {
    p = clamp(p);
    return p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2;
  }

  function esc(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function mixRgb(a, b, p) {
    const r = Math.round(lerp(a[0], b[0], p));
    const g = Math.round(lerp(a[1], b[1], p));
    const bl = Math.round(lerp(a[2], b[2], p));
    return `rgb(${r},${g},${bl})`;
  }

  function mixRgba(a, b, p) {
    const r = Math.round(lerp(a[0], b[0], p));
    const g = Math.round(lerp(a[1], b[1], p));
    const bl = Math.round(lerp(a[2], b[2], p));
    const al = lerp(a[3], b[3], p);
    return `rgba(${r},${g},${bl},${al.toFixed(3)})`;
  }

  function formatDuration(seconds) {
    if (seconds < 0.05) return "0.0s";
    if (seconds < 60) return `${seconds.toFixed(1)}s`;
    const m = Math.floor(seconds / 60);
    const s = Math.floor(seconds % 60);
    return `${m}m ${String(s).padStart(2, "0")}s`;
  }

  function popStyle(t, start, dur = 200, dy = 5, dx = 0) {
    const p = easeOutCubic(norm(t, start, start + dur));
    const y = (1 - p) * dy;
    const x = (1 - p) * dx;
    return {
      p,
      css: `opacity:${p.toFixed(3)};transform:translate(${x.toFixed(2)}px,${y.toFixed(2)}px);`,
    };
  }

  // -- "thinking:" plumbing --------------------------------------------------

  function thinkingTitle(text) {
    for (const rawLine of String(text || "").split("\n")) {
      let line = rawLine.trim();
      line = line.replace(/^[-*•#>]+/, "").trim();
      line = line.replace(/^\d+[.)]\s*/, "");
      if (!line) continue;
      let sentence = line.split(/(?<=[.!?])\s/)[0].trim();
      for (let guard = 0; guard < 5; guard++) {
        let changed = false;
        const lower = sentence.toLowerCase();
        for (const prefix of THINK_PREFIXES) {
          if (lower.startsWith(prefix)) {
            sentence = sentence.slice(prefix.length);
            changed = true;
            break;
          }
        }
        for (const filler of THINK_FILLERS) {
          if (sentence.toLowerCase().startsWith(filler)) {
            sentence = sentence.slice(filler.length);
            changed = true;
            break;
          }
        }
        if (!changed) break;
      }
      sentence = sentence.trim().replace(/[ .,:;!?]+$/g, "");
      if (!sentence) continue;
      if (
        sentence.length > 1 &&
        sentence[0] === sentence[0].toUpperCase() &&
        sentence[1] === sentence[1].toLowerCase()
      ) {
        sentence = sentence[0].toLowerCase() + sentence.slice(1);
      }
      if (sentence.length > 56) {
        let cut = sentence.slice(0, 55);
        if (cut.includes(" ")) cut = cut.slice(0, cut.lastIndexOf(" "));
        sentence = cut.replace(/[ ,.;:]+$/g, "") + "…";
      }
      return sentence;
    }
    return "";
  }

  const REASON_LINES = CFG.reasoning.split("\n").map((line) => line.trim().split(/\s+/));
  const REASON_WORDS = REASON_LINES.flat();
  const REVEAL_START = TL.thinkStart + 70;
  const REVEAL_END = TL.thinkDone - 150;

  function revealAt(index) {
    return REVEAL_START + ((REVEAL_END - REVEAL_START) * index) / REASON_WORDS.length;
  }

  function visibleFirstLine(t) {
    const words = [];
    for (let i = 0; i < REASON_LINES[0].length; i++) {
      if (t >= revealAt(i)) words.push(REASON_LINES[0][i]);
      else break;
    }
    return words.join(" ");
  }

  const THINK_FINAL_TITLE = thinkingTitle(CFG.reasoning);

  function shimmerHTML(text, t) {
    let html = "";
    const phase = t / 112;
    for (let i = 0; i < text.length; i++) {
      const wave = 0.5 + 0.5 * Math.sin(phase - i * 0.62);
      const k = Math.pow(wave, 2.2);
      const r = Math.round(lerp(184, 255, k));
      const g = Math.round(lerp(146, 235, k));
      const b = Math.round(lerp(84, 176, k));
      const glow = k * 7.5;
      html +=
        `<span style="color:rgb(${r},${g},${b});` +
        `text-shadow:0 0 ${glow.toFixed(1)}px rgba(255,208,110,${(k * 0.42).toFixed(3)})">` +
        `${esc(text[i])}</span>`;
    }
    return html;
  }

  function revealWordHTML(word, t, index) {
    const at = revealAt(index);
    if (t < at) return "";
    const age = (t - at) / 1000;
    const p = Math.pow(clamp(age / SHINE_FADE), 0.85);
    const color = mixRgb([255, 244, 216], [148, 143, 134], p);
    const glow = (1 - p) * 0.64;
    return (
      `<span class="think-word" style="color:${color};` +
      `text-shadow:0 0 11px rgba(255,214,140,${glow.toFixed(3)})">${esc(word)}</span>`
    );
  }

  function thinkBodyLinesHTML(t, animate) {
    let index = 0;
    const lines = [];
    for (const line of REASON_LINES) {
      const parts = [];
      for (const word of line) {
        if (animate) {
          const html = revealWordHTML(word, t, index);
          if (html) parts.push(html);
        } else {
          parts.push(`<span class="think-word">${esc(word)}</span>`);
        }
        index += 1;
      }
      lines.push(parts.join(" "));
    }
    return lines.join("<br>");
  }

  function renderThinking(t) {
    if (t < TL.thinkStart) return "";
    const enter = popStyle(t, TL.thinkStart, 210, 5);
    const active = t < TL.thinkDone;
    const collapse = active ? 0 : easeInOutCubic(norm(t, TL.thinkDone, TL.thinkDone + TL.thinkCollapse));
    const expanded = active || collapse < 0.52;
    const arrow = expanded ? "▾" : "▸";
    const elapsed = active
      ? Math.max(0, (t - TL.thinkStart) / 1000)
      : (TL.thinkDone - TL.thinkStart) / 1000;

    let preview = active ? thinkingTitle(visibleFirstLine(t)) : THINK_FINAL_TITLE;
    if (!preview) preview = active ? "…" : THINK_FINAL_TITLE;

    const label = active
      ? shimmerHTML("thinking:", t)
      : `<span style="color:var(--amber-2)">thinking:</span>`;

    let meta = `  ·  ${formatDuration(elapsed)}`;
    if (!active) meta += `  ·  ${REASON_LINES.length} lines`;

    let html =
      `<div class="entry thinking" style="${enter.css}">` +
      `<div class="think-head">` +
      `<span class="think-arrow">${arrow}</span>` +
      `<span class="think-label">${label}</span>` +
      `<span class="think-preview">${esc(preview)}</span>` +
      `<span class="think-meta">${meta}</span>` +
      `</div>`;

    if (active) {
      html +=
        `<div class="think-body" style="height:45px;margin-top:3px;opacity:1">` +
        `<div class="think-body-inner">${thinkBodyLinesHTML(t, true)}</div>` +
        `</div>`;
    } else if (collapse < 1) {
      const h = 45 * (1 - collapse);
      const mt = 3 * (1 - collapse);
      const op = 1 - collapse * 0.92;
      html +=
        `<div class="think-body" style="height:${h.toFixed(2)}px;margin-top:${mt.toFixed(2)}px;opacity:${op.toFixed(3)}">` +
        `<div class="think-body-inner">${thinkBodyLinesHTML(t, false)}</div>` +
        `</div>`;
    }

    html += `</div>`;
    return html;
  }

  // -- tool cards ------------------------------------------------------------

  function renderTool(tool, t) {
    if (t < tool.start) return "";
    const enter = popStyle(t, tool.start, 190, 5);
    const running = t < tool.done;
    const done = t >= tool.done;

    let icon;
    if (running) {
      const angle = ((t * 0.38) % 360).toFixed(1);
      icon =
        `<span class="tool-icon running">` +
        `<span class="ring" style="transform:rotate(${angle}deg)"></span></span>`;
    } else {
      const p = clamp((t - tool.done) / 360);
      let scale = 1;
      let glow = 0;
      if (p < 0.55) {
        const q = p / 0.55;
        scale = 0.52 + 0.65 * easeOutCubic(q);
        glow = 6.5 * (1 - q * 0.35);
      } else {
        const q = (p - 0.55) / 0.45;
        scale = 1.17 - 0.17 * easeOutCubic(q);
        glow = 6.5 * 0.65 * (1 - q);
      }
      icon =
        `<span class="tool-icon ok" style="transform:scale(${scale.toFixed(3)});` +
        `text-shadow:0 0 ${glow.toFixed(1)}px rgba(139,216,139,${(0.6 * (1 - p)).toFixed(3)})">✓</span>`;
    }

    const title = running ? `preparing ${tool.label}..` : tool.label;
    let html = `<div class="entry tool" style="${enter.css}">`;
    html +=
      `<div class="tool-head">${icon}` +
      `<span class="tool-title">${esc(title)}</span>` +
      (tool.detail ? `<span class="tool-detail">${esc(tool.detail)}</span>` : "") +
      `</div>`;

    if (done) {
      const rp = easeOutCubic(norm(t, tool.done + 25, tool.done + 250));
      html +=
        `<div class="tool-result ok" style="opacity:${rp.toFixed(3)};` +
        `transform:translateY(${((1 - rp) * 3).toFixed(2)}px)">${esc(tool.result)}</div>`;

      let delay = 85;
      for (const line of tool.outputs) {
        const q = easeOutCubic(norm(t, tool.done + delay, tool.done + delay + 210));
        if (q > 0) {
          html +=
            `<div class="tool-output" style="opacity:${q.toFixed(3)};` +
            `transform:translateY(${((1 - q) * 3).toFixed(2)}px)">${esc(line)}</div>`;
        }
        delay += 75;
      }
      if (tool.more) {
        const q = easeOutCubic(norm(t, tool.done + delay, tool.done + delay + 210));
        if (q > 0) {
          html +=
            `<div class="tool-output more" style="opacity:${q.toFixed(3)};` +
            `transform:translateY(${((1 - q) * 3).toFixed(2)}px)">${esc(tool.more)}</div>`;
        }
      }
    }

    html += `</div>`;
    return html;
  }

  // -- markdown answer -------------------------------------------------------

  const INLINE_RE = /\*\*([^*]+)\*\*|`([^`]+)`/g;

  function parseInline(text) {
    const segs = [];
    let last = 0;
    let m;
    INLINE_RE.lastIndex = 0;
    while ((m = INLINE_RE.exec(text))) {
      if (m.index > last) segs.push({ text: text.slice(last, m.index), kind: "text" });
      if (m[1] != null) segs.push({ text: m[1], kind: "strong" });
      else segs.push({ text: m[2], kind: "code" });
      last = INLINE_RE.lastIndex;
    }
    if (last < text.length) segs.push({ text: text.slice(last), kind: "text" });
    return segs;
  }

  const segCount = (segs) => segs.reduce((n, s) => n + s.text.length, 0);

  function parseAnswer(src) {
    return src.split(/\n\n+/).map((block) => {
      const lines = block.split("\n").map((line) => line.trim());
      if (lines.every((line) => line.startsWith("- "))) {
        const items = lines.map((line) => parseInline(line.slice(2)));
        return { type: "list", items, count: items.reduce((n, segs) => n + segCount(segs), 0) };
      }
      const segs = parseInline(lines.join(" "));
      return { type: "p", segs, count: segCount(segs) };
    });
  }

  const ANSWER_BLOCKS = parseAnswer(CFG.answer);
  const ANSWER_CHARS = ANSWER_BLOCKS.reduce((n, block) => n + block.count, 0);

  function inlineHTML(segs, budget) {
    let used = 0;
    let html = "";
    for (const seg of segs) {
      if (used >= budget) break;
      const take = Math.min(seg.text.length, budget - used);
      if (take <= 0) continue;
      const part = esc(seg.text.slice(0, take));
      if (seg.kind === "strong") html += `<span class="md-strong">${part}</span>`;
      else if (seg.kind === "code") html += `<span class="md-code">${part}</span>`;
      else html += part;
      used += take;
    }
    return html;
  }

  const WRITE_CARET = `<span class="write-caret"></span>`;

  function renderAnswer(t) {
    const p = norm(t, TL.writeStart, TL.writeDone);
    const writing = t < TL.writeDone;
    let budget = Math.floor(p * ANSWER_CHARS);
    if (!writing) budget = ANSWER_CHARS;
    if (budget <= 0) return "";

    let html = "";
    for (const block of ANSWER_BLOCKS) {
      if (budget <= 0) break;
      if (block.type === "p") {
        const take = Math.min(block.count, budget);
        if (take <= 0) break;
        budget -= take;
        const caret = writing && budget <= 0 ? WRITE_CARET : "";
        html += `<p class="md-p">${inlineHTML(block.segs, take)}${caret}</p>`;
        if (take < block.count) break;
      } else {
        let itemsHtml = "";
        let started = false;
        for (const segs of block.items) {
          if (budget <= 0) break;
          const count = segCount(segs);
          const take = Math.min(count, budget);
          if (take <= 0) break;
          budget -= take;
          started = true;
          const caret = writing && budget <= 0 ? WRITE_CARET : "";
          itemsHtml +=
            `<div class="md-li"><span class="md-bullet">•</span>` +
            `<span class="md-li-text">${inlineHTML(segs, take)}${caret}</span></div>`;
          if (take < count) break;
        }
        if (started) html += `<div class="md-list">${itemsHtml}</div>`;
      }
    }
    return html;
  }

  function renderAssistant(t) {
    if (t < TL.writeStart) return "";
    const enter = popStyle(t, TL.writeStart, 190, 5);
    return (
      `<div class="entry assistant" style="${enter.css}">` +
      `<div class="assistant-head"><span class="diamond">◆</span><span>toren</span></div>` +
      `<div class="assistant-body">${renderAnswer(t)}</div>` +
      `</div>`
    );
  }

  // -- top bar, composer, footer ---------------------------------------------

  function runStatus(t) {
    if (t < TL.thinkDone) {
      const title = thinkingTitle(visibleFirstLine(t));
      return `thinking: ${title || "…"}`;
    }
    if (t < TL.readStart) return `thinking: ${THINK_FINAL_TITLE}`;
    if (t < TL.readDone) return "preparing read..";
    if (t < TL.editStart) return "thinking: …";
    if (t < TL.editDone) return "preparing edit..";
    if (t < TL.shellStart) return "thinking: …";
    if (t < TL.shellDone) return "preparing shell..";
    if (t < TL.writeStart) return "thinking: …";
    return "writing";
  }

  function topLeftHTML(t, running) {
    const brand = `<span class="brand"><span class="diamond">◆</span>toren</span>`;
    if (running) {
      const angle = ((t * 0.38) % 360).toFixed(1);
      return (
        `${brand}<span class="top-sep">·</span>` +
        `<span class="top-spinner"><span class="ring top-ring" style="transform:rotate(${angle}deg)"></span></span>` +
        `<span class="top-status">${esc(runStatus(t))}</span>`
      );
    }
    if (t >= TL.writeDone) {
      const p = easeOutCubic(norm(t, TL.writeDone, TL.writeDone + 260));
      return (
        `${brand}<span class="top-sep" style="opacity:${p.toFixed(3)}">·</span>` +
        `<span class="top-session" style="opacity:${p.toFixed(3)}">${esc(CFG.sessionTitle)}</span>`
      );
    }
    return brand;
  }

  function topRightHTML(t) {
    const ctxLeft = t >= TL.thinkStart ? 99 : 100;
    const ctxP = t >= TL.thinkStart ? easeOutCubic(norm(t, TL.thinkStart, TL.thinkStart + 560)) : 0;
    const labelColor = mixRgb([255, 209, 102], [143, 138, 129], ctxP);
    const usedPct = 100 - ctxLeft;
    const filled = Math.round((usedPct * 8) / 100);
    let cells = "";
    for (let i = 0; i < 8; i++) cells += `<span class="ctx-cell${i < filled ? " on" : ""}"></span>`;
    return (
      `<span class="top-model">${esc(CFG.model)}</span>` +
      `<span class="ctx"><span class="ctx-bar">${cells}</span>` +
      `<span class="ctx-label" style="color:${labelColor}">${ctxLeft}% left</span></span>`
    );
  }

  function hintsHTML(list) {
    return list
      .map(([key, desc]) => `<span class="k">${esc(key)}</span> ${esc(desc)}`)
      .join(`<span class="sep">·</span>`);
  }

  function renderComposer(t, running, els) {
    let input = "";
    if (t < TL.send) {
      const n = Math.floor(norm(t, TL.typeStart, TL.typeEnd) * CFG.prompt.length);
      input = CFG.prompt.slice(0, clamp(n, 0, CFG.prompt.length));
    }
    const typing = input.length > 0 && t < TL.send;
    const blinkOn = t % 1040 < 580;

    let inner = `<span class="prompt-mark">›</span>`;
    if (input) {
      inner +=
        `<span class="composer-text">${esc(input)}</span>` +
        `<span class="caret" style="opacity:1"></span>`;
    } else if (running) {
      inner += `<span class="placeholder">Queue a message…</span>`;
    } else {
      const caretOpacity = typing ? 1 : blinkOn ? 1 : 0;
      inner +=
        `<span class="caret before-placeholder" style="opacity:${caretOpacity}"></span>` +
        `<span class="placeholder">Ask Toren to do anything…</span>`;
    }
    els.composer.innerHTML = inner;
    els.composer.classList.toggle("running", running);

    const flash = t >= TL.send ? Math.max(0, 1 - norm(t, TL.send, TL.send + 280)) : 0;
    els.composer.style.boxShadow =
      flash > 0
        ? `0 0 0 1px rgba(255,209,102,${(flash * 0.11).toFixed(3)}), ` +
          `0 0 ${(30 * flash).toFixed(1)}px rgba(255,196,84,${(flash * 0.13).toFixed(3)})`
        : "";
  }

  function renderFooter(t, running, els) {
    const hints = running ? HINTS_RUN : HINTS_IDLE;
    let right = `<span>${esc(CFG.cwd)}</span>`;
    if (t >= TL.send) {
      const p = easeOutCubic(norm(t, TL.send, TL.send + 300));
      right +=
        `<span class="dot" style="opacity:${p.toFixed(3)}">·</span>` +
        `<span class="sid" style="opacity:${p.toFixed(3)}">${esc(CFG.sessionId)}</span>`;
    }
    els.footer.innerHTML =
      `<div class="hints">${hintsHTML(hints)}</div>` +
      `<div class="foot-right">${right}</div>`;
  }

  // -- approval overlay ------------------------------------------------------

  function activeApproval(t) {
    for (const tool of TOOLS) {
      if (tool.ask == null) continue;
      if (t >= tool.ask && t < tool.allow + TL.closeDur) return tool;
    }
    return null;
  }

  function renderOverlay(t, els) {
    const tool = activeApproval(t);
    if (!tool) {
      if (els.overlay.dataset.open === "1") {
        els.overlay.innerHTML = "";
        els.overlay.style.opacity = "0";
        els.overlay.dataset.open = "0";
      }
      return;
    }
    els.overlay.dataset.open = "1";

    const pIn = easeOutCubic(norm(t, tool.ask, tool.ask + 240));
    let opacity = pIn;
    let dy = (1 - pIn) * 10;
    let scale = 0.965 + 0.035 * pIn;
    if (t >= tool.allow) {
      const pOut = easeInOutCubic(norm(t, tool.allow, tool.allow + TL.closeDur));
      opacity *= 1 - pOut;
      dy -= 6 * pOut;
      scale += 0.012 * pOut;
    }
    const press =
      t >= tool.allow - 140
        ? easeInOutCubic(norm(t, tool.allow - 140, tool.allow))
        : 0;
    const selBg = mixRgba([43, 36, 22, 0.92], [96, 70, 25, 0.96], press);
    const ring = (0.11 + 0.23 * press).toFixed(3);
    const halo = (0.04 + 0.11 * press).toFixed(3);

    els.overlay.style.opacity = opacity.toFixed(3);
    els.overlay.innerHTML =
      `<div class="overlay-backdrop" style="-webkit-backdrop-filter:blur(${(opacity * 2).toFixed(2)}px);backdrop-filter:blur(${(opacity * 2).toFixed(2)}px)"></div>` +
      `<div class="approval" style="transform:translateY(${dy.toFixed(2)}px) scale(${scale.toFixed(4)})">` +
      `<div class="approval-title">approve ${esc(tool.label)}</div>` +
      `<div class="approval-head"><span class="tl">tool </span><span class="tn">${esc(tool.label)}</span><span class="tv"> requests permission</span></div>` +
      `<div class="approval-detail">${esc(tool.detail)}</div>` +
      `<div class="approval-options">` +
      `<div class="approval-opt selected" style="background:${selBg};box-shadow:inset 0 0 0 1px rgba(255,209,102,${ring}), 0 0 18px rgba(255,190,80,${halo})"><span class="mark">▸</span>Allow once</div>` +
      `<div class="approval-opt"><span class="mark"> </span>Allow always&nbsp;&nbsp;·&nbsp;&nbsp;auto-approve tools this session</div>` +
      `<div class="approval-opt deny"><span class="mark"> </span>Deny</div>` +
      `</div>` +
      `<div class="approval-foot">↑↓ move · enter choose · y allow · a always · n deny · esc</div>` +
      `</div>`;
  }

  // -- transcript ------------------------------------------------------------

  function transcriptHTML(t) {
    if (t < TL.userIn) return "";
    let html = "";
    const userEnter = popStyle(t, TL.userIn, 250, 5, -5);
    html +=
      `<div class="user-line" style="${userEnter.css}">` +
      `<span class="user-bar">▌</span><span>${esc(CFG.prompt)}</span></div>`;
    html += renderThinking(t);
    for (const tool of TOOLS) html += renderTool(tool, t);
    html += renderAssistant(t);
    return html;
  }

  // -- boot / render loop ----------------------------------------------------

  const els = {
    stage: document.getElementById("stage"),
    window: document.getElementById("window"),
    topLeft: document.getElementById("top-left"),
    topRight: document.getElementById("top-right"),
    welcome: document.getElementById("welcome"),
    logo: document.getElementById("logo"),
    viewport: document.getElementById("viewport"),
    transcript: document.getElementById("transcript"),
    composer: document.getElementById("composer"),
    footer: document.getElementById("footer"),
    overlay: document.getElementById("overlay"),
  };

  // Build the block-"T" wordmark from LOGO_BITS.
  els.logo.innerHTML = LOGO_BITS.map((row) =>
    [...row].map((bit) => `<i class="${bit === "1" ? "on" : ""}"></i>`).join("")
  ).join("");

  let fitScale = 1;

  function computeFit() {
    if (RECORDING) {
      fitScale = 1;
      return;
    }
    fitScale = Math.min(1, (window.innerWidth - 24) / 1120, (window.innerHeight - 24) / 724);
  }

  function render(t) {
    t = clamp(t, 0, TL.total);

    const wIn = easeOutCubic(norm(t, 0, TL.fadeIn));
    const wOut = easeInOutCubic(norm(t, TL.fadeOut, TL.total));
    const winOp = wIn * (1 - wOut);
    const winY = (1 - wIn) * 8 - wOut * 5;
    els.window.style.opacity = winOp.toFixed(3);
    els.window.style.transform =
      `scale(${(fitScale * (0.992 + 0.008 * wIn)).toFixed(5)}) ` +
      `translateY(${winY.toFixed(2)}px)`;

    const running = t >= TL.send && t < TL.writeDone;
    els.topLeft.innerHTML = topLeftHTML(t, running);
    els.topRight.innerHTML = topRightHTML(t);

    const welcomeP = easeInOutCubic(norm(t, TL.send, TL.send + TL.welcomeOut));
    els.welcome.style.opacity = (1 - welcomeP).toFixed(3);
    els.welcome.style.transform =
      `translateY(${(-10 * welcomeP).toFixed(2)}px) scale(${(1 - 0.012 * welcomeP).toFixed(4)})`;

    els.transcript.innerHTML = transcriptHTML(t);
    const available = els.viewport.clientHeight - 16;
    const scroll = Math.max(0, els.transcript.scrollHeight - available);
    els.transcript.style.transform = `translateY(${(-scroll).toFixed(2)}px)`;

    renderComposer(t, running, els);
    renderFooter(t, running, els);
    renderOverlay(t, els);
  }

  let playing = !RECORDING;
  let currentT = 0;
  let startStamp = 0;
  let rafId = 0;

  function tick(now) {
    if (!playing) return;
    const loopLength = TL.total + TL.loopPause;
    const elapsed = (now - startStamp) % loopLength;
    currentT = Math.min(elapsed, TL.total);
    render(currentT);
    rafId = requestAnimationFrame(tick);
  }

  function play(fromT = currentT) {
    playing = true;
    currentT = clamp(fromT, 0, TL.total);
    startStamp = performance.now() - currentT;
    cancelAnimationFrame(rafId);
    rafId = requestAnimationFrame(tick);
  }

  function pause() {
    playing = false;
    cancelAnimationFrame(rafId);
  }

  function replay() {
    cancelAnimationFrame(rafId);
    currentT = 0;
    render(0);
    startStamp = performance.now();
    playing = true;
    rafId = requestAnimationFrame(tick);
  }

  window.addEventListener("resize", () => {
    computeFit();
    if (!playing) render(currentT);
  });

  window.addEventListener("keydown", (event) => {
    if (RECORDING) return;
    if (event.code === "Space") {
      event.preventDefault();
      if (playing) pause();
      else play(currentT);
    } else if (event.key === "r" || event.key === "R") {
      event.preventDefault();
      replay();
    }
  });

  computeFit();
  render(0);

  const api = {
    duration: TL.total,
    fps: 20,
    seek(ms) {
      pause();
      currentT = clamp(Number(ms) || 0, 0, TL.total);
      render(currentT);
      return currentT;
    },
    play,
    pause,
    replay,
    ready: false,
  };
  window.__torenDemo = api;

  const finishBoot = () => {
    computeFit();
    render(0);
    api.ready = true;
    if (!RECORDING) {
      startStamp = performance.now();
      playing = true;
      rafId = requestAnimationFrame(tick);
    }
  };

  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(finishBoot);
  } else {
    finishBoot();
  }
})();
