#!/usr/bin/env python3
"""Local test: mock Muse API backend + gateway, all three wire formats."""
import json, os, subprocess, threading, time, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Mock(BaseHTTPRequestHandler):
    result = "Assalam-o-Alaikum! Main Muse hoon."
    last_prompt = ""
    gets = 0

    def log_message(self, *a):
        pass

    def _j(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        if self.path.endswith("/chat/completions"):  # mock fast upstream (SSE)
            chunks = [
                {"choices": [{"delta": {"content": "Fast "}}]},
                {"choices": [{"delta": {"content": "jawab!"}}]},
            ]
            data = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
            b = data.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        Mock.last_prompt = body.get("instruction", "")
        self._j({"task": {"id": "task_mock1", "status": "pending"}})

    def do_GET(self):
        Mock.gets += 1
        if Mock.gets % 2 == 1:  # first poll: still working, with progress note
            self._j({"task": {"id": "task_mock1", "status": "pending",
                              "progress": "File parh raha hoon..."}})
        else:
            self._j({"task": {"id": "task_mock1", "status": "done", "result": Mock.result}})


def main():
    mock = ThreadingHTTPServer(("127.0.0.1", 8799), Mock)
    threading.Thread(target=mock.serve_forever, daemon=True).start()
    env = dict(os.environ, PORT="8788", GATEWAY_API_KEY="testkey",
               MUSE_API_BASE="http://127.0.0.1:8799",
               FAST_API_BASE="http://127.0.0.1:8799/v1", FAST_API_KEY="testfast",
               FAST_MODEL="mock-fast")
    gw = subprocess.Popen(["python3", "server.py"], env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    B = "http://127.0.0.1:8788"

    def req(path, body=None, key="testkey", headers=None):
        h = {"Content-Type": "application/json"}
        if key:
            h["Authorization"] = "Bearer " + key
        if headers:
            h.update(headers)
        r = urllib.request.Request(B + path,
                                   data=json.dumps(body).encode() if body is not None else None,
                                   method="POST" if body is not None else "GET", headers=h)
        try:
            resp = urllib.request.urlopen(r, timeout=30)
            return resp.status, resp.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    try:
        for _ in range(50):
            try:
                req("/health", key=None)
                break
            except Exception:
                time.sleep(0.2)
        print("models", req("/v1/models")[0], "noauth", req("/v1/models", key="wrong")[0])
        c, chat = req("/v1/chat/completions", {"model": "muse", "messages": [
            {"role": "system", "content": "short"}, {"role": "user", "content": "code likho"}]})
        print("chat", c, json.loads(chat)["choices"][0]["message"]["content"])
        c, stream = req("/v1/chat/completions", {"model": "muse", "stream": True,
                        "messages": [{"role": "user", "content": "code likho"}]})
        print("chat stream", c, "[DONE]" in stream, "progress-live:", "File parh raha hoon" in stream)
        c, resp = req("/v1/responses", {"model": "muse", "instructions": "be short", "input": "code likho"})
        print("responses", c, json.loads(resp)["output"][0]["content"][0]["text"])
        c, rstream = req("/v1/responses", {"model": "muse", "stream": True,
                         "input": [{"role": "user", "content": "code likho"}]})
        print("responses stream", c, "response.completed" in rstream, "progress-live:", "reasoning_summary_text.delta" in rstream and "File parh raha hoon" in rstream)
        c, msg = req("/v1/messages", {"model": "muse", "max_tokens": 100, "system": "short",
                     "messages": [{"role": "user", "content": "code likho"}]},
                     key=None, headers={"x-api-key": "testkey", "anthropic-version": "2023-06-01"})
        print("anthropic", c, json.loads(msg)["content"][0]["text"], json.loads(msg)["stop_reason"])
        c, mstream = req("/v1/messages", {"model": "muse", "max_tokens": 100, "stream": True,
                         "messages": [{"role": "user", "content": "code likho"}]})
        print("anthropic stream", c, "message_stop" in mstream, "progress-live:", "thinking_delta" in mstream and "File parh raha hoon" in mstream)
        Mock.result = '{"tool_calls":[{"name":"shell","arguments":{"command":"ls"}}]}'
        c, tool = req("/v1/chat/completions", {"model": "muse",
                      "tools": [{"type": "function", "function": {"name": "shell"}}],
                      "messages": [{"role": "user", "content": "files list karo"}]})
        tc = json.loads(tool)["choices"][0]
        print("toolcall", c, tc["finish_reason"], tc["message"]["tool_calls"][0]["function"])
        c, tool2 = req("/v1/responses", {"model": "muse",
                       "tools": [{"type": "function", "name": "shell"}], "input": "files list karo"})
        print("responses toolcall", c, json.loads(tool2)["output"][0]["type"],
              json.loads(tool2)["output"][0]["name"])
        print("prompt marker:", "[LLM API REQUEST]" in Mock.last_prompt)
        # fast route: true streaming from upstream
        c, fstream = req("/v1/chat/completions", {"model": "fast", "stream": True,
                          "messages": [{"role": "user", "content": "code likho"}]})
        print("fast chat stream", c, "Fast " in fstream and "jawab!" in fstream)
        c, fr = req("/v1/responses", {"model": "fast", "stream": True, "input": "code likho please"})
        print("fast responses stream", c, "response.completed" in fr and "Fast " in fr)
        c, fm = req("/v1/messages", {"model": "fast", "max_tokens": 100, "stream": True,
                    "messages": [{"role": "user", "content": "code"}]})
        print("fast anthropic stream", c, "message_stop" in fm and "Fast " in fm)
        # instant local: greeting + Codex title request (no Muse turn)
        import time as _t
        t0 = _t.time()
        c, g = req("/v1/chat/completions", {"model": "muse",
                   "messages": [{"role": "user", "content": "Hi"}]})
        print("greeting instant", c, "assalam" in g.lower(), round(_t.time() - t0, 2), "s")
        c, t = req("/v1/responses", {"model": "muse", "input":
                   "You are a helpful assistant. provide a short title for a task. prompt: Fix login bug"})
        print("title instant", c, "Fix login bug" in t)
        print("ALL TESTS DONE")
    finally:
        gw.terminate()
        mock.shutdown()


if __name__ == "__main__":
    main()
