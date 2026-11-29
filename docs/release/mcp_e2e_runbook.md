# MCP End-to-End Verification Runbook

## Automated Verification

Run the Streamable HTTP MCP protocol suite against the in-process FastAPI + MCP SDK server:

```bash
uv run pytest tests/e2e/mcp_protocol/test_mcp_e2e.py
```

This verifies:
- `initialize` handshake and `list_tools` returning all 10 registered tools
- Valid and invalid `similar_videos` tool calls with structured error envelopes and `request_id`
- Unauthenticated `POST /mcp` returning `401` with `WWW-Authenticate`
- Disallowed `Origin` returning `403`
- Concurrent authenticated client sessions (`alice` and `bob`)

## Manual Client Pass (Claude Desktop / Streamable HTTP)

1. Start the server locally with `PLAYLIST_WRITES_ENABLED=false` and `LIVE_YOUTUBE_ENABLED=false`.
2. Connect the MCP client to `http://127.0.0.1:8000/mcp` with a valid bearer token and allowed `Origin`.
3. Confirm `list_tools` exposes the 10 tools and `similar_videos` returns fixture results with canonical `youtube.com/watch?v=` links and attribution.
4. Confirm `propose_playlist` -> `confirm_execute_playlist` (round 1 `input_required` -> round 2 `approve`) requires explicit confirmation and never writes to live YouTube while policy gates remain closed.
