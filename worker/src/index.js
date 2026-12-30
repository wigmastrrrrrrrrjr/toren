const DEFAULT_UPSTREAM = "https://api.tokenrouter.com";
const DEFAULT_HOURLY_TOKEN_LIMIT = 10_000_000;
const DEFAULT_MONTHLY_TOKEN_LIMIT = 100_000_000;
const HOURLY_LIMIT_MESSAGE = "you hit your hourly free toren limit. Wait until the next hour to continue";
const MONTHLY_LIMIT_MESSAGE = "you hit your monthly free toren limit. Wait until next month to continue";
const TOS_NOTICE = "by using this API you accept the toren tos: https://toren-ai.csomeone301.workers.dev/tos";
const SESSION_TTL_SECONDS = 60 * 24 * 60 * 60;
const MAX_AUTH_BYTES = 16 * 1024;
const MIN_PASSWORD_LENGTH = 8;
const MAX_PASSWORD_LENGTH = 256;
const MAX_EMAIL_LENGTH = 254;
const PBKDF2_ITERATIONS = 100000;
const ENCRYPTION_VERSION = 2;
const ENCRYPTION_AAD_PREFIX = "toren-ai:v2:";
const encryptionDerivedCache = new Map();
const textEncoder = new TextEncoder();
const textDecoder = new TextDecoder();
const FREE_MODEL_FALLBACK = [
  "deepseek/deepseek-v4.1-flash-1214-free",
  "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
];
const FREE_MODELS_TTL_MS = 5 * 60 * 1000;
const FREE_MODELS_RETRY_MS = 60 * 1000;
const TELEMETRY_PATH = "/telementry/bughelp";
const TELEMETRY_ALIAS_PATH = "/telemetry/bughelp";
const MAX_TELEMETRY_BYTES = 1024 * 1024;
const MAX_TELEMETRY_BATCH_EVENTS = 200;
const TELEMETRY_TTL_SECONDS = 30 * 24 * 60 * 60;
const MAX_TELEMETRY_DEPTH = 8;
const MAX_TELEMETRY_STRING = 8192;
const MAX_TELEMETRY_KEYS = 64;
const MAX_TELEMETRY_ARRAY = 100;
const DEFAULT_TELEMETRY_RETENTION_DAYS = 30;
const DEFAULT_TELEMETRY_MAX_RECORDS = 2000;
const MAX_API_BYTES = 8 * 1024 * 1024;
const TELEMETRY_CLIENT_KEYS = new Set([
  "client",
  "version",
  "command",
  "argv",
  "platform",
  "system",
  "release",
  "machine",
  "python",
  "pid",
  "cwd",
  "os",
  "model",
  "base",
  "base_host",
  "active_provider",
  "model_count",
  "available_models",
  "api_key_present",
]);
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

      <h2>Accounts</h2>
      <p>You must create a Toren AI account before using the API. Your usage is tied to your account. Keep your account password and session token private. You are responsible for activity under your account.</p>

      <h2>Data and privacy</h2>
      <p>By using the API, you consent to collection of your account email, hashed password, account usage, IP address, and a device fingerprint derived from request metadata for security, abuse prevention, rate limiting, and service operation. We will never sell your data.</p>
      <p>Signup data is encrypted at rest. Account records, keyed email lookup entries, session records, usage counters, and per-IP security records are stored with AES-GCM encryption using purpose-specific keys derived from a server secret. Passwords are stored only as PBKDF2-SHA256 hashes, and email lookup keys use a keyed HMAC-SHA256 hash. Unlocked per-IP security records are deleted after 30 days of inactivity; after 30 days of use they are locked in. Account records remain stored encrypted while your account exists.</p>
      <p>CLI telemetry is optional and off by default. If you turn it on with <code>toren telemetry on</code>, the CLI sends detailed bug-help events to <code>/telementry/bughelp</code>. Turn it off any time with <code>toren telemetry off</code>. Telemetry records are stored encrypted and expire after 30 days.</p>

      <h2>Service limits</h2>
      <p>The free account plan includes up to 100,000,000 tokens per calendar month and 10,000,000 tokens per UTC hour. Usage is tracked per account. Limits may change to protect the service.</p>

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
      <p>A free, OpenAI-compatible AI proxy built by the toren AI team. Create a free account to use it: 100 million tokens per month and 10 million tokens per hour.</p>
      <div class="label">Get started</div>
      <pre><code>toren signup
toren signin
toren account</code></pre>
      <div class="label">API auth endpoints</div>
      <pre><code>POST /auth/signup {"email":"you@example.com","password":"at-least-8-chars"}
POST /auth/signin {"email":"you@example.com","password":"your-password"}
GET  /auth/me      (Authorization: Bearer &lt;session token&gt;)
POST /auth/logout  (Authorization: Bearer &lt;session token&gt;)</code></pre>
      <div class="label">Example</div>
      <pre><code>curl https://toren-ai.csomeone301.workers.dev/v1/chat/completions \\
  -H "Authorization: Bearer $TOREN_AI_TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '{"model":"deepseek/deepseek-v4.1-flash-1214-free","messages":[{"role":"user","content":"Hello"}]}'</code></pre>
      <div class="links">
        <a href="/tos">Terms of Service</a>
        <a href="https://github.com/wigmastrrrrrrjr/toren">GitHub</a>
      </div>
      <footer>By using this API you accept the <a href="/tos">Toren Terms of Service</a>. Built by the toren AI team.</footer>
    </main>
  </body>
</html>`;

function allowedOrigin(request, env) {
  const configured = String(env.ALLOWED_ORIGIN || "").trim();
  if (!configured) return null;
  const origin = String(request && request.headers ? request.headers.get("origin") || "" : "").trim();
  if (!origin || origin === "null") return null;
  const allowed = configured
    .split(",")
    .map((item) => item.trim())
    .filter((item) => item && item !== "*" && item.toLowerCase() !== "null");
  return allowed.includes(origin) ? origin : null;
}

function corsHeaders(request, env) {
  const origin = allowedOrigin(request, env);
  const headers = {
    "access-control-allow-methods": "GET, POST, DELETE, OPTIONS",
    "access-control-allow-headers": "Authorization, Content-Type, X-Requested-With, X-Telemetry-Key",
    "access-control-expose-headers": "x-toren-tos, x-toren-limit-tokens, x-toren-used-tokens, x-toren-remaining-tokens, x-toren-limit-reset, x-toren-hourly-limit-tokens, x-toren-hourly-used-tokens, x-toren-hourly-remaining-tokens, x-toren-hourly-limit-reset, x-toren-monthly-limit-tokens, x-toren-monthly-used-tokens, x-toren-monthly-remaining-tokens, x-toren-monthly-limit-reset",
    "access-control-max-age": "86400",
    vary: "Origin",
  };
  if (origin) headers["access-control-allow-origin"] = origin;
  return headers;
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
  // On Cloudflare Workers cf-connecting-ip is set by the edge. Never trust
  // client-supplied forwarding headers such as X-Forwarded-For for limits.
  const ip = String(request.headers.get("cf-connecting-ip") || "").trim();
  return ip || "unknown";
}

function utcHour() {
  return new Date().toISOString().slice(0, 13);
}

function nextUtcHour() {
  const now = new Date();
  const next = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), now.getUTCHours() + 1));
  return next.toISOString();
}

function utcMonth() {
  return new Date().toISOString().slice(0, 7);
}

function nextUtcMonth() {
  const now = new Date();
  const next = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 1));
  return next.toISOString();
}

function positiveLimit(value, fallback) {
  const raw = Number(String(value || "").trim());
  if (Number.isFinite(raw) && raw > 0) return Math.floor(raw);
  return fallback;
}

function hourlyLimit(env) {
  return positiveLimit(env.HOURLY_TOKEN_LIMIT, DEFAULT_HOURLY_TOKEN_LIMIT);
}

function monthlyLimit(env) {
  return positiveLimit(env.MONTHLY_TOKEN_LIMIT, DEFAULT_MONTHLY_TOKEN_LIMIT);
}

async function readEncryptedStore(env, store, key, purpose) {
  if (!store) return null;
  const raw = await store.get(key);
  if (!raw) return null;
  try {
    return await decryptJson(env, JSON.parse(raw), purpose);
  } catch (_) {
    return null;
  }
}

async function writeEncryptedStore(env, store, key, value, purpose) {
  const encrypted = await encryptJson(env, value, purpose);
  if (!encrypted) throw new Error("encryption is not configured");
  await store.put(key, JSON.stringify(encrypted));
}

function accountStoreNamespace(env) {
  return env && env.ACCOUNTS && typeof env.ACCOUNTS.idFromName === "function" && typeof env.ACCOUNTS.get === "function"
    ? env.ACCOUNTS
    : null;
}

async function accountStoreCall(env, name, action, payload = {}) {
  const ns = accountStoreNamespace(env);
  if (!ns) throw new Error("ACCOUNTS Durable Object binding is not configured");
  const stub = ns.get(ns.idFromName(name));
  const response = await stub.fetch("https://account-store.internal/" + action, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
  });
  let data = null;
  try {
    data = await response.json();
  } catch (_) {
    data = null;
  }
  if (!response.ok || !data || data.ok !== true) {
    throw new Error((data && data.error) || "account store request failed");
  }
  return data;
}

function plainJsonResponse(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

export class AccountStore {
  constructor(state, env) {
    this.state = state;
    this.env = env || {};
  }

  async fetch(request) {
    try {
      const url = new URL(request.url);
      const action = url.pathname.replace(/^\/+/, "");
      let payload = {};
      try {
        payload = await request.json();
      } catch (_) {
        payload = {};
      }
      const result = await this.handle(action, payload && typeof payload === "object" ? payload : {});
      return plainJsonResponse({ ok: true, ...result });
    } catch (error) {
      return plainJsonResponse(
        { ok: false, error: error instanceof Error ? error.message : String(error) },
        500,
      );
    }
  }

  async handle(action, p) {
    const storage = this.state.storage;
    const env = this.env || {};
    if (action === "usage" || action === "reserve" || action === "settle") {
      return await storage.transaction(async (txn) => {
        let state = (await readEncryptedStore(env, txn, "usage-state", "usage")) || {};
        if (action === "settle") {
          const currentHour = utcHour();
          const currentMonth = utcMonth();
          let hourlyUsed =
            state.hourKey === currentHour ? Math.max(0, Math.floor(Number(state.hourUsed) || 0)) : 0;
          let monthlyUsed =
            state.monthKey === currentMonth ? Math.max(0, Math.floor(Number(state.monthUsed) || 0)) : 0;
          const delta = Math.max(-1e12, Math.min(1e12, Math.floor(Number(p.delta) || 0)));
          if (String(p.hourKey || "") === currentHour) {
            hourlyUsed = Math.max(0, hourlyUsed + delta);
          }
          if (String(p.monthKey || "") === currentMonth) {
            monthlyUsed = Math.max(0, monthlyUsed + delta);
          }
          state.hourKey = currentHour;
          state.monthKey = currentMonth;
          state.hourUsed = hourlyUsed;
          state.monthUsed = monthlyUsed;
          await writeEncryptedStore(env, txn, "usage-state", state, "usage");
          return { hourlyUsed, monthlyUsed };
        }
        const hourKey = String(p.hourKey || utcHour());
        const monthKey = String(p.monthKey || utcMonth());
        if (state.hourKey !== hourKey) state.hourUsed = 0;
        if (state.monthKey !== monthKey) state.monthUsed = 0;
        state.hourKey = hourKey;
        state.monthKey = monthKey;
        let hourlyUsed = Math.max(0, Math.floor(Number(state.hourUsed) || 0));
        let monthlyUsed = Math.max(0, Math.floor(Number(state.monthUsed) || 0));
        if (action === "usage") {
          return { hourlyUsed, monthlyUsed };
        }
        const hLimit = Math.max(1, Math.floor(Number(p.hourlyLimit) || hourlyLimit(env)));
        const mLimit = Math.max(1, Math.floor(Number(p.monthlyLimit) || monthlyLimit(env)));
        if (hourlyUsed >= hLimit) {
          return { allowed: false, limited: "hourly", reserved: 0, hourlyUsed, monthlyUsed, hourlyUsedBefore: hourlyUsed, monthlyUsedBefore: monthlyUsed };
        }
        if (monthlyUsed >= mLimit) {
          return { allowed: false, limited: "monthly", reserved: 0, hourlyUsed, monthlyUsed, hourlyUsedBefore: hourlyUsed, monthlyUsedBefore: monthlyUsed };
        }
        const requested = Math.max(0, Math.floor(Number(p.tokens) || 0));
        const hourlyUsedBefore = hourlyUsed;
        const monthlyUsedBefore = monthlyUsed;
        if (requested > 0) {
          if (hourlyUsed + requested > hLimit) {
            return { allowed: false, limited: "hourly", reserved: 0, hourlyUsed, monthlyUsed, hourlyUsedBefore, monthlyUsedBefore };
          }
          if (monthlyUsed + requested > mLimit) {
            return { allowed: false, limited: "monthly", reserved: 0, hourlyUsed, monthlyUsed, hourlyUsedBefore, monthlyUsedBefore };
          }
        }
        hourlyUsed += requested;
        monthlyUsed += requested;
        state.hourUsed = hourlyUsed;
        state.monthUsed = monthlyUsed;
        await writeEncryptedStore(env, txn, "usage-state", state, "usage");
        return { allowed: true, limited: "", reserved: requested, hourlyUsed, monthlyUsed, hourlyUsedBefore, monthlyUsedBefore };
      });
    }
    if (action === "rateLimit" || action === "rateLimitPeek") {
      return await storage.transaction(async (txn) => {
        const bucket = String(p.bucket || "");
        const limit = Math.max(0, Math.floor(Number(p.limit) || 0));
        const ttlSeconds = Math.max(1, Math.floor(Number(p.ttlSeconds) || 300));
        const stored = (await readEncryptedStore(env, txn, "rate-buckets", "usage")) || {};
        const buckets = stored.buckets && typeof stored.buckets === "object" ? stored.buckets : {};
        const nowSec = Math.floor(Date.now() / 1000);
        const pruned = {};
        for (const [key, entry] of Object.entries(buckets)) {
          if (entry && typeof entry === "object" && Number(entry.expires_at) > nowSec) {
            pruned[key] = entry;
          }
        }
        let current = pruned[bucket] ? Math.max(0, Math.floor(Number(pruned[bucket].count) || 0)) : 0;
        if (current >= limit) return { allowed: false, current };
        if (action === "rateLimitPeek") return { allowed: true, current };
        current += 1;
        pruned[bucket] = { count: current, expires_at: nowSec + ttlSeconds };
        await writeEncryptedStore(env, txn, "rate-buckets", { buckets: pruned }, "usage");
        return { allowed: true, current };
      });
    }
    if (action === "claimEmail") {
      return await storage.transaction(async (txn) => {
        const existing = await readEncryptedStore(env, txn, "email-claim", "email-index");
        const staleMs = 5 * 60 * 1000;
        if (existing && existing.accountId) {
          const age = Date.now() - Number(existing.created_at || 0);
          if (age >= 0 && age < staleMs) {
            return { claimed: false, accountId: String(existing.accountId) };
          }
        }
        await writeEncryptedStore(
          env,
          txn,
          "email-claim",
          { accountId: String(p.accountId || ""), created_at: Date.now() },
          "email-index",
        );
        return { claimed: true };
      });
    }
    if (action === "releaseEmail") {
      return await storage.transaction(async (txn) => {
        const existing = await readEncryptedStore(env, txn, "email-claim", "email-index");
        if (existing && existing.accountId && existing.accountId === String(p.accountId || "")) {
          await txn.delete("email-claim");
        }
        return {};
      });
    }
    throw new Error("unknown account store action");
  }
}

async function getAccountUsage(env, accountId) {
  const result = await accountStoreCall(env, "usage:" + accountId, "usage", {
    hourKey: utcHour(),
    monthKey: utcMonth(),
  });
  const hourlyUsed = Math.max(0, Math.floor(Number(result.hourlyUsed) || 0));
  const monthlyUsed = Math.max(0, Math.floor(Number(result.monthlyUsed) || 0));
  return usageFromCounters(env, hourlyUsed, monthlyUsed);
}

function usageFromCounters(env, hourlyUsed, monthlyUsed) {
  const hLimit = hourlyLimit(env);
  const mLimit = monthlyLimit(env);
  return {
    hourly: {
      limit: hLimit,
      used: Math.max(0, hourlyUsed),
      remaining: Math.max(0, hLimit - hourlyUsed),
      reset: nextUtcHour(),
    },
    monthly: {
      limit: mLimit,
      used: Math.max(0, monthlyUsed),
      remaining: Math.max(0, mLimit - monthlyUsed),
      reset: nextUtcMonth(),
    },
  };
}

async function reserveAccountUsage(env, accountId, tokens) {
  const hourKey = utcHour();
  const monthKey = utcMonth();
  const hLimit = hourlyLimit(env);
  const mLimit = monthlyLimit(env);
  const requested = Math.max(0, Math.floor(Number(tokens) || 0));
  const result = await accountStoreCall(env, "usage:" + accountId, "reserve", {
    hourKey,
    monthKey,
    tokens: requested,
    hourlyLimit: hLimit,
    monthlyLimit: mLimit,
  });
  const hourlyUsed = Math.max(0, Math.floor(Number(result.hourlyUsed) || 0));
  const monthlyUsed = Math.max(0, Math.floor(Number(result.monthlyUsed) || 0));
  const hourlyUsedBefore = Math.max(0, Math.floor(Number(result.hourlyUsedBefore ?? result.hourlyUsed) || 0));
  const monthlyUsedBefore = Math.max(0, Math.floor(Number(result.monthlyUsedBefore ?? result.monthlyUsed) || 0));
  return {
    allowed: Boolean(result.allowed),
    limited: result.limited === "monthly" ? "monthly" : result.limited === "hourly" ? "hourly" : "",
    reserved: Math.max(0, Math.floor(Number(result.reserved) || 0)),
    hourKey,
    monthKey,
    hourlyUsed,
    monthlyUsed,
    usage: usageFromCounters(env, hourlyUsed, monthlyUsed),
    usageBefore: usageFromCounters(env, hourlyUsedBefore, monthlyUsedBefore),
  };
}

async function settleAccountUsage(env, accountId, reservation, actualTokens) {
  if (!reservation) return;
  const actual = Math.max(0, Math.floor(Number(actualTokens) || 0));
  const reserved = Math.max(0, Math.floor(Number(reservation.reserved) || 0));
  if (!actual && !reserved) return;
  await accountStoreCall(env, "usage:" + accountId, "settle", {
    hourKey: reservation.hourKey,
    monthKey: reservation.monthKey,
    delta: actual - reserved,
  });
}

async function rateLimitWithMode(env, scope, subject, limit, windowSeconds, increment = true) {
  if (!Number.isFinite(limit) || limit <= 0) return { allowed: true, current: 0 };
  const clean = String(subject || "unknown").slice(0, 512);
  const digest = await sha256Hex(scope + "::" + clean);
  const bucket = Math.floor(Date.now() / 1000 / Math.max(1, windowSeconds));
  const result = await accountStoreCall(
    env,
    "ratelimit:" + scope + ":" + digest,
    increment ? "rateLimit" : "rateLimitPeek",
    { bucket, limit, ttlSeconds: Math.max(1, windowSeconds) + 5 },
  );
  return {
    allowed: Boolean(result.allowed),
    current: Math.max(0, Math.floor(Number(result.current) || 0)),
  };
}

async function rateLimit(env, scope, subject, limit, windowSeconds) {
  const result = await rateLimitWithMode(env, scope, subject, limit, windowSeconds, true);
  return result.allowed;
}

async function rateLimitPeek(env, scope, subject, limit, windowSeconds) {
  return await rateLimitWithMode(env, scope, subject, limit, windowSeconds, false);
}

function limitHeaders(usage) {
  const hourly = usage.hourly;
  const monthly = usage.monthly;
  return {
    "x-toren-limit-tokens": String(hourly.limit),
    "x-toren-used-tokens": String(hourly.used),
    "x-toren-remaining-tokens": String(hourly.remaining),
    "x-toren-limit-reset": hourly.reset,
    "x-toren-hourly-limit-tokens": String(hourly.limit),
    "x-toren-hourly-used-tokens": String(hourly.used),
    "x-toren-hourly-remaining-tokens": String(hourly.remaining),
    "x-toren-hourly-limit-reset": hourly.reset,
    "x-toren-monthly-limit-tokens": String(monthly.limit),
    "x-toren-monthly-used-tokens": String(monthly.used),
    "x-toren-monthly-remaining-tokens": String(monthly.remaining),
    "x-toren-monthly-limit-reset": monthly.reset,
  };
}

function limitError(request, env, usage, windowName) {
  const which = windowName === "monthly" ? usage.monthly : usage.hourly;
  const code = windowName === "monthly" ? "monthly_token_limit" : "hourly_token_limit";
  const message = windowName === "monthly" ? MONTHLY_LIMIT_MESSAGE : HOURLY_LIMIT_MESSAGE;
  return json(
    {
      error: {
        message,
        type: "rate_limit_error",
        code,
        window: windowName === "monthly" ? "monthly" : "hourly",
        limit_tokens: which.limit,
        used_tokens: which.used,
        reset_at: which.reset,
      },
    },
    429,
    limitHeaders(usage),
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
      redirect: "error",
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

function estimateReservationTokens(payload, rawBody) {
  const prompt = Math.ceil(String(rawBody || "").length / 4);
  let completion = 2048;
  if (payload && typeof payload === "object") {
    for (const key of ["max_tokens", "max_completion_tokens", "max_output_tokens"]) {
      const value = Number(payload[key]);
      if (Number.isFinite(value) && value > 0) {
        completion = Math.min(200000, Math.floor(value));
        break;
      }
    }
  }
  return Math.max(1, prompt + completion);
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
  let reported = false;
  const decoder = new TextDecoder();
  const report = async () => {
    if (reported) return;
    reported = true;
    try {
      await onTokens(total);
    } catch (_) {}
  };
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
      } catch (_) {
      } finally {
        await report();
        try {
          controller.close();
        } catch (_) {}
      }
    },
    async cancel(reason) {
      await report();
      try {
        await response.body.cancel(reason);
      } catch (_) {}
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
    if (["host","content-length","cookie","proxy-authorization","cf-connecting-ip","cf-ipcountry","cf-ray","cf-visitor","x-forwarded-for","x-forwarded-host","x-forwarded-proto","forwarded","x-real-ip"].includes(lower)) continue;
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

async function masterKeyBytes(env) {
  const raw = String(env.DATA_KEY || "").trim();
  if (!raw) return null;
  try {
    let bytes;
    try {
      bytes = base64ToBytes(raw.replace(/-/g, "+").replace(/_/g, "/"));
    } catch (_) {
      bytes = textEncoder.encode(raw);
    }
    if (bytes.length === 32) return bytes;
    return new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  } catch (_) {
    return null;
  }
}

async function legacyAesKey(env) {
  const keyBytes = await masterKeyBytes(env);
  if (!keyBytes) return null;
  try {
    return await crypto.subtle.importKey("raw", keyBytes, { name: "AES-GCM" }, false, ["encrypt", "decrypt"]);
  } catch (_) {
    return null;
  }
}

async function derivedKeyBytes(env, purpose) {
  const raw = String(env.DATA_KEY || "").trim();
  if (!raw) return null;
  const name = String(purpose || "").trim();
  if (!name) return null;
  const cacheKey = raw + "::" + name;
  const cached = encryptionDerivedCache.get(cacheKey);
  if (cached) return cached;
  const master = await masterKeyBytes(env);
  if (!master) return null;
  try {
    const material = await crypto.subtle.importKey("raw", master, "HKDF", false, ["deriveBits"]);
    const bits = await crypto.subtle.deriveBits(
      {
        name: "HKDF",
        hash: "SHA-256",
        salt: textEncoder.encode("toren-ai:v2"),
        info: textEncoder.encode(name),
      },
      material,
      256,
    );
    const bytes = new Uint8Array(bits);
    if (encryptionDerivedCache.size > 64) encryptionDerivedCache.clear();
    encryptionDerivedCache.set(cacheKey, bytes);
    return bytes;
  } catch (_) {
    return null;
  }
}

async function purposeAesKey(env, purpose) {
  const bytes = await derivedKeyBytes(env, purpose);
  if (!bytes) return null;
  try {
    return await crypto.subtle.importKey("raw", bytes, { name: "AES-GCM" }, false, ["encrypt", "decrypt"]);
  } catch (_) {
    return null;
  }
}

async function encryptJson(env, obj, purpose = "data") {
  const name = String(purpose || "data").trim() || "data";
  const key = await purposeAesKey(env, name);
  if (!key) return null;
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const plain = textEncoder.encode(JSON.stringify(obj));
  const additionalData = textEncoder.encode(ENCRYPTION_AAD_PREFIX + name);
  const encrypted = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData }, key, plain);
  return {
    v: ENCRYPTION_VERSION,
    purpose: name,
    iv: bytesToBase64(iv),
    data: bytesToBase64(new Uint8Array(encrypted)),
  };
}

async function decryptJson(env, payload, purpose = null) {
  if (!payload || typeof payload !== "object") return null;
  try {
    const version = Number(payload.v || 1);
    const iv = base64ToBytes(payload.iv);
    const data = base64ToBytes(payload.data);
    let key;
    let additionalData;
    if (version === ENCRYPTION_VERSION) {
      const recordPurpose = String(payload.purpose || "").trim();
      if (!recordPurpose) return null;
      if (purpose && recordPurpose !== purpose) return null;
      key = await purposeAesKey(env, recordPurpose);
      if (!key) return null;
      additionalData = textEncoder.encode(ENCRYPTION_AAD_PREFIX + recordPurpose);
    } else {
      key = await legacyAesKey(env);
      if (!key) return null;
    }
    const params = { name: "AES-GCM", iv };
    if (additionalData) params.additionalData = additionalData;
    const plain = await crypto.subtle.decrypt(params, key, data);
    return JSON.parse(textDecoder.decode(new Uint8Array(plain)));
  } catch (_) {
    return null;
  }
}

async function readRequestBody(request, maxBytes) {
  const declared = Number(request.headers.get("content-length") || "0");
  if (Number.isFinite(declared) && declared > maxBytes) {
    return { tooLarge: true, text: "" };
  }
  if (!request.body) return { tooLarge: false, text: "" };
  const reader = request.body.getReader();
  const chunks = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (!value) continue;
      total += value.byteLength;
      if (total > maxBytes) {
        try {
          await reader.cancel();
        } catch (_) {}
        return { tooLarge: true, text: "" };
      }
      chunks.push(value);
    }
  } finally {
    try {
      reader.releaseLock();
    } catch (_) {}
  }
  const merged = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return { tooLarge: false, text: new TextDecoder().decode(merged) };
}

function bytesToBase64Url(bytes) {
  return bytesToBase64(bytes).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function randomId(bytesLength = 16) {
  const bytes = crypto.getRandomValues(new Uint8Array(bytesLength));
  return Array.from(bytes).map((b) => b.toString(16).padStart(2, "0")).join("");
}

function timingSafeEqualText(a, b) {
  const left = String(a || "");
  const right = String(b || "");
  let diff = left.length ^ right.length;
  const max = Math.max(left.length, right.length);
  for (let i = 0; i < max; i += 1) {
    diff |= (left.charCodeAt(i) || 0) ^ (right.charCodeAt(i) || 0);
  }
  return diff === 0;
}

async function hashPassword(password, saltBytes, iterations = PBKDF2_ITERATIONS) {
  const material = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(password),
    "PBKDF2",
    false,
    ["deriveBits"],
  );
  const bits = await crypto.subtle.deriveBits(
    { name: "PBKDF2", salt: saltBytes, iterations, hash: "SHA-256" },
    material,
    256,
  );
  return bytesToBase64(new Uint8Array(bits));
}

function normalizeEmail(value) {
  return String(value || "").trim().toLowerCase();
}

function validEmail(email) {
  return email.length > 0 && email.length <= MAX_EMAIL_LENGTH && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email);
}

function methodNotAllowed(request, env, allow) {
  return json(
    { error: { message: "Method not allowed", type: "invalid_request_error" } },
    405,
    { allow },
    request,
    env,
  );
}

function authError(status, message, code, request, env) {
  const type = status >= 500
    ? "server_error"
    : status === 401
      ? "authentication_error"
      : "invalid_request_error";
  return json({ error: { message, type, code } }, status, {}, request, env);
}

async function emailIndexKeys(env, email) {
  const normalized = normalizeEmail(email);
  const keyedBytes = await derivedKeyBytes(env, "email-index");
  let keyed = "";
  if (keyedBytes) {
    const hmacKey = await crypto.subtle.importKey(
      "raw",
      keyedBytes,
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["sign"],
    );
    const signature = await crypto.subtle.sign("HMAC", hmacKey, textEncoder.encode(normalized));
    const digest = Array.from(new Uint8Array(signature)).map((b) => b.toString(16).padStart(2, "0")).join("");
    keyed = "account-email-v2:" + digest;
  }
  const legacy = "account-email:" + (await sha256Hex(normalized));
  return { keyed, legacy };
}

async function decodeEmailIndexValue(env, raw) {
  const text = String(raw || "").trim();
  if (!text) return "";
  if (text.startsWith("{")) {
    try {
      const decrypted = await decryptJson(env, JSON.parse(text), "email-index");
      return decrypted && typeof decrypted.account_id === "string" ? decrypted.account_id.trim() : "";
    } catch (_) {
      return "";
    }
  }
  return /^[0-9a-f]{32}$/i.test(text) ? text : "";
}

async function lookupEmailIndex(env, email) {
  const keys = await emailIndexKeys(env, email);
  if (!keys.keyed) return { id: "", keys, legacy: false };
  const current = await env.LIMITS.get(keys.keyed);
  if (current) {
    return { id: await decodeEmailIndexValue(env, current), keys, legacy: false };
  }
  const old = await env.LIMITS.get(keys.legacy);
  if (old) {
    return { id: await decodeEmailIndexValue(env, old), keys, legacy: true };
  }
  return { id: "", keys, legacy: false };
}

async function saveEmailIndex(env, keys, accountId, deleteLegacy = false) {
  if (!keys || !keys.keyed || !accountId) return false;
  const encrypted = await encryptJson(env, { account_id: accountId }, "email-index");
  if (!encrypted) return false;
  await env.LIMITS.put(keys.keyed, JSON.stringify(encrypted));
  if (deleteLegacy && keys.legacy) {
    await env.LIMITS.delete(keys.legacy);
  }
  return true;
}

async function loadAccountById(env, id) {
  if (!env.LIMITS || !id) return null;
  const raw = await env.LIMITS.get("account:" + id);
  if (!raw) return null;
  try {
    return await decryptJson(env, JSON.parse(raw), "account");
  } catch (_) {
    return null;
  }
}

function publicAccount(account) {
  return { id: account.id, email: account.email, created_at: account.created_at };
}

async function createSession(env, accountId) {
  const token = bytesToBase64Url(crypto.getRandomValues(new Uint8Array(32)));
  const now = Date.now();
  const record = {
    account_id: accountId,
    created_at: now,
    expires_at: now + SESSION_TTL_SECONDS * 1000,
  };
  const encrypted = await encryptJson(env, record, "session");
  if (!encrypted) return null;
  await env.LIMITS.put("session:" + (await sha256Hex(token)), JSON.stringify(encrypted), {
    expirationTtl: SESSION_TTL_SECONDS,
  });
  return { token, expiresAt: record.expires_at };
}

async function authenticate(request, env) {
  if (!env.LIMITS) {
    return { ok: false, status: 503, code: "server_error", message: "Account storage is not configured." };
  }
  const token = bearerToken(request);
  if (!token) {
    return {
      ok: false,
      status: 401,
      code: "account_required",
      message:
        "Toren AI requires an account. Create one with `toren signup` (or POST /auth/signup), or sign in with `toren signin` (or POST /auth/signin). Free accounts include 100M tokens/month and 10M tokens/hour.",
    };
  }
  const sessionKey = "session:" + (await sha256Hex(token));
  const raw = await env.LIMITS.get(sessionKey);
  if (!raw) {
    return {
      ok: false,
      status: 401,
      code: "invalid_account_token",
      message: "Your Toren AI session is invalid or expired. Run `toren signin` (or POST /auth/signin) to sign in again.",
    };
  }
  let session = null;
  let stored = null;
  try {
    stored = JSON.parse(raw);
  } catch (_) {
    stored = null;
  }
  if (stored && typeof stored === "object") {
    if (Number(stored.v) === ENCRYPTION_VERSION) {
      session = await decryptJson(env, stored, "session");
    } else if (stored.account_id) {
      session = stored;
      const remaining = stored.expires_at
        ? Math.ceil((Number(stored.expires_at) - Date.now()) / 1000)
        : SESSION_TTL_SECONDS;
      const encrypted = await encryptJson(env, stored, "session");
      if (encrypted && remaining > 0) {
        try {
          await env.LIMITS.put(sessionKey, JSON.stringify(encrypted), {
            expirationTtl: Math.max(60, Math.min(SESSION_TTL_SECONDS, remaining)),
          });
        } catch (_) {}
      }
    }
  }
  if (!session || !session.account_id || (session.expires_at && Number(session.expires_at) <= Date.now())) {
    return {
      ok: false,
      status: 401,
      code: "invalid_account_token",
      message: "Your Toren AI session is invalid or expired. Run `toren signin` (or POST /auth/signin) to sign in again.",
    };
  }
  const account = await loadAccountById(env, session.account_id);
  if (!account) {
    return {
      ok: false,
      status: 401,
      code: "invalid_account_token",
      message: "Your Toren AI account was not found. Run `toren signin` (or POST /auth/signin) to sign in again.",
    };
  }
  return { ok: true, account, token };
}

async function parseAuthBody(request, env) {
  const body = await readRequestBody(request, MAX_AUTH_BYTES);
  if (body.tooLarge) {
    return { error: authError(413, "Account request is too large.", "payload_too_large", request, env) };
  }
  let data;
  try {
    data = body.text ? JSON.parse(body.text) : null;
  } catch (_) {
    return { error: authError(400, "Invalid JSON request body.", "invalid_json", request, env) };
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    return { error: authError(400, "Account request must be a JSON object.", "invalid_json", request, env) };
  }
  return { data };
}

async function verifySignupBot(request, env, data) {
  const secret = String(env.TURNSTILE_SECRET || "").trim();
  if (!secret) return { ok: true };
  const token = String(
    data.turnstile_token ||
      data["cf-turnstile-response"] ||
      request.headers.get("cf-turnstile-response") ||
      "",
  ).trim();
  if (!token) return { ok: false };
  try {
    const form = new URLSearchParams({
      secret,
      response: token,
      remoteip: clientIp(request),
    });
    const response = await fetch("https://challenges.cloudflare.com/turnstile/v0/siteverify", {
      method: "POST",
      headers: { "content-type": "application/x-www-form-urlencoded" },
      body: form.toString(),
    });
    const result = await response.json().catch(() => null);
    return { ok: Boolean(response.ok && result && result.success === true) };
  } catch (_) {
    return { ok: false };
  }
}

async function handleAuth(request, env) {
  const url = new URL(request.url);
  const method = request.method.toUpperCase();
  const path = url.pathname.replace(/\/+$/, "") || "/";
  if (!accountStoreNamespace(env)) {
    return authError(503, "Account storage is not configured.", "server_error", request, env);
  }

  if (path === "/auth/signup") {
    if (method !== "POST") return methodNotAllowed(request, env, "POST");
    if (!String(env.DATA_KEY || "").trim()) {
      return authError(503, "Account encryption is not configured.", "server_error", request, env);
    }
    if (!env.LIMITS) {
      return authError(503, "Account storage is not configured.", "server_error", request, env);
    }
    const parsed = await parseAuthBody(request, env);
    if (parsed.error) return parsed.error;
    const data = parsed.data;
    const ip = clientIp(request);
    if (!(await rateLimit(env, "signup", ip, 10, 600))) {
      return authError(429, "Too many signup attempts. Try again later.", "rate_limited", request, env);
    }
    const email = normalizeEmail(data.email);
    const password = typeof data.password === "string" ? data.password : "";
    if (!validEmail(email)) {
      return authError(400, "Enter a valid email address.", "invalid_email", request, env);
    }
    if (password.length < MIN_PASSWORD_LENGTH) {
      return authError(400, "Password must be at least " + MIN_PASSWORD_LENGTH + " characters.", "weak_password", request, env);
    }
    if (password.length > MAX_PASSWORD_LENGTH) {
      return authError(400, "Password is too long.", "invalid_password", request, env);
    }
    const bot = await verifySignupBot(request, env, data);
    if (!bot.ok) {
      return authError(403, "Signup verification failed. Complete the challenge and try again.", "bot_check_failed", request, env);
    }
    const lookup = await lookupEmailIndex(env, email);
    if (lookup.id) {
      if (lookup.legacy) await saveEmailIndex(env, lookup.keys, lookup.id, true);
      return authError(409, "An account with this email already exists. Sign in with `toren signin` (or POST /auth/signin).", "email_taken", request, env);
    }
    const id = randomId(16);
    const salt = crypto.getRandomValues(new Uint8Array(16));
    const passwordHash = await hashPassword(password, salt);
    const now = Date.now();
    const account = {
      id,
      email,
      password_salt: bytesToBase64(salt),
      password_hash: passwordHash,
      password_iterations: PBKDF2_ITERATIONS,
      created_at: now,
    };
    const encrypted = await encryptJson(env, account, "account");
    if (!encrypted) {
      return authError(503, "Account encryption is not configured.", "server_error", request, env);
    }
    const duplicate = () =>
      authError(409, "An account with this email already exists. Sign in with `toren signin` (or POST /auth/signin).", "email_taken", request, env);
    let storeClaim;
    try {
      storeClaim = await accountStoreCall(env, "email:" + lookup.keys.keyed, "claimEmail", { accountId: id });
    } catch (_) {
      return authError(503, "Could not reserve this email address. Try again.", "server_error", request, env);
    }
    if (!storeClaim.claimed) {
      return duplicate();
    }
    const releaseClaim = async () => {
      try {
        await accountStoreCall(env, "email:" + lookup.keys.keyed, "releaseEmail", { accountId: id });
      } catch (_) {}
    };
    const rollback = async (deleteIndex) => {
      try {
        await env.LIMITS.delete("account:" + id);
      } catch (_) {}
      if (deleteIndex) {
        try {
          await env.LIMITS.delete(lookup.keys.keyed);
        } catch (_) {}
      }
      await releaseClaim();
    };
    const createAccount = async () => {
      await env.LIMITS.put("account:" + id, JSON.stringify(encrypted));
      if (!(await saveEmailIndex(env, lookup.keys, id))) {
        await rollback(false);
        return { error: authError(503, "Account encryption is not configured.", "server_error", request, env) };
      }
      const session = await createSession(env, id);
      if (!session) {
        await rollback(true);
        return { error: authError(503, "Account encryption is not configured.", "server_error", request, env) };
      }
      const usage = await getAccountUsage(env, id);
      return {
        response: json({
          ok: true,
          token: session.token,
          expires_at: session.expiresAt,
          account: publicAccount(account),
          usage,
        }, 201, {}, request, env),
      };
    };
    const secondLookup = await lookupEmailIndex(env, email);
    if (secondLookup.id) {
      await releaseClaim();
      return duplicate();
    }
    let created;
    try {
      created = await createAccount();
    } catch (error) {
      await rollback(true);
      return authError(503, "Could not create the account. Try again.", "server_error", request, env);
    }
    if (created.error) return created.error;
    return created.response;
  }

  if (path === "/auth/signin") {
    if (method !== "POST") return methodNotAllowed(request, env, "POST");
    if (!env.LIMITS) {
      return authError(503, "Account storage is not configured.", "server_error", request, env);
    }
    if (!String(env.DATA_KEY || "").trim()) {
      return authError(503, "Account encryption is not configured.", "server_error", request, env);
    }
    const parsed = await parseAuthBody(request, env);
    if (parsed.error) return parsed.error;
    const data = parsed.data;
    const ip = clientIp(request);
    if (!(await rateLimit(env, "signin", ip, 20, 600))) {
      return authError(429, "Too many signin attempts. Try again later.", "rate_limited", request, env);
    }
    const email = normalizeEmail(data.email);
    const password = typeof data.password === "string" ? data.password : "";
    if (!email || !password) {
      return authError(400, "Email and password are required.", "invalid_request", request, env);
    }
    const accountGate = await rateLimitPeek(env, "signin-account", email, 10, 900);
    if (!accountGate.allowed) {
      return authError(429, "Too many sign-in attempts for this account. Try again later.", "rate_limited", request, env);
    }
    const lookup = await lookupEmailIndex(env, email);
    const account = lookup.id ? await loadAccountById(env, lookup.id) : null;
    if (!account) {
      await rateLimit(env, "signin-account", email, 10, 900);
      return authError(401, "Invalid email or password.", "invalid_credentials", request, env);
    }
    const salt = base64ToBytes(account.password_salt);
    const iterations = Number(account.password_iterations) || PBKDF2_ITERATIONS;
    const passwordHash = await hashPassword(password, salt, iterations);
    if (!timingSafeEqualText(passwordHash, account.password_hash)) {
      await rateLimit(env, "signin-account", email, 10, 900);
      return authError(401, "Invalid email or password.", "invalid_credentials", request, env);
    }
    if (lookup.legacy) {
      await saveEmailIndex(env, lookup.keys, account.id, true);
    }
    const session = await createSession(env, account.id);
    if (!session) {
      return authError(503, "Account encryption is not configured.", "server_error", request, env);
    }
    const usage = await getAccountUsage(env, account.id);
    return json({
      ok: true,
      token: session.token,
      expires_at: session.expiresAt,
      account: publicAccount(account),
      usage,
    }, 200, {}, request, env);
  }

  if (path === "/auth/me") {
    if (method !== "GET") return methodNotAllowed(request, env, "GET");
    const auth = await authenticate(request, env);
    if (!auth.ok) {
      return json(
        {
          error: {
            message: auth.message,
            type: auth.status === 401 ? "authentication_error" : "server_error",
            code: auth.code,
          },
        },
        auth.status,
        {},
        request,
        env,
      );
    }
    const usage = await getAccountUsage(env, auth.account.id);
    return json({ ok: true, account: publicAccount(auth.account), usage }, 200, {}, request, env);
  }

  if (path === "/auth/logout") {
    if (method !== "POST") return methodNotAllowed(request, env, "POST");
    const token = bearerToken(request);
    if (!token) {
      return authError(401, "Missing account token.", "account_required", request, env);
    }
    if (env.LIMITS) {
      await env.LIMITS.delete("session:" + (await sha256Hex(token)));
    }
    return json({ ok: true }, 200, {}, request, env);
  }

  return json({ error: { message: "Not found", type: "not_found" } }, 404, {}, request, env);
}

function telemetryReadKey(env) {
  return String(env.TELEMETRY_KEY || env.DATA_KEY || "").trim();
}

function telemetryAuthorized(request, env) {
  const expected = telemetryReadKey(env);
  if (!expected) return { ok: false, status: 503, message: "Telemetry read key is not configured." };
  const provided = (
    request.headers.get("x-telemetry-key") ||
    bearerToken(request) ||
    ""
  ).trim();
  if (!provided || !timingSafeEqualText(provided, expected)) {
    return { ok: false, status: 401, message: "Invalid telemetry key." };
  }
  return { ok: true };
}

function telemetryId() {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(12));
  return Array.from(bytes).map((b) => b.toString(16).padStart(2, "0")).join("");
}

class TelemetryValidationError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function sanitizeTelemetryValue(value, depth = 0) {
  if (depth > MAX_TELEMETRY_DEPTH) {
    throw new TelemetryValidationError(400, "Telemetry payload is nested too deeply.");
  }
  if (value === null || typeof value === "boolean") return value;
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string") {
    return value.length > MAX_TELEMETRY_STRING ? value.slice(0, MAX_TELEMETRY_STRING) : value;
  }
  if (Array.isArray(value)) {
    if (value.length > MAX_TELEMETRY_ARRAY) {
      throw new TelemetryValidationError(413, "Telemetry array is too large.");
    }
    return value.map((item) => sanitizeTelemetryValue(item, depth + 1));
  }
  if (typeof value === "object") {
    const keys = Object.keys(value);
    if (keys.length > MAX_TELEMETRY_KEYS) {
      throw new TelemetryValidationError(413, "Telemetry object has too many fields.");
    }
    const out = {};
    for (const key of keys) {
      if (!key || key.length > 128) continue;
      if (key === "__proto__" || key === "constructor" || key === "prototype") continue;
      out[key] = sanitizeTelemetryValue(value[key], depth + 1);
    }
    return out;
  }
  return null;
}

function sanitizeTelemetryPayload(payload) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new TelemetryValidationError(400, "Telemetry payload must be a JSON object.");
  }
  if (payload.events !== undefined && !Array.isArray(payload.events)) {
    throw new TelemetryValidationError(400, "Telemetry events must be an array.");
  }
  const rawEvents = Array.isArray(payload.events) ? payload.events : [];
  if (rawEvents.length > MAX_TELEMETRY_BATCH_EVENTS) {
    throw new TelemetryValidationError(413, "Too many telemetry events in one batch.");
  }
  const sanitized = {};
  if (Number.isFinite(Number(payload.schema))) sanitized.schema = Math.floor(Number(payload.schema));
  if (Number.isFinite(Number(payload.sent_at))) sanitized.sent_at = Number(payload.sent_at);
  let installId = "";
  if (typeof payload.install_id === "string") {
    const clean = payload.install_id.trim();
    if (/^[A-Za-z0-9._:-]{1,128}$/.test(clean)) {
      installId = clean;
      sanitized.install_id = clean;
    }
  }
  if (payload.client && typeof payload.client === "object" && !Array.isArray(payload.client)) {
    const client = {};
    for (const key of Object.keys(payload.client)) {
      if (!TELEMETRY_CLIENT_KEYS.has(key)) continue;
      client[key] = sanitizeTelemetryValue(payload.client[key], 1);
    }
    sanitized.client = client;
  }
  const events = [];
  for (const rawEvent of rawEvents) {
    if (!rawEvent || typeof rawEvent !== "object" || Array.isArray(rawEvent)) {
      throw new TelemetryValidationError(400, "Each telemetry event must be an object.");
    }
    const eventName = typeof rawEvent.event === "string" ? rawEvent.event.slice(0, 128) : "";
    if (!eventName) {
      throw new TelemetryValidationError(400, "Each telemetry event needs a name.");
    }
    const event = { event: eventName };
    if (Number.isFinite(Number(rawEvent.ts))) event.ts = Number(rawEvent.ts);
    if (Number.isFinite(Number(rawEvent.seq))) event.seq = Math.floor(Number(rawEvent.seq));
    if (rawEvent.data !== undefined) event.data = sanitizeTelemetryValue(rawEvent.data, 1);
    events.push(event);
  }
  sanitized.events = events;
  return { payload: sanitized, installId };
}

function telemetryTtlSeconds(env) {
  const days = positiveLimit(env.TELEMETRY_RETENTION_DAYS, DEFAULT_TELEMETRY_RETENTION_DAYS);
  return Math.max(1, Math.min(90, days)) * 24 * 60 * 60;
}

function telemetryMaxRecords(env) {
  return positiveLimit(env.TELEMETRY_MAX_RECORDS, DEFAULT_TELEMETRY_MAX_RECORDS);
}

async function trimTelemetryRecords(env, maxRecords) {
  let keys = [];
  let cursor;
  do {
    const listed = await env.LIMITS.list({ prefix: "telemetry:", cursor, limit: 1000 });
    for (const entry of listed.keys || []) keys.push(entry.name);
    cursor = listed.list_complete ? undefined : listed.cursor;
  } while (cursor);
  if (keys.length <= maxRecords) return;
  keys.sort();
  const remove = keys.slice(0, keys.length - maxRecords);
  for (const key of remove) await env.LIMITS.delete(key);
}

async function handleTelemetry(request, env, ctx, url) {
  const method = request.method.toUpperCase();
  if (method === "POST") {
    if (!env.LIMITS) {
      return json({ error: { message: "Telemetry storage is not configured.", type: "server_error" } }, 503, {}, request, env);
    }
    if (!accountStoreNamespace(env)) {
      return json({ error: { message: "Telemetry rate limiting is not configured.", type: "server_error" } }, 503, {}, request, env);
    }
    const ip = clientIp(request);
    if (!(await rateLimit(env, "telemetry", ip, 120, 3600))) {
      return json({ error: { message: "Too many telemetry requests. Try again later.", type: "rate_limited" } }, 429, {}, request, env);
    }
    const body = await readRequestBody(request, MAX_TELEMETRY_BYTES);
    if (body.tooLarge) {
      return json({ error: { message: "Telemetry payload is too large.", type: "invalid_request_error" } }, 413, {}, request, env);
    }
    let rawPayload;
    try {
      rawPayload = body.text ? JSON.parse(body.text) : null;
    } catch (_) {
      return json({ error: { message: "Invalid JSON telemetry payload.", type: "invalid_request_error" } }, 400, {}, request, env);
    }
    let sanitized;
    try {
      sanitized = sanitizeTelemetryPayload(rawPayload);
    } catch (error) {
      if (error instanceof TelemetryValidationError) {
        return json({ error: { message: error.message, type: "invalid_request_error" } }, error.status, {}, request, env);
      }
      throw error;
    }
    const headerInstallId = String(request.headers.get("x-toren-install-id") || "").trim();
    let installId = sanitized.installId;
    if (!installId && /^[A-Za-z0-9._:-]{1,128}$/.test(headerInstallId)) {
      installId = headerInstallId;
      sanitized.payload.install_id = installId;
    }
    if (installId && !(await rateLimit(env, "telemetry-install", installId, 60, 3600))) {
      return json({ error: { message: "Too many telemetry requests from this installation. Try again later.", type: "rate_limited" } }, 429, {}, request, env);
    }
    const record = {
      received_at: Date.now(),
      ip,
      fingerprint: deviceFingerprint(request),
      user_agent: String(request.headers.get("user-agent") || "").slice(0, 256),
      payload: sanitized.payload,
    };
    const encrypted = await encryptJson(env, record, "telemetry");
    if (!encrypted) {
      return json({ error: { message: "Telemetry encryption is not configured.", type: "server_error" } }, 503, {}, request, env);
    }
    const id = telemetryId();
    const key = "telemetry:" + String(Date.now()).padStart(13, "0") + ":" + id;
    await env.LIMITS.put(key, JSON.stringify(encrypted), { expirationTtl: telemetryTtlSeconds(env) });
    await trimTelemetryRecords(env, telemetryMaxRecords(env));
    if (ctx && typeof ctx.waitUntil === "function") {
      ctx.waitUntil(recordUsage(env, request).catch(() => {}));
    }
    return json({ ok: true, id, events: sanitized.payload.events.length }, 200, {}, request, env);
  }

  if (method === "GET") {
    const auth = telemetryAuthorized(request, env);
    if (!auth.ok) {
      return json({ error: { message: auth.message, type: auth.status === 401 ? "authentication_error" : "server_error" } }, auth.status, {}, request, env);
    }
    if (!env.LIMITS) {
      return json({ error: { message: "Telemetry storage is not configured.", type: "server_error" } }, 503, {}, request, env);
    }
    const rawLimit = Number(url.searchParams.get("limit") || "50");
    const limit = Number.isFinite(rawLimit) ? Math.max(1, Math.min(200, Math.floor(rawLimit))) : 50;
    const listed = await env.LIMITS.list({ prefix: "telemetry:", limit: 1000 });
    const allKeys = (listed.keys || []).map((entry) => entry.name).sort();
    const keys = allKeys.slice(-limit).reverse();
    const records = [];
    for (const key of keys) {
      const raw = await env.LIMITS.get(key);
      if (!raw) continue;
      try {
        const decrypted = await decryptJson(env, JSON.parse(raw), "telemetry");
        if (decrypted) records.push({ key, ...decrypted });
      } catch (_) {}
    }
    return json({ ok: true, count: records.length, totalKeys: allKeys.length, records }, 200, {}, request, env);
  }

  if (method === "DELETE") {
    const auth = telemetryAuthorized(request, env);
    if (!auth.ok) {
      return json({ error: { message: auth.message, type: auth.status === 401 ? "authentication_error" : "server_error" } }, auth.status, {}, request, env);
    }
    if (!env.LIMITS) {
      return json({ error: { message: "Telemetry storage is not configured.", type: "server_error" } }, 503, {}, request, env);
    }
    let deleted = 0;
    let cursor;
    do {
      const listed = await env.LIMITS.list({ prefix: "telemetry:", cursor });
      for (const entry of listed.keys || []) {
        await env.LIMITS.delete(entry.name);
        deleted += 1;
      }
      cursor = listed.list_complete ? undefined : listed.cursor;
    } while (cursor);
    return json({ ok: true, deleted }, 200, {}, request, env);
  }

  return json({ error: { message: "Method not allowed", type: "invalid_request_error" } }, 405, { allow: "GET, POST, DELETE, OPTIONS" }, request, env);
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
      existing = await decryptJson(env, JSON.parse(raw), "security");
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

  const encrypted = await encryptJson(env, record, "security");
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
      return json({
        ok: true,
        name: "toren-ai",
        upstream: env.UPSTREAM_URL || DEFAULT_UPSTREAM,
        hasUpstreamKey: keys.length > 0,
        keyCount: keys.length,
        accountRequired: true,
        authRequired: true,
        hourlyTokenLimit: hourlyLimit(env),
        monthlyTokenLimit: monthlyLimit(env),
        signup: "/auth/signup",
        signin: "/auth/signin",
        me: "/auth/me",
        tos: "https://toren-ai.csomeone301.workers.dev/tos",
        notice: TOS_NOTICE,
        telemetry: TELEMETRY_PATH,
      }, 200, {}, request, env);
    }

    if (url.pathname === "/auth" || url.pathname.startsWith("/auth/")) {
      return handleAuth(request, env);
    }

    if (url.pathname === TELEMETRY_PATH || url.pathname === TELEMETRY_ALIAS_PATH) {
      return handleTelemetry(request, env, ctx, url);
    }

    if (!url.pathname.startsWith("/v1/")) {
      return json({ error: { message: "Not found", type: "not_found" } }, 404, {}, request, env);
    }
    if (!accountStoreNamespace(env)) {
      return json({ error: { message: "Account storage is not configured.", type: "server_error" } }, 503, {}, request, env);
    }

    ctx.waitUntil(recordUsage(env, request).catch(() => {}));

    const auth = await authenticate(request, env);
    if (!auth.ok) {
      return json(
        {
          error: {
            message: auth.message,
            type: auth.status === 401 ? "authentication_error" : "server_error",
            code: auth.code,
          },
        },
        auth.status,
        {},
        request,
        env,
      );
    }

    const currentUsage = await getAccountUsage(env, auth.account.id);
    if (currentUsage.hourly.used >= currentUsage.hourly.limit) {
      return limitError(request, env, currentUsage, "hourly");
    }
    if (currentUsage.monthly.used >= currentUsage.monthly.limit) {
      return limitError(request, env, currentUsage, "monthly");
    }

    const keys = parseKeys(env.TOKENROUTER_API_KEYS || env.TOKENROUTER_API_KEY);
    if (keys.length === 0) {
      return json({ error: { message: "Server is missing TOKENROUTER_API_KEYS. Set it with `wrangler secret put TOKENROUTER_API_KEYS`.", type: "server_error" } }, 500, limitHeaders(currentUsage), request, env);
    }

    const upstreamBase = String(env.UPSTREAM_URL || DEFAULT_UPSTREAM).trim();
    const freeModels = await fetchFreeModels(env, upstreamBase);
    const freeModelSet = new Set(freeModels);
    let upstreamBody;
    let payload = null;
    if (request.method !== "GET" && request.method !== "HEAD") {
      const contentType = (request.headers.get("content-type") || "").toLowerCase();
      if (!contentType.includes("application/json")) {
        return json({ error: { message: "The Toren free plan only supports JSON API requests.", type: "invalid_request_error" } }, 400, limitHeaders(currentUsage), request, env);
      }
      const body = await readRequestBody(request, MAX_API_BYTES);
      if (body.tooLarge) {
        return json({ error: { message: "API request body is too large.", type: "invalid_request_error" } }, 413, limitHeaders(currentUsage), request, env);
      }
      const rawBody = body.text;
      try {
        payload = JSON.parse(rawBody);
      } catch (_) {
        return json({ error: { message: "Invalid JSON request body.", type: "invalid_request_error" } }, 400, limitHeaders(currentUsage), request, env);
      }
      const model = payload && typeof payload === "object" && typeof payload.model === "string" ? payload.model.trim() : "";
      if (!model) {
        return json({ error: { message: "model is required.", type: "invalid_request_error" } }, 400, limitHeaders(currentUsage), request, env);
      }
      if (!freeModelSet.has(model)) {
        return json({
          error: {
            message: "The model " + model + " is not included in the Toren free plan. Free models: " + freeModels.join(", "),
            type: "invalid_request_error",
            code: "model_not_free",
          },
        }, 403, limitHeaders(currentUsage), request, env);
      }
      upstreamBody = rawBody;
    }

    const reserveTokens = upstreamBody !== undefined ? estimateReservationTokens(payload, upstreamBody) : 0;
    const reservation = await reserveAccountUsage(env, auth.account.id, reserveTokens);
    if (!reservation.allowed) {
      const reason =
        reservation.limited ||
        (reservation.usage.hourly.used >= reservation.usage.hourly.limit ? "hourly" : "monthly");
      return limitError(request, env, reservation.usage, reason);
    }
    const usage = reservation.usageBefore;
    const settle = (tokens) => settleAccountUsage(env, auth.account.id, reservation, tokens).catch(() => {});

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
        redirect: "manual",
      });
    } catch (error) {
      await settle(0);
      return json({ error: { message: "Upstream request failed: " + (error && error.message ? error.message : String(error)), type: "upstream_error" } }, 502, limitHeaders(usage), request, env);
    }
    if (upstreamResponse.status >= 300 && upstreamResponse.status < 400) {
      try {
        if (upstreamResponse.body) await upstreamResponse.body.cancel();
      } catch (_) {}
      await settle(0);
      return json({ error: { message: "Upstream redirects are not allowed.", type: "upstream_error" } }, 502, limitHeaders(usage), request, env);
    }

    const responseHeaders = new Headers(upstreamResponse.headers);
    for (const [key, value] of Object.entries(withCommonHeaders({}, request, env))) responseHeaders.set(key, value);
    for (const [key, value] of Object.entries(limitHeaders(usage))) responseHeaders.set(key, value);

    let response = new Response(upstreamResponse.body, { status: upstreamResponse.status, statusText: upstreamResponse.statusText, headers: responseHeaders });
    const modelsPath = url.pathname.replace(/\/+$/, "");
    if (modelsPath === "/v1/models" && (request.method === "GET" || request.method === "HEAD")) {
      response = await filterModelsResponse(response, freeModels);
    }

    const contentType = (response.headers.get("content-type") || "").toLowerCase();
    if (contentType.includes("text/event-stream")) {
      let settled = false;
      response = trackStreamingTokens(response, async (tokens) => {
        if (settled) return;
        settled = true;
        const settledTokens =
          tokens === 0 && response.ok && reservation.reserved > 0
            ? reservation.reserved
            : tokens;
        ctx.waitUntil(settle(settledTokens));
      });
    } else {
      const tokens = await countTokensFromJson(response);
      const settledTokens =
        tokens === 0 && response.ok && reservation.reserved > 0
          ? reservation.reserved
          : tokens;
      await settle(settledTokens);
    }

    return response;
  },
};
