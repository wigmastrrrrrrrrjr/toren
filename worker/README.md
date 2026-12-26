# Toren AI Worker

Cloudflare Worker that proxies Toren AI requests to TokenRouter.

## What it does

- Proxies `/v1/*` requests to `https://api.tokenrouter.com` (or `UPSTREAM_URL`).
- Requires a Toren AI account session token for every `/v1/*` request. Request tokens are never forwarded upstream.
- Provides account endpoints:
  - `POST /auth/signup` with `{"email":"you@example.com","password":"at-least-8-chars"}`
  - `POST /auth/signin` with `{"email":"you@example.com","password":"your-password"}`
  - `GET /auth/me` with `Authorization: Bearer <session token>`
  - `POST /auth/logout` with `Authorization: Bearer <session token>`
- Hashes passwords with PBKDF2-SHA256 and a per-account salt. Email lookup keys are keyed HMAC-SHA256 hashes, and email lookup values are encrypted.
- Encrypts signup and account data with AES-GCM using purpose-specific keys derived from `DATA_KEY` via HKDF-SHA256, with the purpose bound as authenticated data. Account records, encrypted email lookup entries, session records, usage counters, and per-IP security records each use their own purpose. Legacy v1 account records remain readable, and legacy email indexes and plaintext session records migrate when used.
- Issues random session tokens that expire after 60 days. Only a SHA-256 hash of each session token is used as the KV key; the session record itself is stored encrypted.
- Enforces account-based token limits: 10,000,000 tokens per UTC hour and 100,000,000 tokens per calendar month by default (`HOURLY_TOKEN_LIMIT` and `MONTHLY_TOKEN_LIMIT` overrides).
- Returns quota headers on every `/v1/*` response: `x-toren-hourly-limit-tokens`, `x-toren-hourly-used-tokens`, `x-toren-hourly-remaining-tokens`, `x-toren-hourly-limit-reset`, `x-toren-monthly-limit-tokens`, `x-toren-monthly-used-tokens`, `x-toren-monthly-remaining-tokens`, and `x-toren-monthly-limit-reset`. Legacy hourly aliases `x-toren-limit-tokens`, `x-toren-used-tokens`, `x-toren-remaining-tokens`, and `x-toren-limit-reset` are also sent.
- Returns `429` with error code `hourly_token_limit` or `monthly_token_limit` when an account reaches a limit.
- Lists only free TokenRouter models on `GET /v1/models` and rejects non-free chat models with `403 model_not_free`. Free models are fetched from `https://api.tokenrouter.com/api/pricing` (`model_ratio <= 0` and `model_price <= 0`) and cached; `FREE_MODELS` can override the list.
- Stores upstream TokenRouter keys in the `TOKENROUTER_API_KEYS` secret (comma or newline separated) and picks one per request.
- Stores encrypted per-IP usage/consent records for security and abuse prevention. Unlocked records expire after 30 days of inactivity; records are locked in after 30 days of use.
- Serves the landing page at `/` and Terms of Service at `/tos` (alias `/terms`).
- CORS is controlled by `ALLOWED_ORIGIN` (default `*`). `OPTIONS` requests return `204`.
- Records opt-in CLI bug-help telemetry:
  - `POST /telementry/bughelp` (alias `POST /telemetry/bughelp`) accepts JSON batches with at most 200 events and 1 MB per request. The `telementry` spelling is the documented client path; both paths work.
  - Telemetry records are encrypted with AES-GCM using a purpose-specific key derived from `DATA_KEY` and expire after 30 days.
  - `GET /telementry/bughelp?limit=50` lists decrypted records. `DELETE /telementry/bughelp` deletes all telemetry records.
  - Admin `GET` and `DELETE` require `X-Telemetry-Key: <key>` or `Authorization: Bearer <key>` matching `TELEMETRY_KEY` (or `DATA_KEY` if `TELEMETRY_KEY` is not set).

## Setup

```bash
cd worker
wrangler kv namespace create LIMITS
# put the printed id in wrangler.toml

wrangler secret put TOKENROUTER_API_KEYS
wrangler secret put DATA_KEY
# Optional: wrangler secret put TELEMETRY_KEY

npm run check
wrangler deploy
```

Required secrets and bindings:

| Name | Description |
| --- | --- |
| `LIMITS` | KV namespace binding used for accounts, sessions, usage counters, consent records, and telemetry. |
| `DATA_KEY` | Master secret for AES-GCM encryption and HMAC keys derived via HKDF-SHA256. Use a 32-byte base64 key (for example `openssl rand -base64 32`). Required for accounts, sessions, usage, security records, and telemetry. |
| `TOKENROUTER_API_KEYS` | Upstream TokenRouter API key or keys. Never sent to clients. |

Optional settings:

| Name | Default | Description |
| --- | --- | --- |
| `ALLOWED_ORIGIN` | `*` | CORS allow-origin value. |
| `UPSTREAM_URL` | `https://api.tokenrouter.com` | Upstream OpenAI-compatible API base. |
| `HOURLY_TOKEN_LIMIT` | `10000000` | Per-account hourly token limit. |
| `MONTHLY_TOKEN_LIMIT` | `100000000` | Per-account monthly token limit. |
| `TELEMETRY_KEY` | unset | Key for telemetry admin GET/DELETE. Falls back to `DATA_KEY`. |
| `FREE_MODELS` | fetched | Comma or newline separated allowlist of free model ids. |

## Tests

```bash
npm run check
```

This runs `node --check` on `src/index.js` and the worker test suite in `test/worker.test.mjs` with a fake KV binding and fake upstream fetch.

## Notes

- Do not commit API keys, tokens, or `DATA_KEY` values.
- Rotating `DATA_KEY` makes existing encrypted account, session, usage, security, and telemetry records unreadable.
- Cloudflare Workers do not have fixed outbound IPs. If an upstream key uses IP allowlisting, use a fixed-IP relay instead of relying on the Worker IP.
