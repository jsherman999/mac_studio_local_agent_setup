#!/usr/bin/env python3
"""OpenAI-style chat endpoint in front of the erisinky Metal engine for Inkling 2 Mini.

The engine (https://github.com/Eriskii/erisinky, GPL-3.0-or-later, built by scripts/15-inkling.sh)
is a command-line program with no API. This wrapper starts one `inkling run --raw` process per
request, writes the prompt in the model's own chat format (the template stored in its GGUF) and
turns the output back into a chat completion, so the MCP server can use it as the fast model:

    LOCAL_MODEL_FAST=inkling-2-mini-metal
    LOCAL_LLM_BASE_URL_FAST=http://127.0.0.1:8766/v1

One process per request costs about 0.4 s while macOS still has the weights in its file cache
(about 5 s after they were evicted), and holds no memory between requests. Requests run one at a
time: the engine wants the GPU to itself. Standard library only, Python 3.9+.

Tool calling: `tools` are declared to the model in its native format and its tool invocations come
back as OpenAI `tool_calls` (several per turn are possible). Assistant `tool_calls` and `tool`
result messages in the history are rendered natively, so a multi-step agent loop works. Each call
is checked against the declared tools (known name, JSON object arguments, required arguments
present, basic types); a turn that fails the check is shown its errors and regenerated, up to
INKLING_TOOL_RETRIES times. Output is not grammar-constrained, so `tool_choice` "required" or a
named function is an instruction to the model, not a guarantee.

Reasoning between tool calls: clients send an assistant turn back with its tool calls but without
the reasoning that led to them. Inkling was seen to loop on one call when its history lacked that
reasoning, so the server remembers the reasoning of each turn that made tool calls (by call id, in
memory, the last INKLING_REASONING_CACHE turns) and writes it back into the history.

Not supported: incremental streaming (stream=true sends the finished answer as one chunk), images.

Settings (environment):
  INKLING_BIN           engine binary                    (~/.local/share/local-agent/inkling/bin/inkling)
  INKLING_GGUF          weights; empty = engine default  (LM Studio's Inkling-2-Mini-Q4_K_M.gguf)
  INKLING_HOST/PORT     listen address                   (127.0.0.1 / 8766)
  INKLING_MODEL_ID      id reported by /v1/models        (inkling-2-mini-metal)
  INKLING_CTX           context length in tokens         (131072)
  INKLING_EFFORT        reasoning effort when a request names none: none|minimal|low|medium|high (low)
  INKLING_TIMEOUT       seconds before a run is killed   (900)
  INKLING_TOOL_RETRIES  regenerations after an invalid tool call (1)
  INKLING_REASONING_CACHE  tool-calling turns whose reasoning is remembered; 0 = off (2000)
  INKLING_TOOL_SYSTEM   extra system text sent only with requests that declare tools (empty)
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
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BIN = os.path.expanduser(os.environ.get("INKLING_BIN") or "~/.local/share/local-agent/inkling/bin/inkling")
GGUF = os.path.expanduser(os.environ.get("INKLING_GGUF") or "")
HOST = os.environ.get("INKLING_HOST") or "127.0.0.1"
PORT = int(os.environ.get("INKLING_PORT") or 8766)
MODEL_ID = os.environ.get("INKLING_MODEL_ID") or "inkling-2-mini-metal"
CTX = int(os.environ.get("INKLING_CTX") or 131072)
EFFORT = os.environ.get("INKLING_EFFORT") or "low"
TIMEOUT = float(os.environ.get("INKLING_TIMEOUT") or 900)
TOOL_RETRIES = int(os.environ.get("INKLING_TOOL_RETRIES") or 1)
TOOL_SYSTEM = os.environ.get("INKLING_TOOL_SYSTEM") or ""
REASONING_CACHE = int(os.environ.get("INKLING_REASONING_CACHE") or 2000)

EFFORTS = {"none": 0.0, "minimal": 0.1, "low": 0.2, "medium": 0.7, "high": 0.9, "xhigh": 0.99, "max": 0.99}
MAX_BODY = 64 * 1024 * 1024
_STATS = re.compile(r"prompt (\d+) tok @ ([\d.]+) tok/s \| generated (\d+) tok @ ([\d.]+) tok/s")
# The engine turns any literal <|name|> in the prompt into a control token. Text from callers
# (documents, tool results) must not be able to open or close messages, so such strings get a
# zero-width space after the "<".
_SPECIAL = re.compile(r"<(?=\|[^<>|\s]{1,64}\|>)")
_CONTROL = re.compile(r"<\|[^<>|\s]{1,64}\|>")
_NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_JSON_TYPES = {"string": str, "boolean": bool, "object": dict, "array": list}
END, EOS, MODEL = "<|end_message|>", "<|content_model_end_sampling|>", "<|message_model|>"
_GPU = threading.Lock()
_reasoning: dict[str, str] = {}  # first tool-call id of a turn -> that turn's reasoning, oldest first
_reasoning_lock = threading.Lock()
_started = int(time.time())


class BadRequest(Exception):
    def __init__(self, message: str, code: str = "invalid_request_error", status: int = 400):
        super().__init__(message)
        self.code, self.status = code, status


def _safe(text: str) -> str:
    return _SPECIAL.sub("<\u200b", text)


def _parts(content) -> list[str]:
    """Message content as text parts. OpenAI allows a string or a list of typed parts."""
    if content is None:
        return []
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        parts = []
        for p in content:
            if isinstance(p, str):
                parts.append(p)
            elif isinstance(p, dict) and p.get("type") in ("text", "input_text"):
                parts.append(str(p.get("text") or ""))
            elif isinstance(p, dict):
                raise BadRequest(f"Content part of type '{p.get('type')}' is not supported; text only.")
        return parts
    raise BadRequest("Message content must be a string or a list of text parts.")


def _compact(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def tool_specs(body: dict) -> tuple[list[dict], str]:
    """(declared tools, instruction that follows from tool_choice)."""
    tools = body.get("tools")
    if not tools and body.get("functions"):  # the older OpenAI field
        tools = [{"type": "function", "function": f} for f in body["functions"]]
    choice = body.get("tool_choice") or "auto"
    if not tools or choice == "none":
        return [], ""
    if not isinstance(tools, list):
        raise BadRequest("'tools' must be a list.")
    specs = []
    for t in tools:
        fn = t.get("function", t) if isinstance(t, dict) else None
        if not isinstance(fn, dict) or not isinstance(fn.get("name"), str) or not _NAME.match(fn["name"]):
            raise BadRequest("Each tool needs a function name of letters, digits, '_', '.' or '-' (at most 64).")
        params = fn.get("parameters") or {}
        if not isinstance(params, dict):
            raise BadRequest(f"The parameters of tool '{fn['name']}' must be a JSON schema object.")
        specs.append({"description": str(fn.get("description") or ""), "name": fn["name"],
                      "parameters": params, "type": "function"})
    names = [s["name"] for s in specs]
    if choice == "auto":
        return specs, ""
    if choice == "required":
        return specs, "You must answer this turn with at least one tool call, not with text."
    wanted = (choice.get("function") or {}).get("name") if isinstance(choice, dict) else None
    if wanted not in names:
        raise BadRequest("'tool_choice' must be \"auto\", \"none\", \"required\" or name one of the declared tools.")
    return specs, f"You must answer this turn with a call to the tool {wanted}, not with text."


def effort_text(body: dict) -> str:
    effort = body.get("reasoning_effort")
    if effort is None or effort == "":
        effort = EFFORT
    if isinstance(effort, str) and effort.strip() in EFFORTS:
        num = EFFORTS[effort.strip()]
    elif isinstance(effort, (int, float)) and not isinstance(effort, bool) and 0 <= effort <= 0.99:
        num = float(effort)
    else:
        raise BadRequest(f"'reasoning_effort' must be one of {sorted(EFFORTS)} or a number from 0 to 0.99.")
    return "0" if num == 0 else repr(num)


def _call_args(tc) -> tuple[str, dict]:
    fn = tc.get("function") if isinstance(tc, dict) else None
    if not isinstance(fn, dict) or not isinstance(fn.get("name"), str) or not _NAME.match(fn["name"]):
        raise BadRequest("An assistant tool call needs a function name.")
    args = fn.get("arguments") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            raise BadRequest(f"The arguments of the earlier call to '{fn['name']}' are not valid JSON.") from None
    if not isinstance(args, dict):
        raise BadRequest(f"The arguments of the earlier call to '{fn['name']}' must be a JSON object.")
    return fn["name"], args


def render_prompt(body: dict) -> tuple[str, list[dict]]:
    """The conversation in Inkling's chat format, as its GGUF chat template writes it."""
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        raise BadRequest("'messages' must be a non-empty list.")
    specs, must = tool_specs(body)
    effort = (f"<|message_system|><|content_text|>{must}{END}" if must else "") \
        + f"<|message_system|><|content_text|>Thinking effort level: {effort_text(body)}{END}"
    out = [f"<|message_system|>tool_declare<|content_xml|>{_safe(_compact(specs))}{END}"] if specs else []
    if specs and TOOL_SYSTEM:
        out.append(f"<|message_system|><|content_text|>{_safe(TOOL_SYSTEM)}{END}")
    call_names, effort_done, last = {}, False, None
    for m in messages:
        if not isinstance(m, dict):
            raise BadRequest("Each message must be an object.")
        role = "system" if m.get("role") == "developer" else m.get("role")
        if role not in ("system", "user", "assistant", "tool"):
            raise BadRequest(f"Message role '{role}' is not supported.")
        if role != "system" and not effort_done:
            out.append(effort)
            effort_done = True
        last = role
        parts = [_safe(p) for p in _parts(m.get("content"))]
        if role == "assistant":
            calls = [_call_args(tc) for tc in (m.get("tool_calls") or [])]
            for tc, (name, _) in zip(m.get("tool_calls") or [], calls):
                call_names[tc.get("id")] = name
            thinking = m.get("reasoning_content")
            if not thinking and calls:
                with _reasoning_lock:
                    thinking = _reasoning.get(str((m["tool_calls"][0] or {}).get("id")))
            if isinstance(thinking, str) and thinking:
                out.append(f"{MODEL}<|content_thinking|>{_safe(thinking)}{END}")
            for p in parts:
                if p or not (calls or thinking):
                    out.append(f"{MODEL}<|content_text|>{p}{END}")
            for name, args in calls:
                out.append(f"{MODEL}{name}<|content_invoke_tool_json|>"
                           f'{{"name":{json.dumps(name)},"args":{_safe(_compact(args))}}}{END}')
            out.append(EOS)
            continue
        header = f"<|message_{role}|>"
        if role == "tool":
            name = m.get("name") or call_names.get(m.get("tool_call_id")) or ""
            header += name if isinstance(name, str) and _NAME.match(name) else ""
            parts = parts or [""]
        out.extend(f"{header}<|content_text|>{p}{END}" for p in parts)
    if last not in ("user", "tool"):
        raise BadRequest("The last message must be from the user or a tool result.")
    return "".join(out), specs


def build_command(body: dict, prompt_file: str) -> tuple[list[str], int]:
    n = body.get("max_completion_tokens") or body.get("max_tokens") or 2048
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise BadRequest("'max_tokens' must be a positive integer.")
    cmd = [BIN, "run", "--raw", "-f", prompt_file, "-n", str(n), "-c", str(CTX)]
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
    return cmd, n


def check_call(name: str, args, specs: list[dict]) -> str:
    """Why a tool call cannot be used, or '' when it matches a declared tool."""
    spec = next((s for s in specs if s["name"] == name), None)
    if spec is None:
        return f"there is no tool named '{name}'. The tools are: {', '.join(s['name'] for s in specs)}."
    if not isinstance(args, dict):
        return "the arguments were not a valid JSON object."
    props = spec["parameters"].get("properties")
    props = props if isinstance(props, dict) else {}
    missing = [k for k in spec["parameters"].get("required") or [] if k not in args]
    if missing:
        return f"required argument(s) missing: {', '.join(map(str, missing))}."
    if props and spec["parameters"].get("additionalProperties") is False:
        extra = [k for k in args if k not in props]
        if extra:
            return f"unknown argument(s): {', '.join(extra)}. Allowed: {', '.join(props)}."
    for key, value in args.items():
        want = props.get(key, {}).get("type") if isinstance(props.get(key), dict) else None
        ok = True
        if want in _JSON_TYPES:
            ok = isinstance(value, _JSON_TYPES[want])
        elif want == "integer":
            ok = isinstance(value, int) and not isinstance(value, bool)
        elif want == "number":
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        if not ok:
            return f"argument '{key}' must be of type {want}."
    return ""


def parse_output(raw: str, specs: list[dict]) -> dict:
    """Split raw model output into text, reasoning and tool calls."""
    text, thinking, calls = [], [], []
    for seg in raw.split(EOS)[0].split(MODEL):
        closed = END in seg
        seg = seg.split(END)[0]
        if seg.startswith("<|content_thinking|>"):
            thinking.append(seg[len("<|content_thinking|>"):])
        elif seg.startswith("<|content_text|>"):
            text.append(seg[len("<|content_text|>"):])
        elif "<|content_invoke_tool_json|>" in seg:
            header, _, payload = seg.partition("<|content_invoke_tool_json|>")
            try:
                obj = json.loads(payload)
            except ValueError:
                obj = None
            obj = obj if isinstance(obj, dict) else {}
            name = obj.get("name") if isinstance(obj.get("name"), str) else header.strip()
            args = obj.get("args", obj.get("arguments")) if obj else None
            if not specs:  # nothing was declared: hand the attempt back as text
                text.append(payload)
                continue
            calls.append({"name": name, "args": args, "closed": closed,
                          "error": check_call(name, args, specs) if closed else "the output was cut off."})
        elif seg.strip():
            text.append(_CONTROL.sub("", seg))
    return {"text": "\n".join(t.strip() for t in text if t.strip()),
            "thinking": "\n".join(t.strip() for t in thinking if t.strip()), "calls": calls}


def run_engine(prompt: str, body: dict) -> tuple[str, dict]:
    fd, path = tempfile.mkstemp(prefix="inkling-prompt-", suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(prompt)
        cmd, n = build_command(body, path)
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
    m = _STATS.search(err)
    return r.stdout.decode("utf-8", "replace"), {
        "prompt": int(m.group(1)) if m else 0, "gen": int(m.group(3)) if m else 0, "limit": n,
        "queued_s": started - queued, "run_s": ended - started,
        "prefill_tok_s": float(m.group(2)) if m else None, "decode_tok_s": float(m.group(4)) if m else None}


def complete(body: dict) -> dict:
    prompt, specs = render_prompt(body)
    gen = queued = run = 0.0
    retries, problems = 0, []
    while True:
        raw, st = run_engine(prompt, body)
        gen, queued, run = gen + st["gen"], queued + st["queued_s"], run + st["run_s"]
        out = parse_output(raw, specs)
        cut = st["gen"] >= st["limit"]
        bad = [c for c in out["calls"] if c["error"]]
        problems += [f"{c['name']}: {c['error']}" for c in bad]
        if not bad or cut or retries >= TOOL_RETRIES:
            break
        # Show the model its own turn and what was wrong with it, as tool results, and let it try again.
        retries += 1
        prompt += raw.split(EOS)[0].strip() + EOS + "".join(
            f"<|message_tool|>{c['name'] if _NAME.match(c['name'] or '') else ''}<|content_text|>"
            f"Error: this call was not run because {_safe(c['error'])} Call the tool again correctly.{END}" for c in bad)
    calls = [c for c in out["calls"] if c["closed"] and isinstance(c["args"], dict) and c["name"]]
    if body.get("parallel_tool_calls") is False:
        calls = calls[:1]
    message = {"role": "assistant", "content": out["text"] or (None if calls else "")}
    if out["thinking"]:
        message["reasoning_content"] = out["thinking"]
    if calls:
        message["tool_calls"] = [{"id": "call_" + uuid.uuid4().hex[:12], "type": "function",
                                  "function": {"name": c["name"], "arguments": _compact(c["args"])}} for c in calls]
        if out["thinking"] and REASONING_CACHE > 0:
            with _reasoning_lock:
                _reasoning[message["tool_calls"][0]["id"]] = out["thinking"]
                while len(_reasoning) > REASONING_CACHE:
                    del _reasoning[next(iter(_reasoning))]
    return {
        "id": f"chatcmpl-inkling-{int(time.time() * 1000)}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": MODEL_ID,
        "choices": [{"index": 0, "message": message,
                     "finish_reason": "tool_calls" if calls else "length" if cut else "stop"}],
        # completion_tokens includes the reasoning, as the engine counts it against max_tokens
        "usage": {"prompt_tokens": st["prompt"], "completion_tokens": int(gen), "total_tokens": st["prompt"] + int(gen)},
        "timings": {"queued_s": round(queued, 3), "run_s": round(run, 3), "prefill_tok_s": st["prefill_tok_s"],
                    "decode_tok_s": st["decode_tok_s"], "tool_retries": retries, "tool_problems": problems[:8],
                    "invalid_tool_calls": len(out["calls"]) - len(calls)},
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
        sys.stderr.write("%s done prompt=%d gen=%d run=%.1fs queued=%.1fs finish=%s tool_retries=%d\n" % (
            time.strftime("%F %T"), result["usage"]["prompt_tokens"], result["usage"]["completion_tokens"],
            t["run_s"], t["queued_s"], result["choices"][0]["finish_reason"], t["tool_retries"]))
        for problem in t["tool_problems"]:  # tool and reason only, never the arguments
            sys.stderr.write("%s invalid tool call: %s\n" % (time.strftime("%F %T"), problem[:200]))

    def _stream(self, result: dict) -> None:
        """The finished answer as server-sent events: one content chunk, then the finish chunk."""
        base = {"id": result["id"], "object": "chat.completion.chunk", "created": result["created"], "model": MODEL_ID}
        choice = result["choices"][0]
        msg = choice["message"]
        delta = {"role": "assistant", "content": msg["content"]}
        if msg.get("reasoning_content"):
            delta["reasoning_content"] = msg["reasoning_content"]
        if msg.get("tool_calls"):
            delta["tool_calls"] = [{"index": i, **tc} for i, tc in enumerate(msg["tool_calls"])]
        events = [
            {**base, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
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
