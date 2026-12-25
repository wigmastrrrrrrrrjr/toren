const DEFAULT_UPSTREAM = "https://api.tokenrouter.com";
const DEFAULT_DAILY_TOKEN_LIMIT = 1_000_000_000;
const LIMIT_MESSAGE = "you hit your free toren limit. Wait untill tomorrow to continue";
const TOS_NOTICE = "by using this API you accept the toren tos: https://toren-ai.csomeone301.workers.dev/tos";
const FREE_MODEL_FALLBACK = [
  "deepseek/deepseek-v4.1-flash-1214-free",
  "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
];
const FREE_MODELS_TTL_MS = 5 * 60 * 1000;
const FREE_MODELS_RETRY_MS = 60 * 1000;
let freeModelsCache = { expires: 0, upstream: "", ids: null };

const TOS_HTML = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Toren AI Terms of Service</title>
    <style>
      :root { color-scheme: dark; --bg:#0b0a08; --panel:#141210; --border:rgba(255,209,102,.2); --text:#f2ece1; --muted:#a39c90; --amber:#ffd166; }
      *{box-sizing:border-box}
      body{margin:0;min-height:100vh;padding:32px 20px;background:var(--bg);color:var(--text);font-family:"DejaVu Sans","Liberation Sans",system-ui,sans-serif;line-height:1.65}
      main{max-width:860px;margin:0 auto;padding:32px;border:1px solid var(--border);border-radius:16px;background:var(--panel)}
      h1{margin:0 0 8px;font-size:40px;line-height:1.1}
      h2{margin:28px 0 8px;font-size:20px;color:#fff5df}
      p,li{color:var(--muted);font-size:15px}
      .notice{padding:14px 16px;border:1px solid var(--border);border-radius:10px;background:#0f0e0b;color:#ffe6a6;margin:18px 0}
      a{color:var(--amber)}
      code{color:#ffe6a6}
    </style>
  </head>
  <body>
    <main>
      <p style="color:var(--amber);font-weight:700;letter-spacing:.08em;text-transform:uppercase;font-size:13px;margin:0 0 10px">Toren AI</p>
      <h1>Terms of Service</h1>
      <p class="notice">By using this API, you accept the Toren Terms of Service.</p>
      <p>These terms apply to the Toren AI worker and API provided by the toren AI team. If you do not agree, do not use the API.</p>

      <h2>Age requirement</h2>
      <p>If you are under 13, you may not use the service unless a parent or other adult accepts these Terms of Service for you and takes responsibility for your use.</p>

      <h2>Acceptable use</h2>
      <p>You may use the API for lawful purposes. You are responsible for how you use the API and for any content you submit.</p>

      <h2>No jailbreaking</h2>
      <p>You may not use the API to bypass, disable, or circumvent safety controls, model restrictions, system prompts, access controls, or rate limits. You may not attempt to extract hidden prompts, secrets, keys, or internal system behavior through prompt injection, jailbreaking, or similar techniques.</p>

      <h2>No abuse</h2>
      <p>You may not abuse the service. Abuse includes automated or excessive traffic intended to disrupt service, denial-of-service behavior, scraping or probing beyond normal use, fraud, malware, harassment, illegal activity, or using the API in a way that harms others or the service.</p>

      <h2>Data and privacy</h2>
      <p>By using the API, you consent to collection of your IP address and a device fingerprint derived from request metadata for security, abuse prevention, rate limiting, and service operation. We will never sell your data.</p>
      <p>Usage data is stored encrypted. If you do not use Toren for 30 days, this data is deleted. After you use Toren for 30 days, your data is locked in.</p>

      <h2>Service limits</h2>
      <p>The free service is subject to limits, including a per-IP daily token limit. Limits may change to protect the service.</p>

      <h2>Availability</h2>
      <p>The API is provided as-is and may change, be limited, or be unavailable at any time.</p>

      <h2>Contact</h2>
      <p>Project: <a href="https://github.com/wigmastrrrrrrrrjr/toren">github.com/wigmastrrrrrrrrjr/toren</a></p>
    </main>
  </body>
</html>`;

const LANDING_HTML = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Toren AI</title>
    <meta name="description" content="Toren AI free API built by the toren AI team.">
    <style>
      :root { color-scheme: dark; --bg:#0b0a08; --panel:#141210; --border:rgba(255,209,102,.2); --text:#f2ece1; --muted:#a39c90; --amber:#ffd166; }
      * { box-sizing: border-box; }
      body { margin:0; min-height:100vh; display:grid; place-items:center; padding:24px; background:var(--bg); color:var(--text); font-family:"DejaVu Sans","Liberation Sans",system-ui,-apple-system,sans-serif; }
      main { width:min(760px,100%); padding:32px; border:1px solid var(--border); border-radius:16px; background:var(--panel); }
      .eyebrow { margin:0 0 10px; color:var(--amber); font-size:13px; font-weight:700; letter-spacing:.08em; text-transform:uppercase; }
      h1 { margin:0; font-size:clamp(36px,7vw,64px); line-height:1; letter-spacing:-0.03em; }
      p { margin:16px 0 0; color:var(--muted); font-size:17px; line-height:1.6; max-width:42rem; }
      .label { margin-top:28px; color:var(--text); font-size:13px; font-weight:700; }
      pre { margin:10px 0 0; padding:16px; overflow-x:auto; border:1px solid var(--border); border-radius:10px; background:#0d0c0a; color:#ffe6a6; font-size:14px; line-height:1.5; }
      code { font-family:"DejaVu Sans Mono","Liberation Mono",ui-monospace,monospace; }
      .links { display:flex; flex-wrap:wrap; gap:14px 20px; margin-top:24px; }
      a { color:var(--amber); text-decoration:none; font-weight:600; }
      a:hover { text-decoration:underline; }
      footer { margin-top:28px; color:var(--muted); font-size:13px; }
    </style>
  </head>
  <body>
    <main>
      <p class="eyebrow">OpenAI-compatible free API</p>
      <h1>Toren AI</h1>
      <p>A free, OpenAI-compatible AI proxy built by the toren AI team. Anyone can use it to get started right away.</p>
      <div class="label">Example</div>
      <pre><code>curl https://toren-ai.csomeone301.workers.dev/v1/chat/completions \\
  -H "Content-Type: application/json" \\
  -d '{"model":"deepseek/deepseek-v4.1-flash-1214-free","messages":[{"role":"user","content":"Hello"}]}'</code></pre>
      <div class="links">
        <a href="/tos">Terms of Service</a>
        <a href="https://github.com/wigmastrrrrrrrrjr/toren">GitHub</a>
      </div>
      <footer>By using this API you accept the <a href="/tos">Toren Terms of Service</a>. Built by the toren AI team.</footer>
    </main>
  </body>
</html>`;

function corsHeaders(request, env) {
  const allowed = String(env.ALLOWED_ORIGIN || "*").trim() || "*";
  return {
    "access-control-allow-origin": allowed,
    "access-control-allow-methods": "GET, POST, OPTIONS",
    "access-control-allow-headers": "Authorization, Content-Type, X-Requested-With",
    "access-control-max-age": "86400",
    vary: "Origin",
  };
}

function withCommonHeaders(headers, request, env) {
  const base = request && env ? corsHeaders(request, env) : { "access-control-allow-origin": "*" };
  return { ...base, "x-toren-tos": TOS_NOTICE, ...headers };
}

function json(data, status = 200, extra = {}, request, env) {
  return new Response(JSON.stringify(data), {
    status,
    headers: withCommonHeaders({ "content-type": "application/json; charset=utf-8", ...extra }, request, env),
  });
}

function htmlResponse(body, status = 200, request, env) {
  return new Response(body, {
    status,
    headers: withCommonHeaders({ "content-type": "text/html; charset=utf-8", "cache-control": "public, max-age=300" }, request, env),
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
  for (let i = 0; i < seed.length; i += 1) hash = (hash * 31 + seed.charCodeAt(i)) >>> 0;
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
    { error: { message: LIMIT_MESSAGE, type: "rate_limit_error", code: "daily_token_limit", limit_tokens: limit, used_tokens: used, reset_at: nextUtcMidnight() } },
    429,
    limitHeaders(used, limit),
    request,
    env,
  );
}

function parseModelList(value) {
  return String(value || "")
    .split(/[\n,]+/)
    .map((part) => part.trim())
    .filter(Boolean);
}

function isFreePricing(model) {
  if (!model || typeof model !== "object") return false;
  const ratio = Number(model.model_ratio);
  const price = Number(model.model_price);
  return Number.isFinite(ratio) && Number.isFinite(price) && ratio <= 0 && price <= 0;
}

async function fetchFreeModels(env, upstreamBase) {
  const override = parseModelList(env.FREE_MODELS);
  if (override.length > 0) return override;
  const base = String(upstreamBase || DEFAULT_UPSTREAM).trim().replace(/\/+$/, "");
  const now = Date.now();
  if (freeModelsCache.ids && freeModelsCache.upstream === base && now < freeModelsCache.expires) {
    return freeModelsCache.ids;
  }
  const fallback = FREE_MODEL_FALLBACK.slice();
  try {
    const pricingUrl = new URL("/api/pricing", base + "/").toString();
    const response = await fetch(pricingUrl, {
      headers: { accept: "application/json" },
      redirect: "follow",
    });
    if (response.ok) {
      const data = await response.json();
      const models = Array.isArray(data && data.data) ? data.data : [];
      const ids = [];
      const seen = new Set();
      for (const model of models) {
        if (!isFreePricing(model)) continue;
        const id = String(model.model_name || "").trim();
        if (!id || seen.has(id)) continue;
        seen.add(id);
        ids.push(id);
      }
      if (ids.length > 0) {
        freeModelsCache = { expires: now + FREE_MODELS_TTL_MS, upstream: base, ids };
        return ids;
      }
    }
  } catch (_) {}
  freeModelsCache = { expires: now + FREE_MODELS_RETRY_MS, upstream: base, ids: fallback };
  return fallback;
}

async function filterModelsResponse(response, freeIds) {
  const contentType = (response.headers.get("content-type") || "").toLowerCase();
  if (!contentType.includes("json")) return response;
  try {
    const data = await response.clone().json();
    if (!data || !Array.isArray(data.data)) return response;
    const allowed = new Set(freeIds);
    const models = data.data.filter((model) => model && allowed.has(String(model.id || "").trim()));
    const headers = new Headers(response.headers);
    headers.delete("content-length");
    headers.delete("content-encoding");
    return new Response(JSON.stringify({ ...data, data: models }), {
      status: response.status,
      statusText: response.statusText,
      headers,
    });
  } catch (_) {
    return response;
  }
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
      } catch (_) {
      } finally {
        controller.close();
      }
    },
  });
  return new Response(stream, { status: response.status, statusText: response.statusText, headers: response.headers });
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
    if (["host","content-length","cf-connecting-ip","cf-ipcountry","cf-ray","cf-visitor","x-forwarded-for","x-forwarded-proto","x-real-ip"].includes(lower)) continue;
    out.set(key, value);
  }
  return out;
}

function bytesToBase64(bytes) {
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary);
}

function base64ToBytes(value) {
  const binary = atob(String(value || ""));
  const out = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) out[i] = binary.charCodeAt(i);
  return out;
}

async function sha256Hex(text) {
  const data = new TextEncoder().encode(String(text));
  const hash = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(hash)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function getAesKey(env) {
  const raw = String(env.DATA_KEY || "").trim();
  if (!raw) return null;
  try {
    let bytes;
    try {
      bytes = base64ToBytes(raw.replace(/-/g, "+").replace(/_/g, "/"));
    } catch (_) {
      bytes = new TextEncoder().encode(raw);
    }
    const keyBytes = bytes.length === 32 ? bytes : new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
    return await crypto.subtle.importKey("raw", keyBytes, { name: "AES-GCM" }, false, ["encrypt", "decrypt"]);
  } catch (_) {
    return null;
  }
}

async function encryptJson(env, obj) {
  const key = await getAesKey(env);
  if (!key) return null;
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const plain = new TextEncoder().encode(JSON.stringify(obj));
  const encrypted = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, plain);
  return { v: 1, iv: bytesToBase64(iv), data: bytesToBase64(new Uint8Array(encrypted)) };
}

async function decryptJson(env, payload) {
  const key = await getAesKey(env);
  if (!key || !payload || typeof payload !== "object") return null;
  try {
    const iv = base64ToBytes(payload.iv);
    const data = base64ToBytes(payload.data);
    const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv }, key, data);
    return JSON.parse(new TextDecoder().decode(new Uint8Array(plain)));
  } catch (_) {
    return null;
  }
}

function deviceFingerprint(request) {
  const parts = [
    request.headers.get("user-agent") || "",
    request.headers.get("accept-language") || "",
    request.headers.get("sec-ch-ua") || "",
    request.headers.get("sec-ch-ua-platform") || "",
    request.headers.get("sec-ch-ua-mobile") || "",
  ];
  return parts.join("|").slice(0, 512);
}

async function recordUsage(env, request) {
  if (!env.LIMITS) return;
  const ip = clientIp(request);
  const fp = deviceFingerprint(request);
  const id = await sha256Hex(ip + "::" + fp);
  const key = "consent:" + id;
  const now = Date.now();
  const thirtyDays = 30 * 24 * 60 * 60 * 1000;

  let existing = null;
  const raw = await env.LIMITS.get(key);
  if (raw) {
    try {
      existing = await decryptJson(env, JSON.parse(raw));
    } catch (_) {
      existing = null;
    }
  }

  // If record exists but is not locked and inactive > 30 days, delete it.
  if (existing && !existing.locked_in && existing.last_seen && (now - Number(existing.last_seen)) > thirtyDays) {
    await env.LIMITS.delete(key);
    existing = null;
  }

  const firstSeen = existing && existing.first_seen ? Number(existing.first_seen) : now;
  const lockedIn = Boolean(existing && existing.locked_in) || (now - firstSeen >= thirtyDays);
  const record = {
    ip,
    fingerprint: fp,
    first_seen: firstSeen,
    last_seen: now,
    locked_in: lockedIn,
    tos_accepted: true,
  };

  const encrypted = await encryptJson(env, record);
  if (!encrypted) return;
  // Locked-in records are kept without TTL; inactive unlocked records expire after 30 days.
  const opts = lockedIn ? undefined : { expirationTtl: thirtyDays / 1000 };
  await env.LIMITS.put(key, JSON.stringify(encrypted), opts);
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

    if (url.pathname === "/tos" || url.pathname === "/terms") {
      return htmlResponse(TOS_HTML, 200, request, env);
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
        tos: "https://toren-ai.csomeone301.workers.dev/tos",
        notice: TOS_NOTICE,
      }, 200, limitHeaders(used, limit), request, env);
    }

    if (!url.pathname.startsWith("/v1/")) {
      return json({ error: { message: "Not found", type: "not_found" } }, 404, {}, request, env);
    }

    ctx.waitUntil(recordUsage(env, request).catch(() => {}));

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
      return json({ error: { message: "Server is missing TOKENROUTER_API_KEYS. Set it with `wrangler secret put TOKENROUTER_API_KEYS`.", type: "server_error" } }, 500, limitHeaders(used, limit), request, env);
    }

    const upstreamBase = String(env.UPSTREAM_URL || DEFAULT_UPSTREAM).trim();
    const freeModels = await fetchFreeModels(env, upstreamBase);
    const freeModelSet = new Set(freeModels);
    let upstreamBody;
    if (request.method !== "GET" && request.method !== "HEAD") {
      const contentType = (request.headers.get("content-type") || "").toLowerCase();
      if (!contentType.includes("application/json")) {
        return json({ error: { message: "The Toren free plan only supports JSON API requests.", type: "invalid_request_error" } }, 400, limitHeaders(used, limit), request, env);
      }
      const rawBody = await request.text();
      let payload;
      try {
        payload = JSON.parse(rawBody);
      } catch (_) {
        return json({ error: { message: "Invalid JSON request body.", type: "invalid_request_error" } }, 400, limitHeaders(used, limit), request, env);
      }
      const model = payload && typeof payload === "object" && typeof payload.model === "string" ? payload.model.trim() : "";
      if (!model) {
        return json({ error: { message: "model is required.", type: "invalid_request_error" } }, 400, limitHeaders(used, limit), request, env);
      }
      if (!freeModelSet.has(model)) {
        return json({
          error: {
            message: "The model " + model + " is not included in the Toren free plan. Free models: " + freeModels.join(", "),
            type: "invalid_request_error",
            code: "model_not_free",
          },
        }, 403, limitHeaders(used, limit), request, env);
      }
      upstreamBody = rawBody;
    }
    const target = upstreamUrl(request.url, upstreamBase);
    const headers = filterRequestHeaders(request.headers);
    headers.set("authorization", "Bearer " + pickKey(keys, request.url));
    if (upstreamBody !== undefined) headers.delete("content-length");

    let upstreamResponse;
    try {
      upstreamResponse = await fetch(target, {
        method: request.method,
        headers,
        body: upstreamBody,
        redirect: "follow",
      });
    } catch (error) {
      return json({ error: { message: "Upstream request failed: " + (error && error.message ? error.message : String(error)), type: "upstream_error" } }, 502, limitHeaders(used, limit), request, env);
    }

    const responseHeaders = new Headers(upstreamResponse.headers);
    for (const [key, value] of Object.entries(withCommonHeaders({}, request, env))) responseHeaders.set(key, value);
    for (const [key, value] of Object.entries(limitHeaders(used, limit))) responseHeaders.set(key, value);

    let response = new Response(upstreamResponse.body, { status: upstreamResponse.status, statusText: upstreamResponse.statusText, headers: responseHeaders });
    const modelsPath = url.pathname.replace(/\/+$/, "");
    if (modelsPath === "/v1/models" && (request.method === "GET" || request.method === "HEAD")) {
      response = await filterModelsResponse(response, freeModels);
    }

    const contentType = (response.headers.get("content-type") || "").toLowerCase();
    if (contentType.includes("text/event-stream")) {
      response = trackStreamingTokens(response, async (tokens) => { await addUsedTokens(env, ip, tokens); });
    } else {
      const tokens = await countTokensFromJson(response);
      if (tokens > 0) ctx.waitUntil(addUsedTokens(env, ip, tokens));
    }

    return response;
  },
};
