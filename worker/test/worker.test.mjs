import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test, { afterEach, beforeEach } from "node:test";

import worker, { AccountStore } from "../src/index.js";

const FREE_MODEL = "deepseek/deepseek-v4.1-flash-1214-free";
const PAID_MODEL = "paid/model";
const BASE_URL = "https://toren-ai.test";

class FakeKV {
  constructor() {
    this.store = new Map();
  }

  async get(key) {
    const entry = this.store.get(key);
    if (!entry) return null;
    if (entry.expiresAt && entry.expiresAt <= Date.now()) {
      this.store.delete(key);
      return null;
    }
    return entry.value;
  }

  async put(key, value, options = {}) {
    const entry = { value: String(value) };
    if (options.expirationTtl) {
      entry.expiresAt = Date.now() + options.expirationTtl * 1000;
    }
    this.store.set(key, entry);
  }

  async delete(key) {
    this.store.delete(key);
  }

  async list({ prefix = "" } = {}) {
    const keys = [...this.store.keys()]
      .filter((name) => name.startsWith(prefix))
      .sort()
      .map((name) => ({ name }));
    return { keys, list_complete: true };
  }
}

class FakeDOStorage {
  constructor() {
    this.store = new Map();
    this.lock = Promise.resolve();
  }

  async get(key) {
    return this.store.has(key) ? this.store.get(key) : null;
  }

  async put(key, value) {
    this.store.set(key, String(value));
  }

  async delete(key) {
    this.store.delete(key);
  }

  async transaction(fn) {
    const run = this.lock.then(() => fn(this));
    this.lock = run.then(() => undefined, () => undefined);
    return await run;
  }
}

class FakeDurableObject {
  constructor(env) {
    this.env = env;
    this.state = { storage: new FakeDOStorage() };
  }

  async fetch(request, init = {}) {
    const req = request instanceof Request ? request : new Request(request, init);
    const instance = new AccountStore(this.state, this.env);
    return await instance.fetch(req);
  }
}

class FakeDONamespace {
  constructor(env) {
    this.env = env;
    this.objects = new Map();
  }

  idFromName(name) {
    return String(name);
  }

  get(name) {
    const key = String(name);
    if (!this.objects.has(key)) {
      this.objects.set(key, new FakeDurableObject(this.env));
    }
    return this.objects.get(key);
  }
}

function makeCtx() {
  const pending = [];
  return {
    pending,
    waitUntil(promise) {
      pending.push(Promise.resolve(promise));
    },
    async flush() {
      while (pending.length > 0) {
        const batch = pending.splice(0);
        await Promise.allSettled(batch);
      }
    },
  };
}

function makeEnv(overrides = {}) {
  const env = {
    LIMITS: new FakeKV(),
    DATA_KEY: "test-data-key-not-a-real-secret",
    TOKENROUTER_API_KEYS: "upstream-test-key",
    FREE_MODELS: [FREE_MODEL, "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"].join(","),
    UPSTREAM_URL: "https://upstream.test",
    ...overrides,
  };
  if (overrides.ACCOUNTS === false) {
    delete env.ACCOUNTS;
  } else if (!overrides.ACCOUNTS || overrides.ACCOUNTS === true) {
    env.ACCOUNTS = new FakeDONamespace(env);
  }
  return env;
}

async function call(env, method, path, { body, token, headers = {} } = {}) {
  const merged = { ...headers };
  if (body !== undefined) merged["content-type"] = "application/json";
  if (token) merged.authorization = "Bearer " + token;
  const request = new Request(BASE_URL + path, {
    method,
    headers: merged,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const ctx = makeCtx();
  const response = await worker.fetch(request, env, ctx);
  await ctx.flush();
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch (_) {
    data = text;
  }
  return { response, data, ctx };
}

let originalFetch;
let upstreamRequests = [];

beforeEach(() => {
  upstreamRequests = [];
  originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, init = {}) => {
    const target = String(url);
    upstreamRequests.push({
      url: target,
      method: init.method || "GET",
      headers: new Headers(init.headers || {}),
      body: init.body,
    });
    if (target.startsWith("https://upstream.test/v1/models")) {
      return new Response(
        JSON.stringify({ data: [{ id: FREE_MODEL }, { id: PAID_MODEL }] }),
        { status: 200, headers: { "content-type": "application/json" } },
      );
    }
    if (target.startsWith("https://upstream.test/v1/chat/completions")) {
      return new Response(
        JSON.stringify({
          id: "chatcmpl-test",
          choices: [{ message: { role: "assistant", content: "hi" } }],
          usage: { total_tokens: 7 },
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      );
    }
    return new Response(JSON.stringify({ error: { message: "not found" } }), {
      status: 404,
      headers: { "content-type": "application/json" },
    });
  };
});

afterEach(() => {
  globalThis.fetch = originalFetch;
});

async function signup(env, email = "alice@example.test", password = "correct-horse") {
  const { response, data } = await call(env, "POST", "/auth/signup", {
    body: { email, password },
  });
  assert.equal(response.status, 201, JSON.stringify(data));
  return data;
}

test("health advertises account auth and hourly/monthly limits", async () => {
  const env = makeEnv();
  const { response, data } = await call(env, "GET", "/health");
  assert.equal(response.status, 200);
  assert.equal(data.accountRequired, true);
  assert.equal(data.hourlyTokenLimit, 10_000_000);
  assert.equal(data.monthlyTokenLimit, 100_000_000);
  assert.equal(data.signup, "/auth/signup");
  assert.equal(data.signin, "/auth/signin");
});

test("signup, duplicate email, signin, me, and logout", async () => {
  const env = makeEnv();
  const created = await signup(env, "Alice@Example.Test");
  assert.match(created.token, /^[A-Za-z0-9_-]+$/);
  assert.equal(created.account.email, "alice@example.test");
  assert.equal(created.usage.hourly.limit, 10_000_000);
  assert.equal(created.usage.monthly.limit, 100_000_000);
  assert.equal(created.usage.hourly.used, 0);

  const duplicate = await call(env, "POST", "/auth/signup", {
    body: { email: "alice@example.test", password: "another-password" },
  });
  assert.equal(duplicate.response.status, 409);
  assert.equal(duplicate.data.error.code, "email_taken");

  const weak = await call(env, "POST", "/auth/signup", {
    body: { email: "bob@example.test", password: "short" },
  });
  assert.equal(weak.response.status, 400);
  assert.equal(weak.data.error.code, "weak_password");

  const bad = await call(env, "POST", "/auth/signin", {
    body: { email: "alice@example.test", password: "wrong-password" },
  });
  assert.equal(bad.response.status, 401);
  assert.equal(bad.data.error.code, "invalid_credentials");

  const signedIn = await call(env, "POST", "/auth/signin", {
    body: { email: "alice@example.test", password: "correct-horse" },
  });
  assert.equal(signedIn.response.status, 200);
  assert.notEqual(signedIn.data.token, created.token);

  const me = await call(env, "GET", "/auth/me", { token: signedIn.data.token });
  assert.equal(me.response.status, 200);
  assert.equal(me.data.account.email, "alice@example.test");
  assert.equal(me.data.usage.monthly.used, 0);

  const loggedOut = await call(env, "POST", "/auth/logout", {
    token: signedIn.data.token,
  });
  assert.equal(loggedOut.response.status, 200);
  const afterLogout = await call(env, "GET", "/auth/me", {
    token: signedIn.data.token,
  });
  assert.equal(afterLogout.response.status, 401);
  assert.equal(afterLogout.data.error.code, "invalid_account_token");
});

test("v1 endpoints require an account token and never forward it upstream", async () => {
  const env = makeEnv();
  const missing = await call(env, "GET", "/v1/models");
  assert.equal(missing.response.status, 401);
  assert.equal(missing.data.error.code, "account_required");
  assert.match(missing.data.error.message, /toren signup/);

  const invalid = await call(env, "GET", "/v1/models", { token: "not-a-session" });
  assert.equal(invalid.response.status, 401);
  assert.equal(invalid.data.error.code, "invalid_account_token");

  const created = await signup(env);
  upstreamRequests = [];
  const models = await call(env, "GET", "/v1/models", { token: created.token });
  assert.equal(models.response.status, 200);
  assert.deepEqual(models.data.data.map((item) => item.id), [FREE_MODEL]);
  assert.equal(upstreamRequests.length, 1);
  assert.equal(
    upstreamRequests[0].headers.get("authorization"),
    "Bearer upstream-test-key",
  );
  assert.equal(models.response.headers.get("x-toren-hourly-limit-tokens"), "10000000");
  assert.equal(models.response.headers.get("x-toren-monthly-limit-tokens"), "100000000");
  assert.equal(models.response.headers.get("x-toren-limit-tokens"), "10000000");
});

test("usage is tied to the account and returned in quota headers", async () => {
  const env = makeEnv();
  const alice = await signup(env, "alice@example.test");
  const bob = await signup(env, "bob@example.test");

  const chat = await call(env, "POST", "/v1/chat/completions", {
    token: alice.token,
    body: { model: FREE_MODEL, messages: [{ role: "user", content: "hi" }] },
  });
  assert.equal(chat.response.status, 200);
  assert.equal(chat.data.usage.total_tokens, 7);

  const aliceMe = await call(env, "GET", "/auth/me", { token: alice.token });
  assert.equal(aliceMe.data.usage.hourly.used, 7);
  assert.equal(aliceMe.data.usage.monthly.used, 7);
  assert.equal(aliceMe.data.usage.hourly.remaining, 10_000_000 - 7);
  assert.equal(aliceMe.data.usage.monthly.remaining, 100_000_000 - 7);

  const bobMe = await call(env, "GET", "/auth/me", { token: bob.token });
  assert.equal(bobMe.data.usage.hourly.used, 0);
  assert.equal(bobMe.data.usage.monthly.used, 0);

  const next = await call(env, "POST", "/v1/chat/completions", {
    token: alice.token,
    body: { model: FREE_MODEL, messages: [{ role: "user", content: "again" }] },
  });
  assert.equal(next.response.status, 200);
  assert.equal(next.response.headers.get("x-toren-used-tokens"), "7");
  assert.equal(next.response.headers.get("x-toren-hourly-used-tokens"), "7");
  assert.equal(next.response.headers.get("x-toren-monthly-used-tokens"), "7");
  assert.equal(next.response.headers.get("x-toren-remaining-tokens"), String(10_000_000 - 7));
});

test("paid models are rejected for accounts on the free plan", async () => {
  const env = makeEnv();
  const created = await signup(env);
  upstreamRequests = [];
  const response = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body: { model: PAID_MODEL, messages: [{ role: "user", content: "hi" }] },
  });
  assert.equal(response.response.status, 403);
  assert.equal(response.data.error.code, "model_not_free");
  assert.equal(upstreamRequests.length, 0);
});

function reservationEstimate(body) {
  const raw = JSON.stringify(body);
  const completion = Number(body.max_tokens || body.max_completion_tokens || body.max_output_tokens);
  const estimate = Math.ceil(raw.length / 4) + (Number.isFinite(completion) && completion > 0 ? Math.min(200000, Math.floor(completion)) : 2048);
  return Math.max(1, estimate);
}

test("hourly limit returns 429 hourly_token_limit before exceeding the reservation", async () => {
  const body = { model: FREE_MODEL, messages: [{ role: "user", content: "hi" }], max_tokens: 5 };
  const limit = reservationEstimate(body);
  const env = makeEnv({ HOURLY_TOKEN_LIMIT: String(limit), MONTHLY_TOKEN_LIMIT: "1000" });
  const created = await signup(env);
  const first = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body,
  });
  assert.equal(first.response.status, 200);
  const limited = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body,
  });
  assert.equal(limited.response.status, 429);
  assert.equal(limited.data.error.code, "hourly_token_limit");
  assert.equal(limited.data.error.limit_tokens, limit);
  assert.equal(limited.data.error.used_tokens, 7);
  assert.equal(
    limited.response.headers.get("x-toren-remaining-tokens"),
    String(limit - 7),
  );
});

test("monthly limit returns 429 monthly_token_limit even when hourly is available", async () => {
  const body = { model: FREE_MODEL, messages: [{ role: "user", content: "hi" }], max_tokens: 5 };
  const limit = reservationEstimate(body);
  const env = makeEnv({ HOURLY_TOKEN_LIMIT: "1000", MONTHLY_TOKEN_LIMIT: String(limit) });
  const created = await signup(env);
  const first = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body,
  });
  assert.equal(first.response.status, 200);
  const limited = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body,
  });
  assert.equal(limited.response.status, 429);
  assert.equal(limited.data.error.code, "monthly_token_limit");
  assert.equal(limited.data.error.limit_tokens, limit);
  assert.equal(limited.data.error.used_tokens, 7);
  assert.equal(
    limited.response.headers.get("x-toren-monthly-remaining-tokens"),
    String(limit - 7),
  );
});

test("telemetry endpoint still accepts opt-in batches and blocks unauthenticated reads", async () => {
  const env = makeEnv();
  const post = await call(env, "POST", "/telementry/bughelp", {
    body: { schema: 1, client: { version: "test" }, events: [{ event: "x", data: {} }] },
  });
  assert.equal(post.response.status, 200);
  assert.equal(post.data.ok, true);
  assert.equal(post.data.events, 1);
  const denied = await call(env, "GET", "/telementry/bughelp");
  assert.equal(denied.response.status, 401);
  const listed = await call(env, "GET", "/telementry/bughelp", {
    headers: { "x-telemetry-key": env.DATA_KEY },
  });
  assert.equal(listed.response.status, 200);
  assert.equal(listed.data.count, 1);
  assert.equal(listed.data.records[0].payload.events[0].event, "x");
});

test("signup data is encrypted at rest with purpose-specific keys", async () => {
  const env = makeEnv();
  const email = "alice@example.test";
  const password = "correct-horse";
  const created = await signup(env, email, password);

  const entries = [...env.LIMITS.store.entries()];
  assert.equal(entries.length, 3);
  assert.equal(
    entries.filter(([key]) => key.startsWith("usage:") || key.startsWith("ratelimit:")).length,
    0,
  );
  const purposes = [];
  for (const [key, entry] of entries) {
    assert.ok(!key.includes(email), "KV key must not contain plaintext email");
    assert.ok(!entry.value.includes(email), "KV value must not contain plaintext email");
    assert.ok(!entry.value.includes(password), "KV value must not contain plaintext password");
    assert.ok(!entry.value.includes(created.account.id), "KV value must not contain plaintext account id");
    assert.ok(!entry.value.includes(created.token), "KV value must not contain plaintext session token");
    const parsed = JSON.parse(entry.value);
    assert.equal(parsed.v, 2);
    assert.ok(typeof parsed.purpose === "string" && parsed.purpose.length > 0);
    assert.ok(typeof parsed.iv === "string" && parsed.iv.length > 0);
    assert.ok(typeof parsed.data === "string" && parsed.data.length > 0);
    purposes.push(parsed.purpose);
  }
  assert.deepEqual(purposes.sort(), ["account", "email-index", "session"]);

  const emailDigest = createHash("sha256").update(email).digest("hex");
  assert.equal(env.LIMITS.store.has("account-email:" + emailDigest), false);
  assert.ok([...env.LIMITS.store.keys()].some((key) => key.startsWith("account-email-v2:")));
  assert.ok([...env.LIMITS.store.keys()].includes("account:" + created.account.id));
  const tokenDigest = createHash("sha256").update(created.token).digest("hex");
  assert.ok(env.LIMITS.store.has("session:" + tokenDigest));
  assert.equal(env.LIMITS.store.has("session:" + created.token), false);

  const signedIn = await call(env, "POST", "/auth/signin", {
    body: { email, password },
  });
  assert.equal(signedIn.response.status, 200, JSON.stringify(signedIn.data));
  const nextTokenDigest = createHash("sha256").update(signedIn.data.token).digest("hex");
  const nextSession = JSON.parse(env.LIMITS.store.get("session:" + nextTokenDigest).value);
  assert.equal(nextSession.v, 2);
  assert.equal(nextSession.purpose, "session");
});

test("legacy v1 accounts and plaintext email indexes migrate on signin", async () => {
  const dataKey = Buffer.alloc(32, 7).toString("base64");
  const env = makeEnv({ DATA_KEY: dataKey });
  const email = "legacy@example.test";
  const password = "correct-horse";
  const accountId = "0123456789abcdef0123456789abcdef";
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const material = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(password),
    "PBKDF2",
    false,
    ["deriveBits"],
  );
  const bits = await crypto.subtle.deriveBits(
    { name: "PBKDF2", salt, iterations: 100000, hash: "SHA-256" },
    material,
    256,
  );
  const account = {
    id: accountId,
    email,
    password_salt: Buffer.from(salt).toString("base64"),
    password_hash: Buffer.from(bits).toString("base64"),
    password_iterations: 100000,
    created_at: Date.now(),
  };
  const legacyKey = await crypto.subtle.importKey(
    "raw",
    new Uint8Array(Buffer.from(dataKey, "base64")),
    { name: "AES-GCM" },
    false,
    ["encrypt"],
  );
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const cipher = await crypto.subtle.encrypt(
    { name: "AES-GCM", iv },
    legacyKey,
    new TextEncoder().encode(JSON.stringify(account)),
  );
  const legacyEncrypted = {
    v: 1,
    iv: Buffer.from(iv).toString("base64"),
    data: Buffer.from(cipher).toString("base64"),
  };
  await env.LIMITS.put("account:" + accountId, JSON.stringify(legacyEncrypted));
  const legacyIndexKey =
    "account-email:" + createHash("sha256").update(email).digest("hex");
  await env.LIMITS.put(legacyIndexKey, accountId);

  const signedIn = await call(env, "POST", "/auth/signin", {
    body: { email, password },
  });
  assert.equal(signedIn.response.status, 200, JSON.stringify(signedIn.data));
  assert.equal(signedIn.data.account.email, email);

  const keys = [...env.LIMITS.store.keys()];
  assert.equal(keys.includes(legacyIndexKey), false);
  const keyedKey = keys.find((key) => key.startsWith("account-email-v2:"));
  assert.ok(keyedKey);
  const indexValue = env.LIMITS.store.get(keyedKey).value;
  const indexRecord = JSON.parse(indexValue);
  assert.equal(indexRecord.v, 2);
  assert.equal(indexRecord.purpose, "email-index");
  assert.ok(!indexValue.includes(accountId));

  const sessionKey =
    "session:" + createHash("sha256").update(signedIn.data.token).digest("hex");
  const sessionRecord = JSON.parse(env.LIMITS.store.get(sessionKey).value);
  assert.equal(sessionRecord.v, 2);
  assert.equal(sessionRecord.purpose, "session");

  const me = await call(env, "GET", "/auth/me", {
    token: signedIn.data.token,
  });
  assert.equal(me.response.status, 200);
  assert.equal(me.data.account.email, email);
});

test("legacy plaintext session records are encrypted when used", async () => {
  const env = makeEnv();
  const created = await signup(env);
  const sessionKey =
    "session:" + createHash("sha256").update(created.token).digest("hex");
  const now = Date.now();
  await env.LIMITS.put(
    sessionKey,
    JSON.stringify({
      account_id: created.account.id,
      created_at: now,
      expires_at: now + 3600 * 1000,
    }),
    { expirationTtl: 3600 },
  );

  const me = await call(env, "GET", "/auth/me", { token: created.token });
  assert.equal(me.response.status, 200, JSON.stringify(me.data));
  const raw = env.LIMITS.store.get(sessionKey).value;
  const stored = JSON.parse(raw);
  assert.equal(stored.v, 2);
  assert.equal(stored.purpose, "session");
  assert.ok(!raw.includes(created.account.id));
});

test("account ciphertext cannot be replayed under another purpose", async () => {
  const env = makeEnv();
  const created = await signup(env);
  const accountKey = "account:" + created.account.id;
  const sessionKey =
    "session:" + createHash("sha256").update(created.token).digest("hex");
  env.LIMITS.store.get(accountKey).value =
    env.LIMITS.store.get(sessionKey).value;
  const me = await call(env, "GET", "/auth/me", { token: created.token });
  assert.equal(me.response.status, 401);
  assert.equal(me.data.error.code, "invalid_account_token");
});

test("signup stores nothing when encryption is not configured", async () => {
  const env = makeEnv({ DATA_KEY: "" });
  const response = await call(env, "POST", "/auth/signup", {
    body: { email: "alice@example.test", password: "correct-horse" },
  });
  assert.equal(response.response.status, 503);
  assert.equal(response.data.error.code, "server_error");
  assert.equal(env.LIMITS.store.size, 0);
});

test("durable object usage reserves, settles, and releases failed upstream requests", async () => {
  const body = {
    model: FREE_MODEL,
    messages: [{ role: "user", content: "hi" }],
    max_tokens: 50,
  };
  const env = makeEnv({
    ACCOUNTS: true,
    HOURLY_TOKEN_LIMIT: "5000",
    MONTHLY_TOKEN_LIMIT: "50000",
  });
  const created = await signup(env);
  const kvKeys = [...env.LIMITS.store.keys()];
  assert.equal(kvKeys.filter((key) => key.startsWith("usage:")).length, 0);

  const first = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body,
  });
  assert.equal(first.response.status, 200, JSON.stringify(first.data));
  const afterFirst = await call(env, "GET", "/auth/me", { token: created.token });
  assert.equal(afterFirst.data.usage.hourly.used, 7);
  assert.equal(afterFirst.data.usage.monthly.used, 7);

  const mockedFetch = globalThis.fetch;
  globalThis.fetch = async () => {
    throw new Error("upstream down");
  };
  const failed = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body,
  });
  assert.equal(failed.response.status, 502);
  assert.equal(failed.data.error.type, "upstream_error");
  const afterFailure = await call(env, "GET", "/auth/me", {
    token: created.token,
  });
  assert.equal(afterFailure.data.usage.hourly.used, 7);
  assert.equal(afterFailure.data.usage.monthly.used, 7);
  globalThis.fetch = mockedFetch;

  const estimate = reservationEstimate(body);
  env.HOURLY_TOKEN_LIMIT = String(7 + estimate - 1);
  upstreamRequests = [];
  const denied = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body,
  });
  assert.equal(denied.response.status, 429);
  assert.equal(denied.data.error.code, "hourly_token_limit");
  assert.equal(denied.data.error.used_tokens, 7);
  assert.equal(upstreamRequests.length, 0);
  const afterDenied = await call(env, "GET", "/auth/me", {
    token: created.token,
  });
  assert.equal(afterDenied.data.usage.hourly.used, 7);
});

test("streaming responses settle usage from SSE totals", async () => {
  const env = makeEnv({
    ACCOUNTS: true,
    HOURLY_TOKEN_LIMIT: "5000",
    MONTHLY_TOKEN_LIMIT: "50000",
  });
  const created = await signup(env);
  const mockedFetch = globalThis.fetch;
  const chunks = [
    'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n',
    'data: {"usage":{"total_tokens":12}}\n\n',
    "data: [DONE]\n\n",
  ];
  globalThis.fetch = async (url, init = {}) => {
    if (String(url).startsWith("https://upstream.test/v1/chat/completions")) {
      const encoder = new TextEncoder();
      const stream = new ReadableStream({
        start(controller) {
          for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
          controller.close();
        },
      });
      return new Response(stream, {
        status: 200,
        headers: { "content-type": "text/event-stream" },
      });
    }
    return mockedFetch(url, init);
  };
  const result = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body: {
      model: FREE_MODEL,
      messages: [{ role: "user", content: "hi" }],
      stream: true,
      max_tokens: 10,
    },
  });
  assert.equal(result.response.status, 200);
  await result.ctx.flush();
  assert.match(String(result.data), /data: \[DONE\]/);
  const me = await call(env, "GET", "/auth/me", { token: created.token });
  assert.equal(me.data.usage.hourly.used, 12);
  assert.equal(me.data.usage.monthly.used, 12);
  globalThis.fetch = mockedFetch;
});

test("concurrent requests enforce quota reservations without undercounting", async () => {
  const body = {
    model: FREE_MODEL,
    messages: [{ role: "user", content: "hi" }],
    max_tokens: 10,
  };
  const estimate = reservationEstimate(body);
  const limit = estimate * 3;
  const env = makeEnv({
    HOURLY_TOKEN_LIMIT: String(limit),
    MONTHLY_TOKEN_LIMIT: String(limit * 4),
  });
  const created = await signup(env);
  const mockedFetch = globalThis.fetch;
  let releaseGate;
  const gate = new Promise((resolve) => {
    releaseGate = resolve;
  });
  let chatCalls = 0;
  globalThis.fetch = async (url, init = {}) => {
    if (String(url).startsWith("https://upstream.test/v1/chat/completions")) {
      chatCalls += 1;
      await gate;
      return new Response(
        JSON.stringify({
          id: "chatcmpl-concurrent",
          choices: [{ message: { role: "assistant", content: "hi" } }],
          usage: { total_tokens: 10 },
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      );
    }
    return mockedFetch(url, init);
  };
  const requests = Array.from({ length: 10 }, () =>
    call(env, "POST", "/v1/chat/completions", {
      token: created.token,
      body,
    }),
  );
  const deadline = Date.now() + 1500;
  while (Date.now() < deadline && chatCalls < 3) {
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.equal(chatCalls, 3, "expected exactly three reservations");
  releaseGate();
  const results = await Promise.all(requests);
  const statuses = results.map((item) => item.response.status);
  const okCount = statuses.filter((status) => status === 200).length;
  const limited = results.filter((item) => item.response.status === 429);
  assert.equal(okCount, 3, `statuses ${statuses.join(",")}`);
  assert.equal(limited.length, 7, `statuses ${statuses.join(",")}`);
  for (const item of limited) {
    assert.equal(item.data.error.code, "hourly_token_limit");
  }
  const me = await call(env, "GET", "/auth/me", { token: created.token });
  assert.equal(me.data.usage.hourly.used, 30);
  assert.equal(me.data.usage.monthly.used, 30);
  assert.equal(
    [...env.LIMITS.store.keys()].filter((key) => key.startsWith("usage:")).length,
    0,
  );
  assert.equal(
    [...env.LIMITS.store.keys()].filter((key) => key.startsWith("ratelimit:")).length,
    0,
  );
  globalThis.fetch = mockedFetch;
});

test("signup bursts are rate limited per IP", async () => {
  const env = makeEnv({ ACCOUNTS: true });
  for (let i = 0; i < 10; i += 1) {
    const result = await call(env, "POST", "/auth/signup", {
      body: { email: `burst${i}@example.test`, password: "short" },
    });
    assert.equal(result.response.status, 400);
    assert.equal(result.data.error.code, "weak_password");
  }
  const blocked = await call(env, "POST", "/auth/signup", {
    body: { email: "burst10@example.test", password: "short" },
  });
  assert.equal(blocked.response.status, 429);
  assert.equal(blocked.data.error.code, "rate_limited");
});

test("signin limits per-IP bursts and locks out repeated account failures", async () => {
  const ipEnv = makeEnv({ ACCOUNTS: true });
  await signup(ipEnv, "alice@example.test");
  for (let i = 0; i < 20; i += 1) {
    const attempt = await call(ipEnv, "POST", "/auth/signin", {
      body: { email: `nobody${i}@example.test`, password: "wrong-password" },
    });
    assert.equal(attempt.response.status, 401);
    assert.equal(attempt.data.error.code, "invalid_credentials");
    assert.equal(attempt.data.error.message, "Invalid email or password.");
  }
  const ipBlocked = await call(ipEnv, "POST", "/auth/signin", {
    body: { email: "nobody20@example.test", password: "wrong-password" },
  });
  assert.equal(ipBlocked.response.status, 429);
  assert.equal(ipBlocked.data.error.code, "rate_limited");
  assert.match(ipBlocked.data.error.message, /Too many signin attempts/);

  const accountEnv = makeEnv({ ACCOUNTS: true });
  await signup(accountEnv, "alice@example.test");
  await signup(accountEnv, "bob@example.test");
  for (let i = 0; i < 10; i += 1) {
    const attempt = await call(accountEnv, "POST", "/auth/signin", {
      headers: { "cf-connecting-ip": `198.51.100.${i + 1}` },
      body: { email: "alice@example.test", password: "wrong-password" },
    });
    assert.equal(attempt.response.status, 401);
    assert.equal(attempt.data.error.message, "Invalid email or password.");
  }
  const locked = await call(accountEnv, "POST", "/auth/signin", {
    headers: { "cf-connecting-ip": "198.51.100.50" },
    body: { email: "alice@example.test", password: "correct-horse" },
  });
  assert.equal(locked.response.status, 429);
  assert.equal(locked.data.error.code, "rate_limited");
  assert.match(locked.data.error.message, /this account/);
  const bob = await call(accountEnv, "POST", "/auth/signin", {
    headers: { "cf-connecting-ip": "198.51.100.60" },
    body: { email: "bob@example.test", password: "correct-horse" },
  });
  assert.equal(bob.response.status, 200, JSON.stringify(bob.data));
});

test("signup verifies Turnstile tokens when a secret is configured", async () => {
  const env = makeEnv({
    ACCOUNTS: true,
    TURNSTILE_SECRET: "test-turnstile-secret",
  });
  const missing = await call(env, "POST", "/auth/signup", {
    body: { email: "bot@example.test", password: "correct-horse" },
  });
  assert.equal(missing.response.status, 403);
  assert.equal(missing.data.error.code, "bot_check_failed");

  const mockedFetch = globalThis.fetch;
  let verifyCalls = 0;
  globalThis.fetch = async (url, init = {}) => {
    if (
      String(url).startsWith(
        "https://challenges.cloudflare.com/turnstile/v0/siteverify",
      )
    ) {
      verifyCalls += 1;
      const form = String(init.body || "");
      assert.match(form, /secret=test-turnstile-secret/);
      return new Response(
        JSON.stringify({ success: form.includes("response=good-token") }),
        { status: 200, headers: { "content-type": "application/json" } },
      );
    }
    return mockedFetch(url, init);
  };
  const bad = await call(env, "POST", "/auth/signup", {
    body: {
      email: "badbot@example.test",
      password: "correct-horse",
      turnstile_token: "bad-token",
    },
  });
  assert.equal(bad.response.status, 403);
  assert.equal(bad.data.error.code, "bot_check_failed");
  const good = await call(env, "POST", "/auth/signup", {
    body: {
      email: "human@example.test",
      password: "correct-horse",
      turnstile_token: "good-token",
    },
  });
  assert.equal(good.response.status, 201, JSON.stringify(good.data));
  assert.equal(verifyCalls, 2);
  globalThis.fetch = mockedFetch;
});

test("telemetry enforces payload limits and strips unexpected fields", async () => {
  const env = makeEnv({ ACCOUNTS: true });
  let deep = { leaf: 1 };
  for (let i = 0; i < 10; i += 1) deep = { nested: deep };
  const tooDeep = await call(env, "POST", "/telementry/bughelp", {
    body: { schema: 1, events: [{ event: "deep", data: deep }] },
  });
  assert.equal(tooDeep.response.status, 400);
  assert.match(tooDeep.data.error.message, /nested too deeply/);

  const tooManyEvents = await call(env, "POST", "/telementry/bughelp", {
    body: {
      schema: 1,
      events: Array.from({ length: 201 }, (_, i) => ({ event: `e${i}` })),
    },
  });
  assert.equal(tooManyEvents.response.status, 413);

  const tooLargeArray = await call(env, "POST", "/telementry/bughelp", {
    body: {
      schema: 1,
      events: [
        {
          event: "array",
          data: { values: Array.from({ length: 101 }, (_, i) => i) },
        },
      ],
    },
  });
  assert.equal(tooLargeArray.response.status, 413);

  const tooManyKeys = await call(env, "POST", "/telementry/bughelp", {
    body: {
      schema: 1,
      events: [
        {
          event: "keys",
          data: Object.fromEntries(
            Array.from({ length: 65 }, (_, i) => [`k${i}`, i]),
          ),
        },
      ],
    },
  });
  assert.equal(tooManyKeys.response.status, 413);

  const missingName = await call(env, "POST", "/telementry/bughelp", {
    body: { schema: 1, events: [{ data: {} }] },
  });
  assert.equal(missingName.response.status, 400);
  assert.match(missingName.data.error.message, /needs a name/);

  const sanitized = await call(env, "POST", "/telementry/bughelp", {
    body: {
      schema: 1,
      install_id: "install-abc",
      client: { version: "test", unexpected: "drop-me" },
      extra: "drop-me",
      events: [
        {
          event: "cmd",
          ts: 123,
          seq: 1,
          evil: "drop-me",
          data: { keep: 1, long: "x".repeat(9000) },
        },
      ],
    },
  });
  assert.equal(sanitized.response.status, 200, JSON.stringify(sanitized.data));
  const listed = await call(env, "GET", "/telementry/bughelp", {
    headers: { "x-telemetry-key": env.DATA_KEY },
  });
  assert.equal(listed.data.count, 1);
  const payload = listed.data.records[0].payload;
  assert.equal(payload.install_id, "install-abc");
  assert.equal(payload.extra, undefined);
  assert.equal(payload.client.unexpected, undefined);
  assert.equal(payload.client.version, "test");
  assert.equal(payload.events[0].evil, undefined);
  assert.equal(payload.events[0].data.keep, 1);
  assert.equal(payload.events[0].data.long.length, 8192);
});

test("telemetry limits installations, IPs, storage quota, and retention", async () => {
  const quotaEnv = makeEnv({
    ACCOUNTS: true,
    TELEMETRY_MAX_RECORDS: "2",
    TELEMETRY_RETENTION_DAYS: "7",
  });
  for (let i = 0; i < 3; i += 1) {
    const posted = await call(quotaEnv, "POST", "/telementry/bughelp", {
      headers: {
        "cf-connecting-ip": `203.0.113.${i + 1}`,
        "x-toren-install-id": `quota-install-${i}`,
      },
      body: {
        schema: 1,
        client: { version: "test" },
        events: [{ event: `quota-${i}` }],
      },
    });
    assert.equal(posted.response.status, 200);
    await new Promise((resolve) => setTimeout(resolve, 2));
  }
  const listed = await call(quotaEnv, "GET", "/telementry/bughelp", {
    headers: { "x-telemetry-key": quotaEnv.DATA_KEY },
  });
  assert.equal(listed.data.totalKeys, 2);
  assert.equal(listed.data.count, 2);
  const telemetryEntries = [...quotaEnv.LIMITS.store.entries()].filter(
    ([key]) => key.startsWith("telemetry:"),
  );
  assert.equal(telemetryEntries.length, 2);
  for (const [, entry] of telemetryEntries) {
    const remainingDays = (entry.expiresAt - Date.now()) / (24 * 60 * 60 * 1000);
    assert.ok(remainingDays > 6.9 && remainingDays <= 7.1);
  }

  const env = makeEnv({ ACCOUNTS: true, TELEMETRY_MAX_RECORDS: "3" });
  const body = {
    schema: 1,
    client: { version: "test" },
    events: [{ event: "probe" }],
  };
  for (let i = 0; i < 60; i += 1) {
    const posted = await call(env, "POST", "/telementry/bughelp", {
      headers: {
        "cf-connecting-ip": `203.0.114.${i + 1}`,
        "x-toren-install-id": "install-limit-test",
      },
      body,
    });
    assert.equal(posted.response.status, 200);
  }
  const installBlocked = await call(env, "POST", "/telementry/bughelp", {
    headers: {
      "cf-connecting-ip": "203.0.114.200",
      "x-toren-install-id": "install-limit-test",
    },
    body,
  });
  assert.equal(installBlocked.response.status, 429);
  assert.match(installBlocked.data.error.message, /installation/);

  for (let i = 0; i < 120; i += 1) {
    const posted = await call(env, "POST", "/telementry/bughelp", {
      headers: {
        "cf-connecting-ip": "198.51.100.77",
        "x-toren-install-id": `ip-limit-${i}`,
      },
      body,
    });
    assert.equal(posted.response.status, 200, `request ${i}`);
  }
  const ipBlocked = await call(env, "POST", "/telementry/bughelp", {
    headers: {
      "cf-connecting-ip": "198.51.100.77",
      "x-toren-install-id": "ip-limit-final",
    },
    body,
  });
  assert.equal(ipBlocked.response.status, 429);
  assert.match(ipBlocked.data.error.message, /Too many telemetry requests/);
});

test("concurrent signups for the same email create exactly one account", async () => {
  const env = makeEnv();
  const attempts = 8;
  const results = await Promise.all(
    Array.from({ length: attempts }, (_, i) =>
      call(env, "POST", "/auth/signup", {
        body: {
          email: i % 2 === 0 ? "Race@Example.Test" : "race@example.test",
          password: "correct-horse",
        },
        headers: { "cf-connecting-ip": `198.51.100.${i + 1}` },
      }),
    ),
  );
  const statuses = results.map((item) => item.response.status);
  assert.equal(
    statuses.filter((status) => status === 201).length,
    1,
    statuses.join(","),
  );
  assert.equal(
    statuses.filter((status) => status === 409).length,
    attempts - 1,
    statuses.join(","),
  );
  const keys = [...env.LIMITS.store.keys()];
  assert.equal(keys.filter((key) => key.startsWith("account:")).length, 1);
  assert.equal(keys.filter((key) => key.startsWith("account-email-v2:")).length, 1);
  assert.equal(keys.filter((key) => key.startsWith("session:")).length, 1);
  const signedIn = await call(env, "POST", "/auth/signin", {
    body: { email: "race@example.test", password: "correct-horse" },
  });
  assert.equal(signedIn.response.status, 200, JSON.stringify(signedIn.data));
});

test("account, quota, and telemetry routes fail closed without the ACCOUNTS binding", async () => {
  const env = makeEnv({ ACCOUNTS: false });
  const signupResult = await call(env, "POST", "/auth/signup", {
    body: { email: "nobinding@example.test", password: "correct-horse" },
  });
  assert.equal(signupResult.response.status, 503);
  assert.equal(signupResult.data.error.code, "server_error");
  const signinResult = await call(env, "POST", "/auth/signin", {
    body: { email: "nobinding@example.test", password: "correct-horse" },
  });
  assert.equal(signinResult.response.status, 503);
  const apiResult = await call(env, "GET", "/v1/models", {
    token: "fake-token",
  });
  assert.equal(apiResult.response.status, 503);
  const telemetryResult = await call(env, "POST", "/telementry/bughelp", {
    body: { schema: 1, events: [{ event: "test" }] },
  });
  assert.equal(telemetryResult.response.status, 503);
  assert.match(telemetryResult.data.error.message, /rate limiting is not configured/);
});

test("settling a reservation across an hour or month rollover keeps current usage", async () => {
  const env = makeEnv({ ACCOUNTS: true });
  const now = new Date();
  const currentHour = now.toISOString().slice(0, 13);
  const currentMonth = now.toISOString().slice(0, 7);
  const previousHour = new Date(
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), now.getUTCHours() - 1),
  )
    .toISOString()
    .slice(0, 13);
  const previousMonth = new Date(
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - 1, 1),
  )
    .toISOString()
    .slice(0, 7);
  const makeStore = () => {
    const store = new AccountStore({ storage: new FakeDOStorage() }, env);
    const callStore = async (action, payload) => {
      const request = new Request(`https://account-store.internal/${action}`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(payload),
      });
      const response = await store.fetch(request);
      assert.equal(response.status, 200);
      const data = await response.json();
      assert.equal(data.ok, true);
      return data;
    };
    return callStore;
  };

  const callHour = makeStore();
  const reserved = await callHour("reserve", {
    hourKey: previousHour,
    monthKey: currentMonth,
    tokens: 1000,
    hourlyLimit: 10000,
    monthlyLimit: 100000,
  });
  assert.equal(reserved.allowed, true);
  assert.equal(reserved.reserved, 1000);
  const next = await callHour("reserve", {
    hourKey: currentHour,
    monthKey: currentMonth,
    tokens: 100,
    hourlyLimit: 10000,
    monthlyLimit: 100000,
  });
  assert.equal(next.allowed, true);
  assert.equal(next.hourlyUsed, 100);
  assert.equal(next.monthlyUsed, 1100);
  await callHour("settle", {
    hourKey: previousHour,
    monthKey: currentMonth,
    delta: -1000,
  });
  const after = await callHour("usage", {
    hourKey: currentHour,
    monthKey: currentMonth,
  });
  assert.equal(after.hourlyUsed, 100);
  assert.equal(after.monthlyUsed, 100);

  const callMonth = makeStore();
  const oldMonthReserved = await callMonth("reserve", {
    hourKey: previousHour,
    monthKey: previousMonth,
    tokens: 500,
    hourlyLimit: 10000,
    monthlyLimit: 100000,
  });
  assert.equal(oldMonthReserved.allowed, true);
  const newMonth = await callMonth("reserve", {
    hourKey: currentHour,
    monthKey: currentMonth,
    tokens: 50,
    hourlyLimit: 10000,
    monthlyLimit: 100000,
  });
  assert.equal(newMonth.allowed, true);
  assert.equal(newMonth.hourlyUsed, 50);
  assert.equal(newMonth.monthlyUsed, 50);
  await callMonth("settle", {
    hourKey: previousHour,
    monthKey: previousMonth,
    delta: -500,
  });
  const nextMonth = await callMonth("usage", {
    hourKey: currentHour,
    monthKey: currentMonth,
  });
  assert.equal(nextMonth.hourlyUsed, 50);
  assert.equal(nextMonth.monthlyUsed, 50);
});

test("CORS ignores wildcard and null origins while allowing exact origins", async () => {
  const wildcard = makeEnv({ ALLOWED_ORIGIN: "*" });
  const wildcardResult = await call(wildcard, "GET", "/health", {
    headers: { origin: "https://evil.example" },
  });
  assert.equal(wildcardResult.response.headers.get("access-control-allow-origin"), null);

  const exact = makeEnv({ ALLOWED_ORIGIN: "https://app.example, https://other.example" });
  const allowed = await call(exact, "GET", "/health", {
    headers: { origin: "https://app.example" },
  });
  assert.equal(allowed.response.headers.get("access-control-allow-origin"), "https://app.example");
  const denied = await call(exact, "GET", "/health", {
    headers: { origin: "https://evil.example" },
  });
  assert.equal(denied.response.headers.get("access-control-allow-origin"), null);
  const nullOrigin = await call(exact, "GET", "/health", {
    headers: { origin: "null" },
  });
  assert.equal(nullOrigin.response.headers.get("access-control-allow-origin"), null);
});

test("client-supplied X-Forwarded-For cannot bypass per-IP rate limits", async () => {
  const env = makeEnv({ ACCOUNTS: true });
  for (let i = 0; i < 10; i += 1) {
    const result = await call(env, "POST", "/auth/signup", {
      headers: { "x-forwarded-for": `203.0.113.${i + 1}` },
      body: { email: `spoof${i}@example.test`, password: "short" },
    });
    assert.equal(result.response.status, 400);
  }
  const blocked = await call(env, "POST", "/auth/signup", {
    headers: { "x-forwarded-for": "203.0.113.200" },
    body: { email: "spoof-final@example.test", password: "short" },
  });
  assert.equal(blocked.response.status, 429);
});

test("upstream redirects are rejected without leaking the upstream key", async () => {
  const env = makeEnv();
  const created = await signup(env);
  const mockedFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url: String(url), headers: new Headers(init.headers || {}), redirect: init.redirect });
    if (String(url).startsWith("https://upstream.test/v1/chat/completions")) {
      return new Response(null, {
        status: 302,
        headers: { location: "https://evil.example/steal" },
      });
    }
    return mockedFetch(url, init);
  };
  const result = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body: { model: FREE_MODEL, messages: [{ role: "user", content: "hi" }], max_tokens: 5 },
  });
  assert.equal(result.response.status, 502);
  assert.match(result.data.error.message, /redirects are not allowed/);
  const chatCalls = calls.filter((item) => item.url.includes("/v1/chat/completions"));
  assert.equal(chatCalls.length, 1);
  assert.equal(chatCalls[0].headers.get("authorization"), "Bearer upstream-test-key");
  assert.equal(chatCalls[0].redirect, "manual");
  assert.equal(calls.some((item) => item.url.startsWith("https://evil.example")), false);
  globalThis.fetch = mockedFetch;
  const me = await call(env, "GET", "/auth/me", { token: created.token });
  assert.equal(me.data.usage.hourly.used, 0);
});

test("large prompts reserve their full estimated token cost", async () => {
  const largeBody = {
    model: FREE_MODEL,
    messages: [{ role: "user", content: "x".repeat(900000) }],
    max_tokens: 5,
  };
  const estimate = reservationEstimate(largeBody);
  assert.ok(estimate > 200000);
  const env = makeEnv({
    HOURLY_TOKEN_LIMIT: String(200000),
    MONTHLY_TOKEN_LIMIT: String(1000000),
  });
  const created = await signup(env);
  upstreamRequests = [];
  const result = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body: largeBody,
  });
  assert.equal(result.response.status, 429);
  assert.equal(result.data.error.code, "hourly_token_limit");
  assert.equal(upstreamRequests.length, 0);
});
