const DEFAULT_UPSTREAM = "https://api.tokenrouter.com";
const DEFAULT_DAILY_TOKEN_LIMIT = 1_000_000_000;
const LIMIT_MESSAGE = "you hit your free toren limit. Wait untill tomorrow to continue";

const LANDING_HTML = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Toren AI</title>
    <meta name="description" content="Toren AI proxy worker built by the toren AI team.">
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
        width: min(760px, 100%);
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
      h1 { margin: 0; font-size: clamp(36px, 7vw, 64px); line-height: 1; letter-spacing: -0.03em; }
      p { margin: 16px 0 0; color: var(--muted); font-size: 17px; line-height: 1.6; max-width: 42rem; }
      .label { margin-top: 28px; color: var(--text); font-size: 13px; font-weight: 700; }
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
      .links { display: flex; flex-wrap: wrap; gap: 14px 20px; margin-top: 24px; }
      a { color: var(--amber); text-decoration: none; font-weight: 600; }
      a:hover { text-decoration: underline; }
      footer { margin-top: 28px; color: var(--muted); font-size: 13px; }
    </style>
  </head>
  <body>
    <main>
      <p class="eyebrow">OpenAI-compatible proxy</p>
      <h1>Toren AI</h1>
      <p>
        A Cloudflare Worker proxy for AI API requests, built by the toren AI team.
        It forwards <code>/v1/*</code> requests to the configured upstream.
      </p>
      <div class="label">Example</div>
      <pre><code>curl https://&lt;your-worker&gt;/v1/chat/completions \\
  -H "Authorization: Bearer $PROXY_TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '{"model":"deepseek/deepseek-v4.1-flash-1214-free","messages":[{"role":"user","content":"Hello"}]}'</code></pre>
      <div class="links">
        <a href="https://github.com/wigmastrrrrrrrrjr/toren">GitHub</a>
        <a href="https://www.tokenrouter.com/">TokenRouter</a>
      </div>
      <footer>Built by the toren AI team.</footer>
    </main>
  </body>
</html>`;

function corsHeaders(request, env) {
  const origin = new URL(request.url).origin;
  const allowed = String(env.ALLOWED_ORIGIN || origin).trim() || origin;
  return {
    "access-control-allow-origin": allowed,
    "access-control-allow-methods": "GET, POST, OPTIONS",
    "access-control-allow-headers": "Authorization, Content-Type, X-Requested-With",
    "access-control-max-age": "86400",
    vary: "Origin",
  };
}

function json(data, status = 200, extra = {}, request, env) {
  const base = request && env ? corsHeaders(request, env) : { "access-control-allow-origin": "*" };
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      ...base,
      ...extra,
    },
  });
}

function htmlResponse(body, status = 200, request, env) {
  return new Response(body, {
    status,
    headers: {
      "content-type": "text/html; charset=utf-8",
      "cache-control": "public, max-age=300",
      ...corsHeaders(request, env),
    },
  });
}

function parseKeys(value) {
  return String(value || "")
    .split(/[\n,]+/)
    .map((part) => part.trim())
    .filter(Boolean);
}

function pickKey(keys, requestUrl) {
  if (keys.length === 0) return "";
  if (keys.length === 1) return keys[0];
  const seed = requestUrl + ":" + Date.now().toString();
  let hash = 0;
  for (let i = 0; i < seed.length; i += 1) {
    hash = (hash * 31 + seed.charCodeAt(i)) >>> 0;
  }
  return keys[hash % keys.length];
}

function bearerToken(request) {
  const header = request.headers.get("authorization") || "";
  const match = header.match(/^Bearer\s+(.+)$/i);
  return match ? match[1].trim() : "";
}

function unauthorized(message, request, env) {
  return json({ error: { message, type: "authentication_error" } }, 401, {}, request, env);
}

function clientIp(request) {
  return (
    request.headers.get("cf-connecting-ip") ||
    (request.headers.get("x-forwarded-for") || "").split(",")[0].trim() ||
    "unknown"
  );
}

function utcDay() {
  return new Date().toISOString().slice(0, 10);
}

function nextUtcMidnight() {
  const now = new Date();
  const next = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1));
  return next.toISOString();
}

function dailyLimit(env) {
  const raw = Number(String(env.DAILY_TOKEN_LIMIT || DEFAULT_DAILY_TOKEN_LIMIT).trim());
  if (Number.isFinite(raw) && raw > 0) return Math.floor(raw);
  return DEFAULT_DAILY_TOKEN_LIMIT;
}

function limitKey(ip) {
  return "tokens:" + utcDay() + ":" + ip;
}

async function getUsedTokens(env, ip) {
  if (!env.LIMITS) return 0;
  const value = await env.LIMITS.get(limitKey(ip));
  const num = Number(value || "0");
  return Number.isFinite(num) && num > 0 ? num : 0;
}

async function addUsedTokens(env, ip, tokens) {
  if (!env.LIMITS || !Number.isFinite(tokens) || tokens <= 0) return;
  const key = limitKey(ip);
  const current = await getUsedTokens(env, ip);
  const next = Math.max(0, Math.floor(current + tokens));
  // Keep a bit over a day so late updates are safe; daily key naturally resets.
  await env.LIMITS.put(key, String(next), { expirationTtl: 172800 });
}

function limitHeaders(used, limit) {
  const remaining = Math.max(0, limit - used);
  return {
    "x-toren-limit-tokens": String(limit),
    "x-toren-used-tokens": String(used),
    "x-toren-remaining-tokens": String(remaining),
    "x-toren-limit-reset": nextUtcMidnight(),
  };
}

function limitError(request, env, used, limit) {
  return json(
    {
      error: {
        message: LIMIT_MESSAGE,
        type: "rate_limit_error",
        code: "daily_token_limit",
        limit_tokens: limit,
        used_tokens: used,
        reset_at: nextUtcMidnight(),
      },
    },
    429,
    limitHeaders(used, limit),
    request,
    env,
  );
}

function extractTotalTokens(obj) {
  if (!obj || typeof obj !== "object") return 0;
  const usage = obj.usage;
  if (usage && typeof usage === "object") {
    const total = Number(usage.total_tokens);
    if (Number.isFinite(total) && total > 0) return Math.floor(total);
    const input = Number(usage.input_tokens || usage.prompt_tokens || 0);
    const output = Number(usage.output_tokens || usage.completion_tokens || 0);
    const sum = (Number.isFinite(input) ? input : 0) + (Number.isFinite(output) ? output : 0);
    if (sum > 0) return Math.floor(sum);
  }
  return 0;
}

async function countTokensFromJson(response) {
  try {
    const clone = response.clone();
    const data = await clone.json();
    return extractTotalTokens(data);
  } catch (_) {
    return 0;
  }
}

function trackStreamingTokens(response, onTokens) {
  const contentType = (response.headers.get("content-type") || "").toLowerCase();
  if (!contentType.includes("text/event-stream") || !response.body) return response;
  let buffer = "";
  let total = 0;
  const decoder = new TextDecoder();
  const stream = new ReadableStream({
    async start(controller) {
      const reader = response.body.getReader();
      try {
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split(/\r?\n/);
          buffer = lines.pop() || "";
          for (const line of lines) {
            if (!line.startsWith("data:")) continue;
            const data = line.slice(5).trim();
            if (!data || data === "[DONE]") continue;
            try {
              const parsed = JSON.parse(data);
              const found = extractTotalTokens(parsed);
              if (found > total) total = found;
            } catch (_) {}
          }
          controller.enqueue(value);
        }
        if (buffer.startsWith("data:")) {
          const data = buffer.slice(5).trim();
          if (data && data !== "[DONE]") {
            try {
              const parsed = JSON.parse(data);
              const found = extractTotalTokens(parsed);
              if (found > total) total = found;
            } catch (_) {}
          }
        }
        if (total > 0) await onTokens(total);
      } catch (err) {
        // Do not break the client stream on accounting errors.
      } finally {
        controller.close();
      }
    },
  });
  return new Response(stream, {
    status: response.status,
    statusText: response.statusText,
    headers: response.headers,
  });
}

function upstreamUrl(requestUrl, upstreamBase) {
  const incoming = new URL(requestUrl);
  const upstream = new URL(upstreamBase);
  let path = incoming.pathname;
  if (path === "/") path = "/v1/models";
  upstream.pathname = path;
  upstream.search = incoming.search;
  return upstream.toString();
}

function filterRequestHeaders(headers) {
  const out = new Headers();
  for (const [key, value] of headers.entries()) {
    const lower = key.toLowerCase();
    if (
      lower === "host" ||
      lower === "content-length" ||
      lower === "cf-connecting-ip" ||
      lower === "cf-ipcountry" ||
      lower === "cf-ray" ||
      lower === "cf-visitor" ||
      lower === "x-forwarded-for" ||
      lower === "x-forwarded-proto" ||
      lower === "x-real-ip"
    ) {
      continue;
    }
    out.set(key, value);
  }
  return out;
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders(request, env) });
    }

    if (url.pathname === "/" || url.pathname === "/index.html") {
      return htmlResponse(LANDING_HTML, 200, request, env);
    }

    if (url.pathname === "/health") {
      const keys = parseKeys(env.TOKENROUTER_API_KEYS || env.TOKENROUTER_API_KEY);
      const ip = clientIp(request);
      const used = await getUsedTokens(env, ip);
      const limit = dailyLimit(env);
      return json({
        ok: true,
        name: "toren-ai",
        upstream: env.UPSTREAM_URL || DEFAULT_UPSTREAM,
        hasUpstreamKey: keys.length > 0,
        keyCount: keys.length,
        authRequired: Boolean(String(env.PROXY_TOKEN || "").trim()),
        dailyTokenLimit: limit,
        usedTokens: used,
        remainingTokens: Math.max(0, limit - used),
        resetAt: nextUtcMidnight(),
      }, 200, limitHeaders(used, limit), request, env);
    }

    if (!url.pathname.startsWith("/v1/")) {
      return json({ error: { message: "Not found", type: "not_found" } }, 404, {}, request, env);
    }

    const proxyToken = String(env.PROXY_TOKEN || "").trim();
    if (proxyToken) {
      const provided = bearerToken(request);
      if (provided !== proxyToken) {
        return unauthorized("Missing or invalid proxy token.", request, env);
      }
    }

    const ip = clientIp(request);
    const limit = dailyLimit(env);
    const used = await getUsedTokens(env, ip);
    if (used >= limit) {
      return limitError(request, env, used, limit);
    }

    const keys = parseKeys(env.TOKENROUTER_API_KEYS || env.TOKENROUTER_API_KEY);
    if (keys.length === 0) {
      return json(
        {
          error: {
            message:
              "Server is missing TOKENROUTER_API_KEYS. Set it with `wrangler secret put TOKENROUTER_API_KEYS`.",
            type: "server_error",
          },
        },
        500,
        limitHeaders(used, limit),
        request,
        env,
      );
    }

    const upstreamBase = String(env.UPSTREAM_URL || DEFAULT_UPSTREAM).trim();
    const target = upstreamUrl(request.url, upstreamBase);
    const headers = filterRequestHeaders(request.headers);
    headers.set("authorization", "Bearer " + pickKey(keys, request.url));

    let upstreamResponse;
    try {
      upstreamResponse = await fetch(target, {
        method: request.method,
        headers,
        body:
          request.method === "GET" || request.method === "HEAD"
            ? undefined
            : request.body,
        redirect: "follow",
      });
    } catch (error) {
      return json(
        {
          error: {
            message: "Upstream request failed: " + (error && error.message ? error.message : String(error)),
            type: "upstream_error",
          },
        },
        502,
        limitHeaders(used, limit),
        request,
        env,
      );
    }

    const responseHeaders = new Headers(upstreamResponse.headers);
    for (const [key, value] of Object.entries(corsHeaders(request, env))) {
      responseHeaders.set(key, value);
    }
    for (const [key, value] of Object.entries(limitHeaders(used, limit))) {
      responseHeaders.set(key, value);
    }

    let response = new Response(upstreamResponse.body, {
      status: upstreamResponse.status,
      statusText: upstreamResponse.statusText,
      headers: responseHeaders,
    });

    const contentType = (response.headers.get("content-type") || "").toLowerCase();
    if (contentType.includes("text/event-stream")) {
      response = trackStreamingTokens(response, async (tokens) => {
        await addUsedTokens(env, ip, tokens);
      });
    } else {
      const tokens = await countTokensFromJson(response);
      if (tokens > 0) {
        ctx.waitUntil(addUsedTokens(env, ip, tokens));
      }
    }

    return response;
  },
};
