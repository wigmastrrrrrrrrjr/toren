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
- Encrypts account and security data with AES-GCM using purpose-specific keys derived from `DATA_KEY` via HKDF-SHA256, with the purpose bound as authenticated data. Account records, encrypted email lookup entries, session records, consent records, and telemetry records each use their own purpose. Legacy v1 account records remain readable, and legacy email indexes and plaintext session records migrate when used.
- Issues random session tokens that expire after 60 days. Only a SHA-256 hash of each session token is used as the KV key; the session record itself is stored encrypted.

### Quota accounting

- Enforces account-based token limits: 10,000,000 tokens per UTC hour and 100,000,000 tokens per calendar month by default (`HOURLY_TOKEN_LIMIT` and `MONTHLY_TOKEN_LIMIT` overrides).
- Uses a Durable Object (`AccountStore`, bound as `ACCOUNTS`) for strongly consistent, transactional usage accounting. KV is not used for usage counters or rate limit buckets.
- Before forwarding a request, the worker estimates the maximum tokens for that request and atomically reserves them in the account's Durable Object. If the reservation would exceed the hourly or monthly limit, the whole request is rejected with `429` and no partial reservation is kept.
- After the upstream response completes (including streaming responses parsed from SSE totals), the worker settles the reservation to the actual token usage. Failed upstream requests release the reservation.
- Returns quota headers on every `/v1/*` response: `x-toren-hourly-limit-tokens`, `x-toren-hourly-used-tokens`, `x-toren-hourly-remaining-tokens`, `x-toren-hourly-limit-reset`, `x-toren-monthly-limit-tokens`, `x-toren-monthly-used-tokens`, `x-toren-monthly-remaining-tokens`, and `x-toren-monthly-limit-reset`. Legacy hourly aliases `x-toren-limit-tokens`, `x-toren-used-tokens`, `x-toren-remaining-tokens`, and `x-toren-limit-reset` are also sent.
- Returns `429` with error code `hourly_token_limit` or `monthly_token_limit` when an account reaches a limit.
- Account, API, and telemetry routes fail closed with `503` if the `ACCOUNTS` Durable Object binding is missing.

### Authentication abuse controls

- Signup is limited to 10 attempts per IP per 10 minutes.
- Signin is limited to 20 attempts per IP per 10 minutes.
- Failed signins for one normalized email are limited to 10 per 15 minutes. Lockout checks use a peek before password hashing so a blocked account does not consume more CPU, and invalid credentials return a generic `Invalid email or password.` response.
- Signup verifies a Cloudflare Turnstile token when `TURNSTILE_SECRET` is configured. Clients pass `turnstile_token` in the signup JSON body.
- Email uniqueness uses a transactional claim in the `AccountStore` Durable Object keyed by the normalized email lookup. Concurrent signups for the same email create exactly one account; failed signups release their claim.

### Models

- Lists only free TokenRouter models on `GET /v1/models` and rejects non-free chat models with `403 model_not_free`. Free models are fetched from `https://api.tokenrouter.com/api/pricing` (`model_ratio <= 0` and `model_price <= 0`) and cached; `FREE_MODELS` can override the list.
- Stores upstream TokenRouter keys in the `TOKENROUTER_API_KEYS` secret (comma or newline separated) and picks one per request.

### Telemetry and privacy

- Records opt-in CLI bug-help telemetry:
  - `POST /telementry/bughelp` (alias `POST /telemetry/bughelp`) accepts JSON batches.
  - Limits: 1 MiB body, 200 events per batch, nesting depth 8, strings 8192 characters, 64 object keys, and 100 array items. Client metadata is checked against an allowlist and unexpected fields are discarded.
  - Ingestion is rate limited per IP (120 requests per hour) and per installation identifier when supplied (60 requests per hour). Clients may send `install_id` in the JSON body or `X-Toren-Install-Id`.
  - Telemetry records are encrypted with AES-GCM using a purpose-specific key derived from `DATA_KEY`. Records expire after 30 days by default (`TELEMETRY_RETENTION_DAYS`) and stored records are capped (default 2000, `TELEMETRY_MAX_RECORDS`), trimming the oldest entries.
  - `GET /telementry/bughelp?limit=50` lists decrypted records. `DELETE /telementry/bughelp` deletes all telemetry records.
  - Admin `GET` and `DELETE` require `X-Telemetry-Key: <key>` or `Authorization: Bearer <key>` matching `TELEMETRY_KEY` (or `DATA_KEY` if `TELEMETRY_KEY` is not set).
- Stores encrypted per-IP usage/consent records for security and abuse prevention. Unlocked records expire after 30 days of inactivity; records are locked in after 30 days of use.
- Serves the landing page at `/` and Terms of Service at `/tos` (alias `/terms`).
- CORS is disabled by default (`ALLOWED_ORIGIN` empty). Set `ALLOWED_ORIGIN` to a comma-separated list of exact browser origins if a browser client needs access. `OPTIONS` requests return `204`.

## Setup and deploy

```bash
cd worker
npm run check
wrangler secret put TOKENROUTER_API_KEYS
wrangler secret put DATA_KEY
# Optional: wrangler secret put TELEMETRY_KEY
# Optional: wrangler secret put TURNSTILE_SECRET
wrangler deploy
```

`wrangler.toml` declares the `ACCOUNTS` Durable Object binding (`AccountStore`) and the `v1` migration that creates the SQLite-backed Durable Object class. Run `wrangler deploy` to create or migrate the binding. Keep the binding and migration in `wrangler.toml` for all future deploys.

`LIMITS` KV still stores account records, sessions, keyed email indexes, consent records, and telemetry records. The old KV namespace creation step is only needed for a brand new account; existing deployments can keep the namespace id already listed in `wrangler.toml`.

Required secrets and bindings:

| Name | Description |
| --- | --- |
| `ACCOUNTS` | Durable Object namespace bound to `AccountStore`. Required for usage reservations, auth rate limits, telemetry rate limits, and signup email claims. |
| `LIMITS` | KV namespace binding used for accounts, sessions, email indexes, consent records, and telemetry. |
| `DATA_KEY` | Master secret for AES-GCM encryption and HMAC keys derived via HKDF-SHA256. Use a 32-byte base64 key (for example `openssl rand -base64 32`). Required for accounts, sessions, security records, usage, email claims, and telemetry. Keep it stable across deploys. |
| `TOKENROUTER_API_KEYS` | Upstream TokenRouter API key or keys. Never sent to clients. |

Optional settings:

| Name | Default | Description |
| --- | --- | --- |
| `ALLOWED_ORIGIN` | empty | Comma-separated exact CORS origins. No CORS headers are sent when unset. |
| `UPSTREAM_URL` | `https://api.tokenrouter.com` | Upstream OpenAI-compatible API base. |
| `HOURLY_TOKEN_LIMIT` | `10000000` | Per-account hourly token limit. |
| `MONTHLY_TOKEN_LIMIT` | `100000000` | Per-account monthly token limit. |
| `TELEMETRY_KEY` | unset | Key for telemetry admin GET/DELETE. Falls back to `DATA_KEY`. |
| `TELEMETRY_RETENTION_DAYS` | `30` | Telemetry retention in days. |
| `TELEMETRY_MAX_RECORDS` | `2000` | Maximum stored telemetry records before trimming the oldest. |
| `TURNSTILE_SECRET` | unset | Cloudflare Turnstile secret for signup bot verification. |
| `FREE_MODELS` | fetched | Comma or newline separated allowlist of free model ids. |

## Migration notes

- Deploy the worker with the `ACCOUNTS` Durable Object migration before serving traffic. Existing accounts, sessions, email indexes, and telemetry records in `LIMITS` continue to work and legacy records migrate when used.
- Old KV keys for usage counters and rate limits (for example `usage:*` and `ratelimit:*`) are no longer read or written. Usage resets to zero under the new Durable Object accounting after deploy; this avoids trusting non-atomic legacy counters.
- Deploying without the `ACCOUNTS` binding makes `/auth/*`, `/v1/*`, and telemetry ingestion fail closed with `503`. The landing page, `/tos`, and `/health` remain available.
- Rotating `DATA_KEY` makes existing encrypted account, session, consent, email claim, usage, and telemetry records unreadable.
- Changes to `AccountStore` storage layout must be accompanied by a new Durable Object migration tag in `wrangler.toml`.

## Tests

```bash
npm run check
```

This runs `node --check` on `src/index.js` and the worker test suite in `test/worker.test.mjs` with fake KV, fake Durable Object bindings, and fake upstream fetch. The tests cover transactional quota reservations, concurrent limit enforcement, streaming settlement, auth rate limits and lockout, Turnstile, telemetry schema and retention limits, concurrent duplicate signup claims, and fail-closed behavior when the Durable Object binding is missing.

## Notes

- Do not commit API keys, tokens, or `DATA_KEY` values.
- Cloudflare Workers do not have fixed outbound IPs. If an upstream key uses IP allowlisting, use a fixed-IP relay instead of relying on the Worker IP.
- Configure alerts on Worker errors, `429` spikes, and telemetry storage growth in the Cloudflare dashboard. The worker caps stored telemetry records, but external monitoring is still recommended.
