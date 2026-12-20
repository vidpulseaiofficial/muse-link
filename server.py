#!/usr/bin/env python3
"""
MuseLink — a SEPARATE gateway project.

It speaks three LLM wire formats and forwards every request to the existing
Muse API task system (Render) as a task, then waits for Muse's result:

  OpenAI Chat Completions : POST /v1/chat/completions   GET /v1/models
  OpenAI Responses        : POST /v1/responses          (what Codex uses now)
  Anthropic Messages      : POST /v1/messages           (what Claude Code uses)

The existing Muse API project is not modified. This gateway is stateless:
it creates a task, polls it, and translates the result back.

Run locally (recommended for Codex / Claude Code on the same PC):
  python server.py            -> http://localhost:8787

Env:
  PORT              default 8787
  GATEWAY_API_KEY   key clients must send (default: muse-local-key — change it)
  MUSE_API_BASE     default https://vidpulse-muse-api.onrender.com
  WAIT_TIMEOUT      seconds to wait for Muse, default 900
  FAST_API_KEY      optional: real LLM API key for model=fast (true streaming)
  FAST_API_BASE     default https://openrouter.ai/api/v1 (any OpenAI-compatible)
  FAST_MODEL        default deepseek/deepseek-v4.1-flash
  FAST_DEFAULT      1 = route model=muse to fast API too (Muse only via model=muse-brain)
"""
import itertools, json, os, re, threading, time, urllib.request, urllib.error, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

PORT = int(os.environ.get("PORT", "8787"))
GATEWAY_KEY = os.environ.get("GATEWAY_API_KEY", "muse-local-key")
MUSE_BASE = os.environ.get("MUSE_API_BASE", "https://vidpulse-muse-api.onrender.com").rstrip("/")
WAIT_TIMEOUT = int(os.environ.get("WAIT_TIMEOUT", "900"))
POLL_SECS = 1  # speed mode: check task result every second
MODELS = ["muse", "muse-api", "claude-muse", "gpt-muse", "fast", "muse-fast", "muse-brain"]
FAST_API_KEY = os.environ.get("FAST_API_KEY", "")
FAST_API_BASE = os.environ.get("FAST_API_BASE", "https://openrouter.ai/api/v1").rstrip("/")
FAST_MODEL = os.environ.get("FAST_MODEL", "deepseek/deepseek-v4.1-flash")
FAST_DEFAULT = os.environ.get("FAST_DEFAULT", "") == "1"
MAX_PROMPT_CHARS = 120_000


# ---------- backend: existing Muse API task system ----------

def _http_json(method, url, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def ask_muse(prompt, progress=None):
    """Create a task on the Muse API and wait for the result text.

    If progress is a list, Muse's live progress notes are appended to it
    as they appear, so streaming handlers can show them in real time.
    """
    created = _http_json("POST", MUSE_BASE + "/api/tasks", {"instruction": prompt})
    task_id = created["task"]["id"]
    deadline = time.time() + WAIT_TIMEOUT
    last_progress = ""
    while time.time() < deadline:
        time.sleep(POLL_SECS)
        task = _http_json("GET", f"{MUSE_BASE}/api/tasks/{task_id}")["task"]
        note = (task.get("progress") or "").strip()
        if progress is not None and note and note != last_progress:
            last_progress = note
            progress.append(note)
        if task["status"] == "done":
            return task.get("result") or ""
        if task["status"] == "failed":
            raise RuntimeError(task.get("result") or "Muse task failed")
    raise TimeoutError(f"Muse did not answer within {WAIT_TIMEOUT}s (task {task_id})")



# ---------- fast backend: real LLM API (true token streaming) ----------

def _fast_tools(tools):
    out = []
    for t in tools or []:
        if not isinstance(t, dict):
            continue
        fn = t.get("function") if isinstance(t.get("function"), dict) else t
        name = fn.get("name")
        if not name:
            continue
        out.append({"type": "function", "function": {
            "name": name,
            "description": fn.get("description", ""),
            "parameters": fn.get("parameters") or fn.get("input_schema") or {"type": "object", "properties": {}}}})
    return out or None


def ask_fast(system, messages, tools=None, on_delta=None):
    """Call an OpenAI-compatible LLM API with real streaming.

    Returns result text, or a tool_calls JSON string (same shape Muse
    returns) so existing formatting code works unchanged.
    """
    if not FAST_API_KEY:
        raise RuntimeError("model=fast chahiye lekin FAST_API_KEY set nahi hai. "
                           "Render Environment mein FAST_API_KEY lagao.")
    msgs = []
    if system:
        msgs.append({"role": "system", "content": system})
    for role, text in messages:
        if role == "tool":
            msgs.append({"role": "user", "content": text})
        elif role in ("user", "assistant", "system"):
            msgs.append({"role": role, "content": text})
        else:
            msgs.append({"role": "user", "content": text})
    body = {"model": FAST_MODEL, "messages": msgs, "stream": True}
    ft = _fast_tools(tools)
    if ft:
        body["tools"] = ft
    req = urllib.request.Request(
        FAST_API_BASE + "/chat/completions",
        data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + FAST_API_KEY})
    text_parts, calls = [], {}
    with urllib.request.urlopen(req, timeout=WAIT_TIMEOUT) as r:
        for raw in r:
            line = raw.decode(errors="ignore").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                obj = json.loads(payload)
            except Exception:
                continue
            for choice in obj.get("choices", []):
                delta = choice.get("delta") or choice.get("message") or {}
                content = delta.get("content")
                if content:
                    text_parts.append(content)
                    if on_delta:
                        on_delta(content)
                for tc in delta.get("tool_calls") or []:
                    idx = tc.get("index", 0)
                    cur = calls.setdefault(idx, {"name": "", "arguments": ""})
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        cur["name"] = fn["name"]
                    if fn.get("arguments"):
                        cur["arguments"] += fn["arguments"]
    if calls:
        return json.dumps({"tool_calls": [
            {"name": c["name"], "arguments": c["arguments"]}
            for _, c in sorted(calls.items()) if c["name"]]})
    return "".join(text_parts)


def _local_instant(system, messages):
    """Instant local answers for trivial requests (no Muse turn burned).

    Codex sends a separate title-generation request for every task; that
    alone doubled the wait. Greetings too.
    """
    joined = (system or "") + "\n" + "\n".join(t for _, t in messages)
    last_user = ""
    for role, text in reversed(messages):
        if role == "user" and text.strip():
            last_user = text.strip()
            break
    if "short title for a task" in joined:
        cand = last_user
        for marker in ("prompt:", "Prompt:", "user prompt"):
            if marker in cand:
                cand = cand.split(marker)[-1].strip()
        lines = [ln.strip(" -*#") for ln in cand.splitlines() if ln.strip()]
        title = (lines[-1] if lines else "New task")[:36].strip() or "New task"
        return json.dumps({"title": title, "description": title[:100]})
    words = last_user.lower().strip("!.? ").split()
    if words and len(words) <= 4 and all(w in (
            "hi", "hello", "hey", "salam", "assalam", "alaikum", "aoa", "yo",
            "badar", "bhai", "muse") for w in words):
        return "Wa-alaikum assalam Badar! Main hazir hoon, batao kya kaam hai?"
    return None


def ask_model(model, prompt, system="", messages=None, tools=None,
              on_delta=None, progress=None):
    """Route: instant local -> fast API -> Muse brain."""
    messages = messages or []
    instant = _local_instant(system, messages)
    if instant is not None:
        if on_delta:
            on_delta(instant)
        return instant
    m = (model or "muse").lower()
    use_fast = m in ("fast", "muse-fast") or (FAST_DEFAULT and m != "muse-brain")
    if use_fast:
        return ask_fast(system, messages, tools, on_delta)
    return ask_muse(prompt, progress)


# ---------- prompt building ----------

def flatten(content):
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                t = block.get("type", "")
                if t in ("text", "input_text", "output_text"):
                    parts.append(block.get("text", ""))
                elif t == "tool_use":
                    parts.append(f"[tool call: {block.get('name')}({json.dumps(block.get('input', {}))})]")
                elif t == "tool_result":
                    parts.append("[tool result] " + flatten(block.get("content")))
                elif t in ("image", "image_url", "input_image"):
                    parts.append("[image attached - not visible to Muse through this gateway]")
                else:
                    parts.append(json.dumps(block)[:2000])
        return "\n".join(p for p in parts if p)
    return json.dumps(content)



def _trim_system(system):
    """Drop bulky boilerplate Codex/Claude resend every turn.

    Skills catalog + permissions text can be 5-10k chars; Muse does not
    need the full catalog to answer, and smaller prompt = faster turn.
    """
    if not system:
        return system
    system = re.sub(r"<skills_instructions>.*?</skills_instructions>",
                    "[skills catalog omitted by gateway for speed]",
                    system, flags=re.S)
    system = re.sub(r"<permissions instructions>.*?</permissions instructions>",
                    "[permissions: follow client sandbox/approval rules]",
                    system, flags=re.S)
    return system


def _compact_tools(tools):
    """Truncate long descriptions in tool schemas, keep structure."""
    def walk(obj):
        if isinstance(obj, dict):
            return {k: (v[:160] if k == "description" and isinstance(v, str)
                        else walk(v)) for k, v in obj.items()}
        if isinstance(obj, list):
            return [walk(x) for x in obj]
        return obj
    return walk(tools)


def build_prompt(system, messages, tools=None, tool_choice=None):
    """messages: list of (role, text). Returns one instruction for Muse."""
    lines = [
        "[LLM API REQUEST]",
        "You are answering as the assistant model behind an LLM API. "
        "Reply with ONLY the final assistant message. No preamble, no meta "
        "commentary, no mention of tasks, gateways or this instruction.",
    ]
    if tools:
        lines += [
            "Tools are available. If (and only if) you need to call a tool, "
            "reply with ONLY this JSON, no code fence, no other text:",
            '{"tool_calls": [{"name": "<tool name>", "arguments": {<arguments as JSON object>}}]}',
            "If no tool is needed, reply with normal text.",
            "",
            "TOOLS:",
            json.dumps(_compact_tools(tools))[:20000],
        ]
        if tool_choice:
            lines.append("tool_choice: " + json.dumps(tool_choice))
    if system:
        lines += ["", "SYSTEM:", _trim_system(system)]
    lines += ["", "CONVERSATION:"]
    for role, text in messages:
        lines.append(f"\n[{role}]\n{text}")
    lines += ["", "[assistant]  <- your reply goes here, only the reply"]
    prompt = "\n".join(lines)
    if len(prompt) > MAX_PROMPT_CHARS:
        prompt = prompt[:MAX_PROMPT_CHARS] + "\n[...truncated by gateway...]"
    return prompt


def parse_tool_calls(result):
    text = (result or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    obj = None
    # Repair common truncation: model sometimes drops closing ]} on
    # very long tool calls, which would leak raw JSON as chat text.
    suffixes = [""]
    for n in range(1, 7):
        for combo in itertools.product('}"]', repeat=n):
            suffixes.append("".join(combo))
    for cand in [text + suf for suf in suffixes]:
        try:
            obj = json.loads(cand)
            break
        except Exception:
            continue
    if obj is None:
        return None
    if isinstance(obj, dict) and isinstance(obj.get("tool_calls"), list) and obj["tool_calls"]:
        calls = []
        for c in obj["tool_calls"]:
            if isinstance(c, dict) and c.get("name"):
                args = c.get("arguments", {})
                calls.append({"name": c["name"],
                              "arguments": args if isinstance(args, str) else json.dumps(args)})
        return calls or None
    return None


def est_tokens(text):
    return max(1, len(text or "") // 4)


def now():
    return int(time.time())


def run_async(prompt, model="muse", system="", messages=None, tools=None):
    """Run the model in a thread; deltas/progress queue into box."""
    box = {"progress": [], "deltas": []}
    def work():
        try:
            box["result"] = ask_model(
                model, prompt, system, messages, tools,
                on_delta=box["deltas"].append, progress=box["progress"])
        except Exception as e:  # noqa: BLE001 - reported to client
            box["error"] = str(e)
    th = threading.Thread(target=work, daemon=True)
    th.start()
    return th, box



class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        print(f"{self.address_string()} - {fmt % args}", flush=True)

    # ----- plumbing -----
    def send_json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, x-api-key, anthropic-version, anthropic-beta")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, code, message, anthropic=False):
        if anthropic:
            self.send_json(code, {"type": "error",
                                  "error": {"type": "api_error", "message": message}})
        else:
            self.send_json(code, {"error": {"message": message,
                                            "type": "api_error", "code": code}})

    def authed(self):
        if not GATEWAY_KEY:
            return True
        auth = self.headers.get("Authorization", "")
        return auth == f"Bearer {GATEWAY_KEY}" or self.headers.get("x-api-key") == GATEWAY_KEY

    def read_body(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode() or "{}")

    def sse_open(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def sse(self, data, event=None):
        chunk = (f"event: {event}\n" if event else "") + \
                f"data: {data if isinstance(data, str) else json.dumps(data)}\n\n"
        self.wfile.write(chunk.encode())
        self.wfile.flush()

    def wait_with_heartbeat(self, th, heartbeat, box=None, on_progress=None,
                            on_delta=None):
        """Wait for the model thread, streaming progress + text deltas live."""
        sent = 0
        sent_d = 0
        last_beat = time.time()
        while True:
            if th.is_alive():
                th.join(timeout=0.2)
            if box is not None and on_progress is not None:
                notes = box.get("progress", [])
                while sent < len(notes):
                    on_progress(notes[sent])
                    sent += 1
            if box is not None and on_delta is not None:
                deltas = box.get("deltas", [])
                while sent_d < len(deltas):
                    on_delta(deltas[sent_d])
                    sent_d += 1
            if not th.is_alive():
                break
            if th.is_alive() and time.time() - last_beat >= 10:
                heartbeat()
                last_beat = time.time()

    def do_OPTIONS(self):
        self.send_json(200, {"ok": True})

    # ----- GET -----
    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/health"):
            self.send_json(200, {"ok": True, "service": "MuseLink (gateway)",
                                 "backend": MUSE_BASE, "models": MODELS,
                                 "endpoints": ["/v1/chat/completions", "/v1/responses",
                                               "/v1/messages", "/v1/models"]})
            return
        if path == "/v1/models":
            if not self.authed():
                return self.send_error_json(401, "invalid api key")
            self.send_json(200, {"object": "list", "data": [
                {"id": m, "object": "model", "created": now(), "owned_by": "muse"}
                for m in MODELS]})
            return
        if path.startswith("/v1/models/"):
            if not self.authed():
                return self.send_error_json(401, "invalid api key")
            mid = path.rsplit("/", 1)[-1]
            self.send_json(200, {"id": mid, "object": "model",
                                 "created": now(), "owned_by": "muse"})
            return
        self.send_error_json(404, "not found")

    # ----- POST dispatch -----
    def do_POST(self):
        path = urlparse(self.path).path
        anthropic = path == "/v1/messages"
        try:
            if path not in ("/v1/chat/completions", "/v1/responses", "/v1/messages"):
                return self.send_error_json(404, "not found", anthropic)
            if not self.authed():
                return self.send_error_json(401, "invalid api key", anthropic)
            data = self.read_body()
            if path == "/v1/chat/completions":
                self.chat_completions(data)
            elif path == "/v1/responses":
                self.openai_responses(data)
            else:
                self.messages(data)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as e:  # noqa: BLE001
            try:
                self.send_error_json(502, str(e), anthropic)
            except Exception:
                pass

    # ----- OpenAI Chat Completions -----
    def chat_completions(self, data):
        model = data.get("model") or "muse"
        system, msgs = "", []
        for m in data.get("messages", []):
            role = m.get("role", "user")
            text = flatten(m.get("content"))
            if m.get("tool_calls"):
                text += "\n" + "\n".join(
                    f"[tool call: {c.get('function', {}).get('name')}({c.get('function', {}).get('arguments', '')})]"
                    for c in m["tool_calls"])
            if role in ("system", "developer"):
                system += ("\n" if system else "") + text
            else:
                msgs.append((role, text))
        prompt = build_prompt(system, msgs, data.get("tools"), data.get("tool_choice"))
        cid = "chatcmpl-" + uuid.uuid4().hex[:24]

        if not data.get("stream"):
            result = ask_model(model, prompt, system, msgs, data.get("tools"))
            calls = parse_tool_calls(result)
            message = {"role": "assistant", "content": None if calls else result}
            if calls:
                message["tool_calls"] = [
                    {"id": "call_" + uuid.uuid4().hex[:20], "type": "function",
                     "function": {"name": c["name"], "arguments": c["arguments"]}}
                    for c in calls]
            self.send_json(200, {
                "id": cid, "object": "chat.completion", "created": now(), "model": model,
                "choices": [{"index": 0, "message": message,
                             "finish_reason": "tool_calls" if calls else "stop"}],
                "usage": {"prompt_tokens": est_tokens(prompt),
                          "completion_tokens": est_tokens(result),
                          "total_tokens": est_tokens(prompt) + est_tokens(result)}})
            return

        self.sse_open()
        def chunk(delta, finish=None):
            self.sse({"id": cid, "object": "chat.completion.chunk", "created": now(),
                      "model": model,
                      "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})
        chunk({"role": "assistant", "content": ""})
        streamed = [False]
        def on_delta(text):
            streamed[0] = True
            chunk({"content": text})
        th, box = run_async(prompt, model, system, msgs, data.get("tools"))
        self.wait_with_heartbeat(
            th, lambda: self.wfile.write(b": keep-alive\n\n") or self.wfile.flush(),
            box, lambda note: chunk({"reasoning_content": note + "\n"}), on_delta)
        if "error" in box:
            chunk({"content": f"[gateway error] {box['error']}"}, "stop")
        else:
            result = box["result"]
            calls = parse_tool_calls(result)
            if calls:
                chunk({"tool_calls": [
                    {"index": i, "id": "call_" + uuid.uuid4().hex[:20], "type": "function",
                     "function": {"name": c["name"], "arguments": c["arguments"]}}
                    for i, c in enumerate(calls)]}, "tool_calls")
            else:
                if not streamed[0]:
                    for i in range(0, len(result), 60):
                        chunk({"content": result[i:i + 60]})
                chunk({}, "stop")
        self.sse("[DONE]")


    # ----- OpenAI Responses (Codex) -----
    def openai_responses(self, data):
        model = data.get("model") or "muse"
        system = data.get("instructions") or ""
        msgs = []
        inp = data.get("input", "")
        if isinstance(inp, str):
            msgs.append(("user", inp))
        elif isinstance(inp, list):
            for item in inp:
                if not isinstance(item, dict):
                    continue
                t = item.get("type", "message")
                if t == "message":
                    role = item.get("role", "user")
                    text = flatten(item.get("content"))
                    if role in ("system", "developer"):
                        system += ("\n" if system else "") + text
                    else:
                        msgs.append((role, text))
                elif t == "function_call":
                    msgs.append(("assistant",
                                 f"[tool call: {item.get('name')}({item.get('arguments', '')})]"))
                elif t == "function_call_output":
                    msgs.append(("tool", "[tool result] " + flatten(item.get("output"))))
                elif t == "reasoning":
                    continue
                else:
                    msgs.append(("user", flatten(item.get("content")) or json.dumps(item)[:2000]))
        tools = None
        if data.get("tools"):
            tools = [{"name": t.get("name") or t.get("function", {}).get("name"),
                      "description": t.get("description") or t.get("function", {}).get("description", ""),
                      "parameters": t.get("parameters") or t.get("function", {}).get("parameters", {})}
                     for t in data["tools"] if isinstance(t, dict)]
        prompt = build_prompt(system, msgs, tools, data.get("tool_choice"))
        rid = "resp_" + uuid.uuid4().hex[:24]
        mid = "msg_" + uuid.uuid4().hex[:24]

        def output_items(result):
            calls = parse_tool_calls(result)
            if calls:
                return [{"id": "fc_" + uuid.uuid4().hex[:24], "type": "function_call",
                         "call_id": "call_" + uuid.uuid4().hex[:20], "name": c["name"],
                         "arguments": c["arguments"], "status": "completed"} for c in calls]
            return [{"id": mid, "type": "message", "status": "completed", "role": "assistant",
                     "content": [{"type": "output_text", "text": result, "annotations": []}]}]

        def response_obj(result, status="completed"):
            return {"id": rid, "object": "response", "created_at": now(), "model": model,
                    "status": status, "output": output_items(result) if result is not None else [],
                    "usage": {"input_tokens": est_tokens(prompt),
                              "output_tokens": est_tokens(result or ""),
                              "total_tokens": est_tokens(prompt) + est_tokens(result or "")}}

        if not data.get("stream"):
            self.send_json(200, response_obj(ask_model(model, prompt, system, msgs, tools)))
            return

        self.sse_open()
        seq = [0]
        def ev(name, obj):
            seq[0] += 1
            obj = {"type": name, "sequence_number": seq[0], **obj}
            self.sse(obj, event=name)
        ev("response.created", {"response": response_obj(None, "in_progress")})
        ev("response.in_progress", {"response": response_obj(None, "in_progress")})
        rsid = "rs_" + uuid.uuid4().hex[:24]
        progress_text = ["Muse kaam kar raha hai..."]
        ev("response.output_item.added", {"output_index": 0, "item": {
            "id": rsid, "type": "reasoning", "summary": []}})
        ev("response.reasoning_summary_part.added", {
            "item_id": rsid, "output_index": 0, "summary_index": 0,
            "part": {"type": "summary_text", "text": ""}})
        ev("response.reasoning_summary_text.delta", {
            "item_id": rsid, "output_index": 0, "summary_index": 0,
            "delta": progress_text[0]})
        def on_progress(note):
            progress_text.append(note)
            ev("response.reasoning_summary_text.delta", {
                "item_id": rsid, "output_index": 0, "summary_index": 0,
                "delta": "\n" + note})
        streamed = [False]
        def on_delta(text):
            if not streamed[0]:
                streamed[0] = True
                ev("response.output_item.added", {"output_index": 1, "item": {
                    "id": mid, "type": "message", "status": "in_progress",
                    "role": "assistant", "content": []}})
                ev("response.content_part.added", {
                    "item_id": mid, "output_index": 1, "content_index": 0,
                    "part": {"type": "output_text", "text": "", "annotations": []}})
            ev("response.output_text.delta", {
                "item_id": mid, "output_index": 1, "content_index": 0,
                "delta": text})
        th, box = run_async(prompt, model, system, msgs, tools)
        self.wait_with_heartbeat(
            th, lambda: self.wfile.write(b": keep-alive\n\n") or self.wfile.flush(),
            box, on_progress, on_delta)
        summary = "\n".join(progress_text)
        ev("response.reasoning_summary_text.done", {
            "item_id": rsid, "output_index": 0, "summary_index": 0, "text": summary})
        ev("response.reasoning_summary_part.done", {
            "item_id": rsid, "output_index": 0, "summary_index": 0,
            "part": {"type": "summary_text", "text": summary}})
        ev("response.output_item.done", {"output_index": 0, "item": {
            "id": rsid, "type": "reasoning",
            "summary": [{"type": "summary_text", "text": summary}]}})
        result = box.get("result", f"[gateway error] {box.get('error', 'unknown')}")
        for item in output_items(result):
            if not (streamed[0] and item["type"] == "message"):
                ev("response.output_item.added", {"output_index": 1, "item": item})
            if item["type"] == "message":
                if not streamed[0]:
                    ev("response.content_part.added",
                       {"item_id": item["id"], "output_index": 1, "content_index": 0,
                        "part": {"type": "output_text", "text": "", "annotations": []}})
                for i in range(0, len(result), 60) if not streamed[0] else []:
                    ev("response.output_text.delta",
                       {"item_id": item["id"], "output_index": 1, "content_index": 0,
                        "delta": result[i:i + 60]})
                ev("response.output_text.done",
                   {"item_id": item["id"], "output_index": 1, "content_index": 0, "text": result})
                ev("response.content_part.done",
                   {"item_id": item["id"], "output_index": 1, "content_index": 0,
                    "part": {"type": "output_text", "text": result, "annotations": []}})
            else:
                ev("response.function_call_arguments.delta",
                   {"item_id": item["id"], "output_index": 1, "delta": item["arguments"]})
                ev("response.function_call_arguments.done",
                   {"item_id": item["id"], "output_index": 1, "arguments": item["arguments"]})
            ev("response.output_item.done", {"output_index": 1, "item": item})
        ev("response.completed", {"response": response_obj(result)})

    # ----- Anthropic Messages (Claude Code) -----
    def messages(self, data):
        model = data.get("model") or "muse"
        system = flatten(data.get("system"))
        msgs = [(m.get("role", "user"), flatten(m.get("content")))
                for m in data.get("messages", [])]
        tools = None
        if data.get("tools"):
            tools = [{"name": t.get("name"), "description": t.get("description", ""),
                      "parameters": t.get("input_schema", {})}
                     for t in data["tools"] if isinstance(t, dict)]
        prompt = build_prompt(system, msgs, tools, data.get("tool_choice"))
        mid = "msg_" + uuid.uuid4().hex[:24]

        def content_blocks(result):
            calls = parse_tool_calls(result)
            if calls:
                blocks = []
                for c in calls:
                    try:
                        args = json.loads(c["arguments"])
                    except Exception:
                        args = {"raw": c["arguments"]}
                    blocks.append({"type": "tool_use", "id": "toolu_" + uuid.uuid4().hex[:20],
                                   "name": c["name"], "input": args})
                return blocks, "tool_use"
            return [{"type": "text", "text": result}], "end_turn"

        if not data.get("stream"):
            result = ask_model(model, prompt, system, msgs, tools)
            blocks, stop = content_blocks(result)
            self.send_json(200, {
                "id": mid, "type": "message", "role": "assistant", "model": model,
                "content": blocks, "stop_reason": stop, "stop_sequence": None,
                "usage": {"input_tokens": est_tokens(prompt),
                          "output_tokens": est_tokens(result)}})
            return

        self.sse_open()
        self.sse({"type": "message_start", "message": {
            "id": mid, "type": "message", "role": "assistant", "model": model,
            "content": [], "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": est_tokens(prompt), "output_tokens": 0}}},
            event="message_start")
        self.sse({"type": "content_block_start", "index": 0,
                  "content_block": {"type": "thinking", "thinking": ""}},
                 event="content_block_start")
        def thinking(text):
            self.sse({"type": "content_block_delta", "index": 0,
                      "delta": {"type": "thinking_delta", "thinking": text}},
                     event="content_block_delta")
        streamed = [False]
        def on_delta(text):
            if not streamed[0]:
                streamed[0] = True
                self.sse({"type": "content_block_stop", "index": 0},
                         event="content_block_stop")
                self.sse({"type": "content_block_start", "index": 1,
                          "content_block": {"type": "text", "text": ""}},
                         event="content_block_start")
            self.sse({"type": "content_block_delta", "index": 1,
                      "delta": {"type": "text_delta", "text": text}},
                     event="content_block_delta")
        th, box = run_async(prompt, model, system, msgs, tools)
        self.wait_with_heartbeat(
            th, lambda: self.sse({"type": "ping"}, event="ping"),
            box, lambda note: thinking("\n" + note), on_delta)
        if not streamed[0]:
            self.sse({"type": "content_block_stop", "index": 0},
                     event="content_block_stop")
        result = box.get("result", f"[gateway error] {box.get('error', 'unknown')}")
        blocks, stop = content_blocks(result)
        for i, block in enumerate(blocks, start=1):
            if block["type"] == "text":
                if not streamed[0]:
                    self.sse({"type": "content_block_start", "index": i,
                              "content_block": {"type": "text", "text": ""}},
                             event="content_block_start")
                for j in range(0, len(result), 60) if not streamed[0] else []:
                    self.sse({"type": "content_block_delta", "index": i,
                              "delta": {"type": "text_delta", "text": result[j:j + 60]}},
                             event="content_block_delta")
            else:
                self.sse({"type": "content_block_start", "index": i,
                          "content_block": {"type": "tool_use", "id": block["id"],
                                            "name": block["name"], "input": {}}},
                         event="content_block_start")
                self.sse({"type": "content_block_delta", "index": i,
                          "delta": {"type": "input_json_delta",
                                    "partial_json": json.dumps(block["input"])}},
                         event="content_block_delta")
            self.sse({"type": "content_block_stop", "index": i}, event="content_block_stop")
        self.sse({"type": "message_delta",
                  "delta": {"stop_reason": stop, "stop_sequence": None},
                  "usage": {"output_tokens": est_tokens(result)}}, event="message_delta")
        self.sse({"type": "message_stop"}, event="message_stop")


if __name__ == "__main__":
    print(f"MuseLink gateway on http://localhost:{PORT}")
    print(f"Backend Muse API: {MUSE_BASE}")
    print("Endpoints: /v1/chat/completions  /v1/responses  /v1/messages  /v1/models")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
