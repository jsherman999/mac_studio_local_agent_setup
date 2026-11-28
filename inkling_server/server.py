#!/usr/bin/env python3
"""OpenAI-style chat endpoint in front of the erisinky Metal engine for Inkling 2 Mini.

The engine (https://github.com/Eriskii/erisinky, GPL-3.0-or-later, built by scripts/15-inkling.sh)
is a command-line program with no API. This wrapper starts one `inkling run` process per request
and returns its output as a chat completion, so the MCP server can use it as the fast model:

    LOCAL_MODEL_FAST=inkling-2-mini-metal
    LOCAL_LLM_BASE_URL_FAST=http://127.0.0.1:8766/v1

One process per request costs about 0.4 s while macOS still has the weights in its file cache
(about 5 s after they were evicted), and holds no memory between requests. Requests run one at a
time: the engine wants the GPU to itself. Standard library only, Python 3.9+.

Not supported: tool calling (400), incremental streaming (stream=true sends the finished answer as
one chunk), images. A conversation with several turns is sent as a plain transcript.

Settings (environment):
  INKLING_BIN        engine binary                    (~/.local/share/local-agent/inkling/bin/inkling)
  INKLING_GGUF       weights; empty = engine default  (LM Studio's Inkling-2-Mini-Q4_K_M.gguf)
  INKLING_HOST/PORT  listen address                   (127.0.0.1 / 8766)
  INKLING_MODEL_ID   id reported by /v1/models        (inkling-2-mini-metal)
  INKLING_CTX        context length in tokens         (131072)
  INKLING_EFFORT     reasoning effort when a request names none: none|minimal|low|medium|high (low)
  INKLING_TIMEOUT    seconds before a run is killed   (900)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BIN = os.path.expanduser(os.environ.get("INKLING_BIN") or "~/.local/share/local-agent/inkling/bin/inkling")
GGUF = os.path.expanduser(os.environ.get("INKLING_GGUF") or "")
HOST = os.environ.get("INKLING_HOST") or "127.0.0.1"
PORT = int(os.environ.get("INKLING_PORT") or 8766)
MODEL_ID = os.environ.get("INKLING_MODEL_ID") or "inkling-2-mini-metal"
CTX = int(os.environ.get("INKLING_CTX") or 131072)
EFFORT = os.environ.get("INKLING_EFFORT") or "low"
TIMEOUT = float(os.environ.get("INKLING_TIMEOUT") or 900)

EFFORTS = {"none", "minimal", "low", "medium", "high", "xhigh"}
MAX_BODY = 64 * 1024 * 1024
MAX_SYSTEM_ARG = 100_000  # the system prompt travels as a command-line argument
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_STATS = re.compile(r"prompt (\d+) tok @ ([\d.]+) tok/s \| generated (\d+) tok @ ([\d.]+) tok/s")
_GPU = threading.Lock()
_started = int(time.time())


class BadRequest(Exception):
    def __init__(self, message: str, code: str = "invalid_request_error", status: int = 400):
        super().__init__(message)
        self.code, self.status = code, status


def _text(content) -> str:
    """Message content as text. OpenAI allows a string or a list of typed parts."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for p in content:
            if isinstance(p, dict) and p.get("type") == "text":
                parts.append(str(p.get("text") or ""))
            elif isinstance(p, dict):
                raise BadRequest(f"Content part of type '{p.get('type')}' is not supported; text only.")
        return "\n".join(parts)
    raise BadRequest("Message content must be a string or a list of text parts.")


def build_prompt(messages) -> tuple[str, str]:
    """(system, prompt) for `inkling run`, which takes one system prompt and one user prompt."""
    if not isinstance(messages, list) or not messages:
        raise BadRequest("'messages' must be a non-empty list.")
    system, turns = [], []
    for m in messages:
        if not isinstance(m, dict):
            raise BadRequest("Each message must be an object.")
        role, text = m.get("role"), _text(m.get("content"))
        if role in ("system", "developer"):
            system.append(text)
        elif role in ("user", "assistant"):
            turns.append((role, text))
        else:
            raise BadRequest(f"Message role '{role}' is not supported (tool calling is not available).")
    if not turns or turns[-1][0] != "user":
        raise BadRequest("The last message must be from the user.")
    if len(turns) == 1:
        prompt = turns[0][1]
    else:  # no multi-turn mode in `inkling run`: hand the earlier turns over as a transcript
        lines = [f"{'User' if r == 'user' else 'Assistant'}: {t}" for r, t in turns[:-1]]
        prompt = ("Conversation so far:\n\n" + "\n\n".join(lines)
                  + "\n\nReply to the user's next message.\n\nUser: " + turns[-1][1])
    sys_text = "\n\n".join(s for s in system if s)
    if len(sys_text.encode()) > MAX_SYSTEM_ARG:
        prompt, sys_text = f"{sys_text}\n\n{prompt}", ""
    return sys_text, prompt


def build_command(body: dict, prompt_file: str, system: str) -> tuple[list[str], int]:
    if body.get("tools") or body.get("functions"):
        raise BadRequest("Tool calling is not supported by this server.", "tools_unsupported")
    n = body.get("max_completion_tokens") or body.get("max_tokens") or 2048
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise BadRequest("'max_tokens' must be a positive integer.")
    effort = body.get("reasoning_effort") or EFFORT
    if effort not in EFFORTS:
        raise BadRequest(f"'reasoning_effort' must be one of {sorted(EFFORTS)}.")
    cmd = [BIN, "run", "-f", prompt_file, "-n", str(n), "-c", str(CTX), "--hide-thinking", "--effort", effort]
    if GGUF:
        cmd += ["-m", GGUF]
    temp = body.get("temperature")
    if temp is not None:
        if isinstance(temp, bool) or not isinstance(temp, (int, float)) or not 0 <= temp <= 2:
            raise BadRequest("'temperature' must be a number from 0 to 2.")
        cmd += ["--greedy"] if temp == 0 else ["--temp", repr(float(temp))]
    top_p = body.get("top_p")
    if top_p is not None:
        if isinstance(top_p, bool) or not isinstance(top_p, (int, float)) or not 0 < top_p <= 1:
            raise BadRequest("'top_p' must be a number above 0 and at most 1.")
        cmd += ["--top-p", repr(float(top_p))]
    seed = body.get("seed")
    if seed is not None:
        if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
            raise BadRequest("'seed' must be a non-negative integer.")
        cmd += ["--seed", str(seed)]
    if system:
        cmd += ["--system", system]
    return cmd, n


def complete(body: dict) -> dict:
    system, prompt = build_prompt(body.get("messages"))
    fd, path = tempfile.mkstemp(prefix="inkling-prompt-", suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(prompt)
        cmd, n = build_command(body, path, system)
        queued = time.monotonic()
        with _GPU:
            started = time.monotonic()
            try:
                r = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
            except FileNotFoundError:
                raise BadRequest(f"Engine binary not found at {BIN}. Run scripts/15-inkling.sh.",
                                 "engine_missing", 503) from None
            except subprocess.TimeoutExpired:
                raise BadRequest(f"The engine did not finish within {TIMEOUT:.0f}s and was stopped.",
                                 "timeout", 504) from None
            ended = time.monotonic()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    err = r.stderr.decode("utf-8", "replace")
    if r.returncode != 0:
        if "context full" in err:
            raise BadRequest(f"The prompt and answer do not fit the {CTX}-token context (INKLING_CTX).",
                             "context_length_exceeded")
        tail = " | ".join(line for line in err.strip().splitlines()[-4:] if "RUST_BACKTRACE" not in line)
        raise BadRequest(f"The engine exited with status {r.returncode}: {tail[-600:]}", "engine_error", 500)
    text = _ANSI.sub("", r.stdout.decode("utf-8", "replace")).replace("(thinking…)", "", 1).strip()
    m = _STATS.search(err)
    p_tok, g_tok = (int(m.group(1)), int(m.group(3))) if m else (0, 0)
    return {
        "id": f"chatcmpl-inkling-{int(time.time() * 1000)}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": MODEL_ID,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                     "finish_reason": "length" if m and g_tok >= n else "stop"}],
        # completion_tokens includes the hidden reasoning, as the engine counts it against max_tokens
        "usage": {"prompt_tokens": p_tok, "completion_tokens": g_tok, "total_tokens": p_tok + g_tok},
        "timings": {"queued_s": round(started - queued, 3), "run_s": round(ended - started, 3),
                    "prefill_tok_s": float(m.group(2)) if m else None,
                    "decode_tok_s": float(m.group(4)) if m else None},
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "inkling-server/1"

    def log_message(self, fmt, *args):  # one line per request on stderr, no prompt text
        sys.stderr.write("%s %s\n" % (time.strftime("%F %T"), fmt % args))

    def _send(self, status: int, payload: dict) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status: int, message: str, code: str) -> None:
        self.close_connection = True  # the request body may not have been read
        self._send(status, {"error": {"message": message, "type": code, "code": code}})

    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0].rstrip("/")
        if path in ("/v1/models", "/models"):
            self._send(200, {"object": "list", "data": [
                {"id": MODEL_ID, "object": "model", "created": _started, "owned_by": "local"}]})
        elif path in ("/health", "/v1/health"):
            ok = os.access(BIN, os.X_OK)
            self._send(200 if ok else 503, {"status": "ok" if ok else "engine binary missing", "engine": BIN,
                                            "model": MODEL_ID, "context": CTX, "busy": _GPU.locked()})
        else:
            self._error(404, f"No route for GET {path}", "not_found")

    def do_POST(self):  # noqa: N802
        path = self.path.split("?")[0].rstrip("/")
        if path not in ("/v1/chat/completions", "/chat/completions"):
            self._error(404, f"No route for POST {path}", "not_found")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_BODY:
                raise BadRequest("A JSON body is required (at most 64 MiB).")
            try:
                body = json.loads(self.rfile.read(length))
            except ValueError:
                raise BadRequest("The request body is not valid JSON.") from None
            if not isinstance(body, dict):
                raise BadRequest("The request body must be a JSON object.")
            result = complete(body)
        except BadRequest as e:
            self._error(e.status, str(e), e.code)
            return
        except Exception as e:  # noqa: BLE001
            self._error(500, f"Internal error: {e!r}"[:500], "internal_error")
            return
        if body.get("stream"):
            self._stream(result)
        else:
            self._send(200, result)
        t = result["timings"]
        sys.stderr.write("%s done prompt=%d gen=%d run=%.1fs queued=%.1fs finish=%s\n" % (
            time.strftime("%F %T"), result["usage"]["prompt_tokens"], result["usage"]["completion_tokens"],
            t["run_s"], t["queued_s"], result["choices"][0]["finish_reason"]))

    def _stream(self, result: dict) -> None:
        """The finished answer as server-sent events: one content chunk, then the finish chunk."""
        base = {"id": result["id"], "object": "chat.completion.chunk", "created": result["created"], "model": MODEL_ID}
        choice = result["choices"][0]
        events = [
            {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": choice["message"]["content"]},
                                  "finish_reason": None}]},
            {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": choice["finish_reason"]}],
             "usage": result["usage"]},
        ]
        data = b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events) + b"data: [DONE]\n\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> None:
    if not os.access(BIN, os.X_OK):
        sys.stderr.write(f"warning: engine binary not found at {BIN}; requests will fail until it is built\n")
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    srv.daemon_threads = True
    sys.stderr.write(f"{time.strftime('%F %T')} inkling-server on http://{HOST}:{PORT}/v1 "
                     f"model={MODEL_ID} ctx={CTX} effort={EFFORT} engine={BIN}\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
