# Render Secrets, Token Key Rotation, and HTTPS Runbook

## 1. Secrets Management (Render Dashboard Only)

Never commit `.env` files, private keys, or live credentials to Git. All secret environment variables in `render.yaml` are marked `sync: false` and must be entered in the **Render Dashboard → Environment**:

- `YT_INTEL_TOKEN_KEYS` — JSON object mapping positive integer key versions to base64-encoded 32-byte keys, e.g. `{"1": "<base64-32-byte-key>"}`.
- `YT_INTEL_GOOGLE_CLIENT_ID` / `YT_INTEL_GOOGLE_CLIENT_SECRET` / `YT_INTEL_GOOGLE_REDIRECT_URI`
- `YT_INTEL_SUPABASE_ISSUER` / `YT_INTEL_SUPABASE_JWKS_URL`
- `YT_INTEL_ALLOWED_ORIGINS` — exact-match HTTPS origins (no wildcards).

Generate a fresh 32-byte key locally (printed to `stdout` only, never written to disk):

```sh
uv run python scripts/generate_token_key.py
```

## 2. Rotating `YT_INTEL_TOKEN_KEYS`

1. Generate a new key with `scripts/generate_token_key.py`.
2. Add the new version to `YT_INTEL_TOKEN_KEYS` alongside the existing version(s), e.g. `{"1": "<old>", "2": "<new>"}`.
3. Update `YT_INTEL_ACTIVE_TOKEN_KEY_VERSION=2` and redeploy.
4. Re-encrypt stored `GoogleGrantRecord` rows using `yt_intel.security.rotate_blob(...)` (decrypts with `blob.key_version`, re-encrypts under `active_version`).
5. Once all rows are migrated to version `2`, remove version `1` from `YT_INTEL_TOKEN_KEYS`.

## 3. HTTPS & Proxy Headers

- Render terminates TLS at the edge and forwards `X-Forwarded-Proto: https` to the application.
- `render.yaml` starts Uvicorn with `--proxy-headers` and sets `YT_INTEL_REQUIRE_HTTPS=true` and `YT_INTEL_TRUST_PROXY_HEADERS=true`.
- Render sends its deploy probe to `GET /readyz` over the internal HTTP connection. Verify the public service using HTTPS. For a non-loopback proxy peer, configure Uvicorn's `FORWARDED_ALLOW_IPS` with the trusted proxy addresses for that environment. [Render FastAPI deployment guide](https://render.com/articles/fastapi-production-best-practices)
- `validate_settings()` rejects `environment=prod` if `require_https` is `False` or if `supabase_issuer`, `supabase_jwks_url`, or `google_redirect_uri` do not use `https://`.

## 4. Supabase OAuth Client Acceptance

1. Select the specific Singapore region (`ap-southeast-1`) for the Supabase project. Configure asymmetric JWT signing and set `YT_INTEL_SUPABASE_ISSUER` to `https://<project-ref>.supabase.co/auth/v1`, `YT_INTEL_SUPABASE_JWKS_URL` to that issuer plus `/.well-known/jwks.json`, and the audience to the expected user access-token audience (`authenticated` by default). [Supabase regions](https://supabase.com/docs/guides/platform/regions) · [Token validation](https://supabase.com/docs/guides/auth/oauth-server/oauth-flows#token-validation)
2. Enable the Supabase OAuth 2.1 server and configure the project's sign-in and consent UI. Register the target MCP client or configure its supported client registration flow. The app advertises the Supabase issuer and validates supplied access tokens. Supabase OAuth onboarding also requires a hosted consent path that displays the requested permissions and records explicit approval or denial. [Supabase OAuth server setup](https://supabase.com/docs/guides/auth/oauth-server/getting-started)
3. Set the Google redirect URI to `https://<render-service>.onrender.com/oauth/google/callback` using the service's actual hostname so the app advertises the same host in its MCP metadata. Verify an anonymous HTTPS `POST /mcp` receives `401` with `WWW-Authenticate`. In the target client, complete Supabase sign-in with a synthetic test account, then verify MCP initialization and tool listing. Read `yt-intel://policy/status` and confirm both live switches are `false`. Record the outcome and the MCP client version.
