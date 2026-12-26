import assert from "node:assert/strict";
import test, { afterEach, beforeEach } from "node:test";

import worker from "../src/index.js";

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
  return {
    LIMITS: new FakeKV(),
    DATA_KEY: "test-data-key-not-a-real-secret",
    TOKENROUTER_API_KEYS: "upstream-test-key",
    FREE_MODELS: [FREE_MODEL, "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"].join(","),
    UPSTREAM_URL: "https://upstream.test",
    ...overrides,
  };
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

test("hourly limit returns 429 hourly_token_limit", async () => {
  const env = makeEnv({ HOURLY_TOKEN_LIMIT: "5", MONTHLY_TOKEN_LIMIT: "1000" });
  const created = await signup(env);
  const first = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body: { model: FREE_MODEL, messages: [{ role: "user", content: "hi" }] },
  });
  assert.equal(first.response.status, 200);
  const limited = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body: { model: FREE_MODEL, messages: [{ role: "user", content: "hi" }] },
  });
  assert.equal(limited.response.status, 429);
  assert.equal(limited.data.error.code, "hourly_token_limit");
  assert.equal(limited.data.error.limit_tokens, 5);
  assert.equal(limited.data.error.used_tokens, 7);
  assert.equal(limited.response.headers.get("x-toren-remaining-tokens"), "0");
});

test("monthly limit returns 429 monthly_token_limit even when hourly is available", async () => {
  const env = makeEnv({ HOURLY_TOKEN_LIMIT: "1000", MONTHLY_TOKEN_LIMIT: "5" });
  const created = await signup(env);
  const first = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body: { model: FREE_MODEL, messages: [{ role: "user", content: "hi" }] },
  });
  assert.equal(first.response.status, 200);
  const limited = await call(env, "POST", "/v1/chat/completions", {
    token: created.token,
    body: { model: FREE_MODEL, messages: [{ role: "user", content: "hi" }] },
  });
  assert.equal(limited.response.status, 429);
  assert.equal(limited.data.error.code, "monthly_token_limit");
  assert.equal(limited.data.error.limit_tokens, 5);
  assert.equal(limited.data.error.used_tokens, 7);
  assert.equal(limited.response.headers.get("x-toren-monthly-remaining-tokens"), "0");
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
