const INSTALL_COMMAND =
  "curl -fsSL https://github.com/wigmastrrrrrrrrjr/toren/releases/latest/download/install.sh | bash";

const html = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Toren AI</title>
    <meta name="description" content="Toren is a terminal coding agent built by the toren AI team.">
    <style>
      :root {
        color-scheme: dark;
        --bg: #0b0a08;
        --panel: #141210;
        --border: rgba(255, 209, 102, 0.2);
        --text: #f2ece1;
        --muted: #a39c90;
        --amber: #ffd166;
      }
      * { box-sizing: border-box; }
      body {
        margin: 0;
        min-height: 100vh;
        display: grid;
        place-items: center;
        padding: 24px;
        background: var(--bg);
        color: var(--text);
        font-family: "DejaVu Sans", "Liberation Sans", system-ui, -apple-system, sans-serif;
      }
      main {
        width: min(720px, 100%);
        padding: 32px;
        border: 1px solid var(--border);
        border-radius: 16px;
        background: var(--panel);
      }
      .eyebrow {
        margin: 0 0 10px;
        color: var(--amber);
        font-size: 13px;
        font-weight: 700;
        letter-spacing: 0.08em;
        text-transform: uppercase;
      }
      h1 {
        margin: 0;
        font-size: clamp(36px, 7vw, 64px);
        line-height: 1;
        letter-spacing: -0.03em;
      }
      p {
        margin: 16px 0 0;
        color: var(--muted);
        font-size: 17px;
        line-height: 1.6;
        max-width: 38rem;
      }
      .label {
        margin-top: 28px;
        color: var(--text);
        font-size: 13px;
        font-weight: 700;
      }
      pre {
        margin: 10px 0 0;
        padding: 16px;
        overflow-x: auto;
        border: 1px solid var(--border);
        border-radius: 10px;
        background: #0d0c0a;
        color: #ffe6a6;
        font-size: 14px;
        line-height: 1.5;
      }
      code { font-family: "DejaVu Sans Mono", "Liberation Mono", ui-monospace, monospace; }
      .links {
        display: flex;
        flex-wrap: wrap;
        gap: 14px 20px;
        margin-top: 24px;
      }
      a {
        color: var(--amber);
        text-decoration: none;
        font-weight: 600;
      }
      a:hover { text-decoration: underline; }
      footer {
        margin-top: 28px;
        color: var(--muted);
        font-size: 13px;
      }
    </style>
  </head>
  <body>
    <main>
      <p class="eyebrow">Terminal coding agent</p>
      <h1>Toren AI</h1>
      <p>
        Toren is a terminal coding agent with a full-screen TUI, persistent sessions,
        built-in tools, and a local Puter proxy. Built by the toren AI team.
      </p>
      <div class="label">Install</div>
      <pre><code>${INSTALL_COMMAND}</code></pre>
      <div class="links">
        <a href="https://github.com/wigmastrrrrrrrrjr/toren">GitHub</a>
        <a href="https://github.com/wigmastrrrrrrrrjr/toren/releases/latest">Latest release</a>
      </div>
      <footer>Built by the toren AI team.</footer>
    </main>
  </body>
</html>`;

export default {
  async fetch(request) {
    const url = new URL(request.url);

    if (url.pathname === "/health") {
      return Response.json({ ok: true, name: "toren-ai" });
    }

    if (url.pathname === "/install.sh") {
      return Response.redirect(
        "https://github.com/wigmastrrrrrrrrjr/toren/releases/latest/download/install.sh",
        302,
      );
    }

    if (url.pathname !== "/" && url.pathname !== "/index.html") {
      return new Response("Not found", {
        status: 404,
        headers: { "content-type": "text/plain; charset=utf-8" },
      });
    }

    return new Response(html, {
      headers: {
        "content-type": "text/html; charset=utf-8",
        "cache-control": "public, max-age=300",
      },
    });
  },
};
