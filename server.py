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
"""
import json, os, threading, time, urllib.request, urllib.error, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

PORT = int(os.environ.get("PORT", "8787"))
GATEWAY_KEY = os.environ.get("GATEWAY_API_KEY", "muse-local-key")
MUSE_BASE = os.environ.get("MUSE_API_BASE", "https://vidpulse-muse-api.onrender.com").rstrip("/")
WAIT_TIMEOUT = int(os.environ.get("WAIT_TIMEOUT", "900"))
POLL_SECS = 1  # speed mode: check task result every second
MODELS = ["muse", "muse-api", "claude-muse", "gpt-muse"]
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
            json.dumps(tools)[:30000],
        ]
        if tool_choice:
            lines.append("tool_choice: " + json.dumps(tool_choice))
    if system:
        lines += ["", "SYSTEM:", system]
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
    try:
        obj = json.loads(text)
    except Exception:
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


def run_async(prompt):
    """Run ask_muse in a thread so streaming handlers can heartbeat."""
    box = {"progress": []}
    def work():
        try:
            box["result"] = ask_muse(prompt, box["progress"])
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

    def wait_with_heartbeat(self, th, heartbeat, box=None, on_progress=None):
        """Wait for the Muse thread, streaming progress notes live."""
        sent = 0
        last_beat = time.time()
        while th.is_alive():
            th.join(timeout=1)
            if box is not None and on_progress is not None:
                notes = box.get("progress", [])
                while sent < len(notes):
                    on_progress(notes[sent])
                    sent += 1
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
            result = ask_muse(prompt)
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
        chunk({"reasoning_content": "Muse kaam kar raha hai...\n"})
        th, box = run_async(prompt)
        self.wait_with_heartbeat(
            th, lambda: self.wfile.write(b": keep-alive\n\n") or self.wfile.flush(),
            box, lambda note: chunk({"reasoning_content": note + "\n"}))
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
            self.send_json(200, response_obj(ask_muse(prompt)))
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
        th, box = run_async(prompt)
        self.wait_with_heartbeat(
            th, lambda: self.wfile.write(b": keep-alive\n\n") or self.wfile.flush(),
            box, on_progress)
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
            ev("response.output_item.added", {"output_index": 1, "item": item})
            if item["type"] == "message":
                ev("response.content_part.added",
                   {"item_id": item["id"], "output_index": 1, "content_index": 0,
                    "part": {"type": "output_text", "text": "", "annotations": []}})
                for i in range(0, len(result), 60):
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
            result = ask_muse(prompt)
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
        thinking("Muse kaam kar raha hai...")
        th, box = run_async(prompt)
        self.wait_with_heartbeat(
            th, lambda: self.sse({"type": "ping"}, event="ping"),
            box, lambda note: thinking("\n" + note))
        self.sse({"type": "content_block_stop", "index": 0},
                 event="content_block_stop")
        result = box.get("result", f"[gateway error] {box.get('error', 'unknown')}")
        blocks, stop = content_blocks(result)
        for i, block in enumerate(blocks, start=1):
            if block["type"] == "text":
                self.sse({"type": "content_block_start", "index": i,
                          "content_block": {"type": "text", "text": ""}},
                         event="content_block_start")
                for j in range(0, len(result), 60):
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
