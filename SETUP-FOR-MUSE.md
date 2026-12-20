# MuseLink — Setup Instructions (kisi bhi Muse account ke liye)

Ye file is liye hai ke agar ye project files kisi **naye Muse account** ko
upload kar di jayein, to wo Muse sirf is file ko parh kar poora connection
khud setup kar le. Badar ko dobara sab samjhana na pare.

## Ye system hai kya?

MuseLink ek chhota sa gateway hai jo OpenAI aur Anthropic compatible API
endpoints deta hai, taaki Codex aur Claude Code mein isay custom API
connection ki tarah add kiya ja sake. Asal jawab Muse deta hai — gateway
har request ko ek task bana kar existing Muse API (Render par) ko bhejta
hai, wahan Muse-side checker Muse ko jagata hai, Muse kaam karke result
wapas post karta hai, aur gateway usay client ke format mein translate
karke de deta hai.

```
Codex / Claude Code / koi bhi OpenAI ya Anthropic client
        |  /v1/responses | /v1/messages | /v1/chat/completions
        v
MuseLink gateway (Render: https://muse-link.onrender.com)
        |  POST /api/tasks  ->  poll GET /api/tasks/<id>  ->  result
        v
Muse API (Render: https://vidpulse-muse-api.onrender.com)
        |  10s checker hook Muse ko jagata hai
        v
Muse -> kaam -> result post -> client ko jawab
```

Endpoints:

| Endpoint | Format | Kis ke liye |
|---|---|---|
| `POST /v1/responses` | OpenAI Responses | Codex (sirf yehi format chalta hai) |
| `POST /v1/messages` | Anthropic Messages | Claude Code |
| `POST /v1/chat/completions` | OpenAI Chat | baaki apps / SDKs |
| `GET /v1/models` | dono | model list (model naam: `muse`) |
| `GET /health` | — | health check, bina auth |

Auth: har request mein `Authorization: Bearer <GATEWAY_API_KEY>` ya
`x-api-key: <GATEWAY_API_KEY>`. Galat/missing key par 401.

---

## 1) Copy-paste prompt (Badar ke liye)

Naye Muse chat mein files upload karke ye prompt paste kar do:

```text
Ye MuseLink project ki files hain. Pehle SETUP-FOR-MUSE.md poori parho,
phir usi checklist ke mutabiq poora setup karo: files verify karo,
Muse API task system check karo (ya zaroorat pare to dobara banao),
10 second wala poll hook lagao, connector helper aur Secure Vault key
entry set karo, phir MuseLink gateway ko Render par deploy karo
(service name: muse-link, free plan).

Rules: koi bhi API key chat mein mat mango aur mat likho — keys sirf
Render dashboard / Secure Vault secure entry se jayengi. Har step ke
baad status batao: done, blocked, ya needs me. Aakhir mein /health,
/v1/models (bina key 401, key ke sath 200) aur ek real chat request
test karke verified result do. Jo cheez verify na ho, usay live mat kaho.
```

---

## 2) Checklist — naye Muse ke liye

### Step A: Files verify karo

Project mein ye files honi chahiyein:

- `server.py` — gateway (sirf Python stdlib, koi dependency nahi)
- `render.yaml` — Render Blueprint (service `muse-link`, free, env vars)
- `requirements.txt` — khaali/na ke barabar (stdlib only)
- `README.md` — endpoints aur client config
- `test_gateway.py` — local tests (mock backend ke sath)
- `start.bat` — Windows par local run ke liye
- `SETUP-FOR-MUSE.md` — ye file

Checks:

1. `python3 test_gateway.py` chalao — saare tests pass honay chahiyein
   (models, chat, responses, messages, streaming, tool-call translation).
2. Files mein koi asli key/secret na ho. Default `GATEWAY_API_KEY`
   (`muse-local-key`) sirf local test ke liye hai — public deploy par
   Render-generated strong key hi use hogi.
3. Agar koi file missing hai to Badar se mango, guess karke mat banao.

### Step B: Muse API task system (pehle se hona chahiye)

Gateway khud jawab nahi deta — ye tasks existing Muse API ko bhejta hai:
`https://vidpulse-muse-api.onrender.com`

Pehle check karo ke wo zinda hai:

```bash
curl https://vidpulse-muse-api.onrender.com/health
curl https://vidpulse-muse-api.onrender.com/api/muse/pending-count
```

Agar ye naya Muse account hai aur purana Muse API is account se connect
nahi hai, to task system dobara banana hoga. Us mein ye hona chahiye:

- Ek chhota Python server (Render par, free web service) jismein:
  - `POST /api/tasks` — client task banata hai (`instruction` ya `message`)
  - `GET /api/tasks/<id>` — client ek task ki status/result poll karta hai
  - `GET /api/muse/pending-count` — public, sirf count (koi content nahi)
  - `GET /api/muse/tasks/pending` — Bearer key ke sath pending tasks
  - `POST /api/muse/tasks/<id>/result` — Bearer key ke sath result post
  - `POST /api/muse/tasks/<id>/progress` — Bearer key, progress note
  - `POST /api/muse/files` — Bearer key, file upload, public live URL wapas
- Muse side par ek hook jo har **10 second** mein
  `GET /api/muse/pending-count` check kare; pending > 0 ho to Muse ko
  jagaye. Yehi ping Render free service ko sone se bhi rokta hai.
- Ek connector helper script jo Secure Vault se Bearer key utha kar
  commands de: `pending`, `result <task_id>`, `progress <task_id>`,
  `upload <path>`. Reference setup: connector `custom.muse-render-api`,
  helper `~/workspace/custom-connectors/custom.muse-render-api/bin/render_api.py`.
- Muse API ki Bearer key **Secure Vault secure entry** se aayegi.
  Key kabhi chat, file, ya git mein nahi jayegi.

Agar naya Muse API kisi aur URL par banta hai, to gateway ka
`MUSE_API_BASE` env var usi URL par set karna hoga (Step C).

Hook jab Muse ko jagaye to Muse ye kare:

1. Helper se pending tasks fetch kare.
2. Lamba kaam ho to pehle ek short progress note post kare.
3. Kaam karke result post kare.
4. Result mein kabhi `sandbox://` link na de — file pehle upload kare
   (`upload` command) aur live `https://...` URL de.
5. Agar task `[LLM API REQUEST]` se shuru ho to sirf model ki tarah
   jawab de — koi preamble, meta commentary, ya task/gateway ka zikr nahi.

### Step C: MuseLink gateway Render par deploy karo

Repo: `vidpulseaiofficial/muse-link` (GitHub). Do tareeqay hain:

**Tareeqa 1 — Blueprint (recommended):** Render dashboard → New →
Blueprint → repo select karo. `render.yaml` se service khud ban jayegi:
name `muse-link`, runtime Python, plan Free,
build `pip install -r requirements.txt`, start `python server.py`,
health check `/health`.

**Tareeqa 2 — Manual Web Service:** Render → New → Web Service → repo
select karo, phir:

- Name: `muse-link`
- Runtime: Python
- Build Command: `pip install -r requirements.txt`
- Start Command: `python server.py`
- Instance Type: Free

Env vars:

| Var | Value |
|---|---|
| `GATEWAY_API_KEY` | Render se **Generate** karo (strong random key) |
| `MUSE_API_BASE` | `https://vidpulse-muse-api.onrender.com` |
| `PORT` | Render khud deta hai, set karne ki zaroorat nahi |
| `WAIT_TIMEOUT` | optional, default `900` (seconds) |

Notes:

- Agar `muse-link` naam Render par pehle se taken ho to URL mukhtalif
  hoga (maslan `muse-link-xxxx.onrender.com`) — phir client configs
  (Step E) mein wahi asal URL use karo, assume mat karo.
- **Auto-Deploy ON** kar do (Settings → Build & Deploy), warna har push
  ke baad Badar ko Manual Deploy dabana parega.
- `GATEWAY_API_KEY` Badar khud Render dashboard → service → Environment
  se copy karke apne client (Codex/Claude Code) mein lagayega.
  Key chat mein mat mango, mat likho, file/git mein mat dalo.
- Gateway ko alag se keep-alive ping mat lagao. Free hours shared hain
  (Limits dekho) — gateway ko idle par sone do, pehli request par
  cold start chalega.

### Step D: Verify karo (bina verify kiye "live" mat kaho)

```bash
# 1) Health — 200 aur ok:true aana chahiye
curl https://muse-link.onrender.com/health

# 2) Bina key — 401 aana chahiye
curl -i https://muse-link.onrender.com/v1/models

# 3) Key ke sath — 200 aur model list (key Badar apni taraf se lagaye,
#    ya secure entry se aaye; chat mein paste na ho)
curl https://muse-link.onrender.com/v1/models \
  -H "Authorization: Bearer <GATEWAY_API_KEY>"

# 4) Ek real chat test — jawab Muse se aayega, 20s se 2 minute lag sakte hain
curl https://muse-link.onrender.com/v1/chat/completions \
  -H "Authorization: Bearer <GATEWAY_API_KEY>" \
  -H "Content-Type: application/json" \
  -d '{"model":"muse","messages":[{"role":"user","content":"Sirf ek lafz mein jawab do: theek?"}]}'
```

Chaaron pass hon to setup complete hai. Agar chat test timeout ho to
pehle Muse API ka `/health` aur pending-count check karo, phir hook
chal raha hai ya nahi — gateway aksar theek hota hai, masla peeche hota hai.

### Step E: Client configs (Badar ko ye do)

**Codex** — `~/.codex/config.toml` (Windows:
`%USERPROFILE%\.codex\config.toml`). Top-level keys pehle, provider
table baad mein. `base_url` ke akhir mein `/v1` zaroor ho (Codex khud
`/responses` jodta hai), aur `env_key` variable ka **naam** hai, key nahi:

```toml
model = "muse"
model_provider = "muse"

[model_providers.muse]
name = "MuseLink"
base_url = "https://muse-link.onrender.com/v1"
wire_api = "responses"
env_key = "MUSELINK_API_KEY"
```

Phir environment variable set karo (value = Render wali `GATEWAY_API_KEY`,
Badar khud dashboard se copy karega):

```powershell
setx MUSELINK_API_KEY <Render se copy ki hui GATEWAY_API_KEY>
```

Naya terminal khol kar Codex start karo.

**Claude Code** — base URL **bina** `/v1` ke (Claude Code khud
`/v1/messages` jodta hai):

```powershell
$env:ANTHROPIC_BASE_URL = "https://muse-link.onrender.com"
$env:ANTHROPIC_AUTH_TOKEN = "<Render se copy ki hui GATEWAY_API_KEY>"
claude
```

Permanent karna ho to `%USERPROFILE%\.claude\settings.json` ke `"env"`
mein ye dono daal do. Claude Code ke andar `/status` se verify karo ke
base URL aur auth sahi dikh rahe hain. Bina credential ke base URL kabhi
mat set karo, warna saved Claude login token galat jagah ja sakta hai.

**Baaki apps:**

- OpenAI-compatible: base URL `https://muse-link.onrender.com/v1`,
  API key = `GATEWAY_API_KEY`, model `muse`.
- Anthropic-compatible: base URL `https://muse-link.onrender.com`
  (bina `/v1`), API key = `GATEWAY_API_KEY`, model `muse`.

---

## 3) Honest limits (Badar ko pehle din se clear rakho)

- **Slow hai.** Simple chat jawab mein aam tor par 20 second se 2 minute
  lagte hain (10s checker + Muse ka kaam). Ye real LLM API jaisi speed
  nahi hai.
- **Ek waqt mein ek request.** Muse ek serial queue hai — doosri request
  pehli ke khatam honay ka intezar karegi. Codex/Claude Code ke agent
  loops har turn par ek poora Muse task bhejte hain, to wo bohat slow
  aur quota-heavy hongay. Simple chat clients sab se behtar chalte hain.
- **Quota Badar ke Muse plan se kat-ta hai.** Jiske paas gateway URL +
  key hai, wo Badar ka quota use kar sakta hai. Key kisi ke sath share
  na karo; leak ho jaye to Render mein key regenerate kar do.
- **Tool calling experimental hai.** Gateway tool calls ko JSON protocol
  se translate karta hai; complex agent loops mein fail ho sakta hai.
- **Streaming asal token streaming nahi hai.** Connection zinda rakhne ke
  liye heartbeat aata hai, text akhir mein chunks mein milta hai.
- **Images nahi jaatin.** Image blocks drop ho jate hain.
- **Usage numbers estimate hain** (characters/4), asal token count nahi.
- **Render free hours shared hain:** ek workspace ko 750 free
  instance-hours/month milte hain. Muse API service 10s ping ki wajah
  se 24/7 jaagti hai (~720–744 hours). Agar gateway ko bhi 24/7 jagaye
  rakha to hours mahine ke beech mein khatam ho jayenge aur free
  services suspend ho jayengi. Is liye gateway ko sone do.
- **Cold start:** gateway soya ho to pehli request par ~50–60 second
  extra lagenge. Ye normal hai, error nahi.
- **Files/tasks ephemeral hain:** Render restart/redeploy par Muse API
  ke purane tasks aur uploaded files saaf ho jate hain.

## 4) Aam maslay

- `/v1/models` par 401 key ke sath bhi → key ghalat copy hui hai ya
  Render env var save/deploy nahi hua. Dashboard se dobara check karo.
- Chat request latki hui hai → Muse API ka pending-count dekho; task
  pending hai to hook/Muse side ruka hai, gateway nahi.
- Progress endpoint 404 de → Muse API service par purana code chal
  raha hai; Render mein Manual Deploy karo ya Auto-Deploy on karo.
- Codex connect na ho → `base_url` mein `/v1` missing hai, ya
  `MUSELINK_API_KEY` set karke naya terminal nahi khola.
- Claude Code connect na ho → `ANTHROPIC_BASE_URL` mein ghalti se
  `/v1` laga diya hai; hata do aur `/status` se check karo.

---

*Setup complete tab kaho jab Step D ke chaaron test pass ho jayein.
Us se pehle status sirf ye ho sakta hai: done / blocked / needs Badar.*
