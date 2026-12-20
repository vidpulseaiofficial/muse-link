# MuseLink (separate gateway project)

OpenAI- and Anthropic-compatible LLM endpoints backed by the existing
Muse API task system on Render. **The existing Muse API project is untouched** —
this gateway only creates tasks on it and translates the results.

```
Codex / Claude Code / any OpenAI or Anthropic client
        |  /v1/responses | /v1/messages | /v1/chat/completions
        v
This gateway (run it on your own PC: http://localhost:8787)
        |  POST /api/tasks  ->  poll  ->  result
        v
Muse API on Render  ->  Muse (10s checker)  ->  reply
```

## Run

```bash
python server.py
```

Env (optional): `PORT` (8787), `GATEWAY_API_KEY` (default `muse-local-key` — change it),
`MUSE_API_BASE` (default `https://vidpulse-muse-api.onrender.com`), `WAIT_TIMEOUT` (900).

## Endpoints

| Format | Endpoint | Used by |
|---|---|---|
| OpenAI Chat Completions | `POST /v1/chat/completions` | Open WebUI, Continue, SDKs, most apps |
| OpenAI Responses | `POST /v1/responses` | **Codex** (only format Codex accepts now) |
| Anthropic Messages | `POST /v1/messages` | **Claude Code**, Anthropic SDK |
| Models | `GET /v1/models` | all |

Auth: `Authorization: Bearer <GATEWAY_API_KEY>` or `x-api-key: <GATEWAY_API_KEY>`.
Model name: `muse` (any name works, it is passed through).
Streaming (`"stream": true`) is supported in all three formats, with keep-alive
heartbeats while Muse works; the text itself arrives in chunks at the end
(it is not true token streaming).

## Codex (custom provider)

`~/.codex/config.toml` (Windows: `C:\Users\<you>\.codex\config.toml`) —
top-level keys first, provider table after:

```toml
model = "muse"
model_provider = "muse"

[model_providers.muse]
name = "Muse API"
base_url = "http://localhost:8787/v1"
wire_api = "responses"
env_key = "MUSELINK_API_KEY"
```

Then set the key in the environment (value = your `GATEWAY_API_KEY`):

```powershell
setx MUSELINK_API_KEY muse-local-key
```

Start the gateway, then start Codex in a new terminal.

## Claude Code (custom endpoint)

Base URL **without** `/v1` (Claude Code adds `/v1/messages` itself):

```powershell
$env:ANTHROPIC_BASE_URL = "http://localhost:8787"
$env:ANTHROPIC_AUTH_TOKEN = "muse-local-key"
claude
```

Or permanently in `%USERPROFILE%\.claude\settings.json` under `"env"`.
Check with `/status` inside Claude Code.

## curl test

```bash
curl http://localhost:8787/v1/chat/completions \
  -H "Authorization: Bearer muse-local-key" \
  -H "Content-Type: application/json" \
  -d '{"model":"muse","messages":[{"role":"user","content":"hi, ek line mein jawab do"}]}'
```

## Honest limits — read before relying on it

- **Latency:** every reply takes the Muse API path: up to ~10s pickup +
  Muse wake-up + work time. Simple chat: roughly **20s–2min per reply**.
  It will never feel like a real LLM API (which answers in ~1s).
- **One queue:** requests run one after another on one Muse account.
  Codex/Claude Code agent loops send many turns; each turn is a full
  Muse task, so a coding session can take very long and use a lot of
  Muse plan quota. Context is re-sent every turn and counts against quota.
- **Tool calling is experimental:** the gateway asks Muse to emit tool
  calls as JSON and translates them. It can work for simple cases and
  fail in complex agent loops. Treat Codex/Claude Code use as an experiment,
  not a production coding setup. Simple chat clients work best.
- **No images:** image blocks are dropped (noted in the prompt).
- **Usage numbers are estimates** (chars/4), not real token counts.
- **Security:** anyone with the gateway key + URL can spend your Muse quota.
  Run it on localhost. If you deploy it publicly (render.yaml included),
  set a strong `GATEWAY_API_KEY`. A second always-on Render free service
  shares the 750 free hours/month with the Muse API service — both awake
  24/7 will run out mid-month, so local running is recommended.
