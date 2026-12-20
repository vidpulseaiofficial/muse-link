# MuseLink — Render Deploy Guide

Repo: `https://github.com/vidpulseaiofficial/muse-link` (private)
Service name: `muse-link` — expected URL: `https://muse-link.onrender.com`

> Note: repo private hai, is liye Render par sirf link paste karne se nahi hoga.
> Render mein **GitHub se sign in** karke repo select karna parega.

---

## Option A — Blueprint import (recommended, asaan)

Repo mein `render.yaml` pehle se hai, to Render saari settings khud utha lega.

1. Render dashboard kholo → **New +** → **Blueprint**
2. **GitHub se sign in / connect** karo (account: `vidpulseaiofficial`)
3. Repo list se **`vidpulseaiofficial/muse-link`** select karo
4. Blueprint name / service preview check karo:
   - Service: `muse-link` (web, Python, Free plan)
   - Env: `GATEWAY_API_KEY` auto-generate hoga, `MUSE_API_BASE` set hoga
5. **Apply** dabao — deploy start ho jayega
6. Deploy complete honay ka wait karo (logs mein `MuseLink gateway` wali line aayegi)

## Option B — New Web Service (manual settings)

Agar Blueprint na use karna ho to:

1. Render dashboard → **New +** → **Web Service**
2. GitHub connect karke repo **`vidpulseaiofficial/muse-link`** select karo, branch `main`
3. Settings ye rakho:

| Setting | Value |
|---|---|
| Name | `muse-link` |
| Runtime | Python |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `python server.py` |
| Instance Type | Free |
| Health Check Path | `/health` |

4. Environment variables add karo:

| Key | Value |
|---|---|
| `GATEWAY_API_KEY` | **Generate** button se khud generate karwao |
| `MUSE_API_BASE` | `https://vidpulse-muse-api.onrender.com` |

5. **Create Web Service** dabao aur deploy complete honay do

---

## Deploy ke baad (dono options ke liye)

1. **GATEWAY_API_KEY copy karo:** Service → **Environment** tab → `GATEWAY_API_KEY` ki value khud copy karke apne paas safe rakho.
   ⚠️ Ye key chat mein kabhi paste mat karna — sirf apne PC ki config/env mein lagani hai.
2. **Auto-Deploy ON karo:** Service → **Settings → Build & Deploy → Auto-Deploy: Yes**
   Taaki aagay GitHub par push hotay hi Render khud deploy kar de, manual click na karna pare.
3. Agar kabhi code push ke baad deploy na ho to: **Manual Deploy → Deploy latest commit**

## Verify karo ke live hai

1. Browser mein kholo: `https://muse-link.onrender.com/health`
   Expected: `{"ok": true, ...}` jaisa response
2. Bina key ke `https://muse-link.onrender.com/v1/models` kholo
   Expected: **401** — ye achi baat hai, matlab API key protection kaam kar rahi hai

## Warnings

- **Naam taken ho sakta hai:** Agar Render par `muse-link` naam pehle se kisi aur ka hai, to tumhari service ko suffix wala URL milega (maslan `muse-link-xxxx.onrender.com`). Aisi surat mein **har jagah wahi actual URL** use karna jo Render dashboard mein dikhe.
- **Free hours share hotay hain:** Ye dusri free service hai. Dono services (ye + `vidpulse-muse-api`) mil kar **750 free hours/month** share karti hain. Is liye MuseLink ko **sonay do** — is par koi keep-alive ping mat lagana, warna hours khatam ho kar dono suspend ho sakti hain.
- **Cold start:** Sonay ke baad pehli request par service jagti hai, takreeban **50–60 second** extra lag sakta hai. Ye normal hai.

## Final client URLs

Deploy ke baad ye URLs Codex / Claude Code mein lagengi (actual URL suffix wala ho to wahi use karna):

- **Codex / OpenAI-compatible apps:** base URL `https://muse-link.onrender.com/v1`
- **Claude Code:** `ANTHROPIC_BASE_URL=https://muse-link.onrender.com` (note: is mein `/v1` **nahi** lagana)

Dono mein API key wahi `GATEWAY_API_KEY` hai jo tumne Environment tab se copy ki thi.
