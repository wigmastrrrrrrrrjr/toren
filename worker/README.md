# Toren AI Worker

Cloudflare Worker that proxies Toren AI requests to TokenRouter.

## What it does

- Proxies `/v1/*` requests to `https://api.tokenrouter.com` (or `UPSTREAM_URL`).
- Requires a client `Authorization: Bearer <PROXY_TOKEN>` when `PROXY_TOKEN` is set.
- Stores upstream TokenRouter keys in the `TOKENROUTER_API_KEYS` secret (comma or newline separated) and picks one per request.
- Enforces a per-IP daily token limit (`DAILY_TOKEN_LIMIT`, default `1000000000`) using KV (`LIMITS` binding).
- Returns limit headers (`x-toren-limit-tokens`, `x-toren-used-tokens`, `x-toren-remaining-tokens`, `x-toren-limit-reset`).
- Sets CORS to `ALLOWED_ORIGIN` (defaults to the worker's own URL).

## Setup

```bash
cd worker
wrangler kv namespace create LIMITS
# put the printed id in wrangler.toml

wrangler secret put TOKENROUTER_API_KEYS
wrangler secret put PROXY_TOKEN
wrangler secret put DAILY_TOKEN_LIMIT

npm run check
wrangler deploy
```

## Notes

- Do not commit API keys or tokens.
- Cloudflare Workers do not have fixed outbound IPs. If an upstream key uses IP allowlisting, use a fixed-IP relay instead of relying on the Worker IP.
