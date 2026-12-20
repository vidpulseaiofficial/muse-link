# MuseLink — curl test examples

Ye examples MuseLink gateway ko direct test karne ke liye hain. Pehle apni
gateway key environment variable mein set kar lo (key Render dashboard →
muse-link service → Environment → `GATEWAY_API_KEY` se copy karo, chat ya
git mein kabhi mat daalo):

```bash
export MUSELINK_API_KEY=<paste-gateway-key-here>   # macOS/Linux
```
```bat
set MUSELINK_API_KEY=<paste-gateway-key-here>      :: Windows cmd
```

Note: agar Render par `muse-link` naam pehle se taken tha to URL ke akhir
mein suffix hoga (maslan `https://muse-link-xxxx.onrender.com`) — neeche
apna asal URL use karo. Reply aane mein **20 second se 2 minute** lag sakte
hain, aur pehli request par Render cold start ki wajah se ~50-60 second extra.
Streaming mein beech beech mein heartbeat/ping events aana normal hai.

Windows cmd mein `$MUSELINK_API_KEY` ki jagah `%MUSELINK_API_KEY%` likho,
aur line-continuation `\` ki jagah `^` use karo (ya ek hi line mein likho).

## 1. Health check (key nahi chahiye)

```bash
curl https://muse-link.onrender.com/health
```

Expected: `{"ok": true, "service": "MuseLink (gateway)", ...}`

## 2. Models list (key ke sath)

```bash
curl https://muse-link.onrender.com/v1/models \
  -H "Authorization: Bearer $MUSELINK_API_KEY"
```

Expected: models `muse`, `muse-api`, `claude-muse`, `gpt-muse`.

## 3. Models list (key ke baghair — 401 expected)

```bash
curl -i https://muse-link.onrender.com/v1/models
```

Expected: `401` error. Ye confirm karta hai ke auth kaam kar raha hai.

## 4. Chat Completions (OpenAI format, non-streaming)

```bash
curl https://muse-link.onrender.com/v1/chat/completions \
  -H "Authorization: Bearer $MUSELINK_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "muse",
    "messages": [
      {"role": "user", "content": "Ek line mein batao tum kon ho?"}
    ]
  }'
```

## 5. Chat Completions (streaming)

```bash
curl -N https://muse-link.onrender.com/v1/chat/completions \
  -H "Authorization: Bearer $MUSELINK_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "muse",
    "stream": true,
    "messages": [
      {"role": "user", "content": "1 se 5 tak counting likho."}
    ]
  }'
```

Stream `data: [DONE]` par khatam hoga. Jawab akhir mein chunks mein aata
hai; beech mein khamoshi/heartbeat normal hai.

## 6. Responses API (Codex wala format)

```bash
curl https://muse-link.onrender.com/v1/responses \
  -H "Authorization: Bearer $MUSELINK_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "muse",
    "input": "Ek chhota sa haiku likho barish par."
  }'
```

Streaming ke liye `"stream": true` add karo aur `curl -N` use karo;
stream `response.completed` event par khatam hoga.

## 7. Messages API (Anthropic / Claude Code format)

```bash
curl https://muse-link.onrender.com/v1/messages \
  -H "x-api-key: $MUSELINK_API_KEY" \
  -H "anthropic-version: 2023-06-01" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "muse",
    "max_tokens": 512,
    "messages": [
      {"role": "user", "content": "Assalam o alaikum, ek line mein jawab do."}
    ]
  }'
```

Expected: Anthropic format mein jawab, `stop_reason: "end_turn"`.
Streaming ke liye `"stream": true` add karo; stream `message_stop`
event par khatam hoga, beech mein `ping` events normal hain.
