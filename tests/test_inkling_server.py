#!/usr/bin/env python3
"""Offline test of inkling_server/server.py against a fake engine binary. Standard library only.

    python3 tests/test_inkling_server.py
"""
import importlib.util
import json
import os
import stat
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
FAKE = TMP / "inkling"
# Echoes its arguments and the prompt file the way the real engine prints an answer and its stats.
FAKE.write_text(r'''#!/bin/bash
while [[ $# -gt 0 ]]; do
  args="$args $1"
  case "$1" in -f) file="$2" ;; -n) n="$2" ;; --system) system="$2" ;; esac
  shift
done
prompt=$(cat "$file")
case "$prompt" in
  *OVERFLOW*) echo "thread 'main' panicked at src/engine.rs:610:9:" >&2; echo "context full (2048 tokens)" >&2; exit 134 ;;
  *CRASH*)    echo "open gguf: No such file" >&2; exit 134 ;;
  *LONG*)     gen=$n ;;
  *)          gen=7 ;;
esac
printf '\033[2m(thinking\xe2\x80\xa6)\033[0m ANSWER sys=[%s] prompt=[%s] args=[%s]' "$system" "$prompt" "$args"
echo "[inkling] loaded x.gguf in 0.1s" >&2
echo "[inkling] prompt 42 tok @ 4000.0 tok/s | generated $gen tok @ 90.50 tok/s (greedy) | K/V cache 1 MiB" >&2
''')
FAKE.chmod(FAKE.stat().st_mode | stat.S_IXUSR)
os.environ.update(INKLING_BIN=str(FAKE), INKLING_CTX="4096", INKLING_EFFORT="low", INKLING_MODEL_ID="test-inkling")
os.environ.pop("INKLING_GGUF", None)

spec = importlib.util.spec_from_file_location(
    "srv", Path(__file__).resolve().parents[1] / "inkling_server" / "server.py")
srv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(srv)
srv.Handler.log_message = lambda *a, **k: None
httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{httpd.server_address[1]}"
sys.stderr = open(os.devnull, "w")  # the server's per-request log lines


def call(path, body=None, raw=False):
    req = urllib.request.Request(BASE + path, json.dumps(body).encode() if body is not None else None,
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read()
            return r.status, (data.decode() if raw else json.loads(data))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


fails = 0


def check(name, cond, detail=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"\n    {str(detail)[:800]}"))
    fails += 0 if cond else 1


def ask(content, **kw):
    return call("/v1/chat/completions", {"messages": [{"role": "user", "content": content}], **kw})


st, d = call("/v1/models")
check("models lists the configured id", st == 200 and d["data"][0]["id"] == "test-inkling", d)
st, d = call("/health")
check("health ok", st == 200 and d["status"] == "ok" and d["context"] == 4096, d)

st, d = call("/v1/chat/completions", {"messages": [{"role": "system", "content": "be brief"},
                                                   {"role": "user", "content": "hello there"}],
                                      "max_tokens": 50, "temperature": 0, "reasoning_effort": "none"})
text = d["choices"][0]["message"]["content"] if st == 200 else ""
check("answer returned without the thinking marker or colour codes",
      st == 200 and text.startswith("ANSWER") and "(thinking" not in text and "\x1b" not in text, d)
check("system and user prompt reach the engine", "sys=[be brief]" in text and "prompt=[hello there]" in text, text)
check("request settings become engine flags",
      all(f in text for f in ("-n 50", "-c 4096", "--greedy", "--effort none", "--hide-thinking")), text)
check("usage and finish reason", d["usage"] == {"prompt_tokens": 42, "completion_tokens": 7, "total_tokens": 49}
      and d["choices"][0]["finish_reason"] == "stop" and d["timings"]["decode_tok_s"] == 90.5, d)

st, d = ask("x", temperature=0.2, top_p=0.9, seed=3)
text = d["choices"][0]["message"]["content"]
check("defaults and sampling flags", all(f in text for f in ("--effort low", "--temp 0.2", "--top-p 0.9", "--seed 3", "-n 2048"))
      and "--greedy" not in text, text)
st, d = ask("LONG", max_tokens=30)
check("hitting the token limit reports finish_reason length", d["choices"][0]["finish_reason"] == "length", d)

st, d = call("/v1/chat/completions", {"messages": [
    {"role": "user", "content": "first"}, {"role": "assistant", "content": "reply"},
    {"role": "user", "content": [{"type": "text", "text": "second"}]}]})
text = d["choices"][0]["message"]["content"]
check("earlier turns are sent as a transcript", "User: first" in text and "Assistant: reply" in text
      and text.count("User: second") == 1, text)

st, raw = call("/v1/chat/completions", {"messages": [{"role": "user", "content": "x"}], "stream": True}, raw=True)
events = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith("data: {")]
check("stream sends the answer, a finish chunk and DONE", st == 200 and raw.rstrip().endswith("data: [DONE]")
      and events[0]["choices"][0]["delta"]["content"].startswith("ANSWER")
      and events[-1]["choices"][0]["finish_reason"] == "stop", raw)

st, d = ask("OVERFLOW")
check("a full context is a 400 the caller can read", st == 400 and d["error"]["code"] == "context_length_exceeded", d)
st, d = ask("CRASH")
check("an engine failure is a 500 with its last lines", st == 500 and "open gguf" in d["error"]["message"], d)
for name, body in [
    ("tools are refused", {"messages": [{"role": "user", "content": "x"}], "tools": [{"type": "function"}]}),
    ("a tool message is refused", {"messages": [{"role": "tool", "content": "x"}]}),
    ("an image part is refused", {"messages": [{"role": "user", "content": [{"type": "image_url"}]}]}),
    ("empty messages are refused", {"messages": []}),
    ("a last assistant turn is refused", {"messages": [{"role": "assistant", "content": "x"}]}),
    ("an unknown effort is refused", {"messages": [{"role": "user", "content": "x"}], "reasoning_effort": "--raw"}),
    ("a non-integer max_tokens is refused", {"messages": [{"role": "user", "content": "x"}], "max_tokens": "9; rm"}),
    ("an out-of-range temperature is refused", {"messages": [{"role": "user", "content": "x"}], "temperature": 9}),
]:
    st, d = call("/v1/chat/completions", body)
    check(name, st == 400 and "error" in d, d)
st, d = call("/v1/nope", {})
check("unknown route is a 404", st == 404, d)

srv.BIN = str(TMP / "missing")
st, d = ask("x")
check("a missing engine binary is a 503", st == 503 and d["error"]["code"] == "engine_missing", d)
st, d = call("/health")
check("health reports the missing binary", st == 503, d)

leftovers = [p for p in Path(tempfile.gettempdir()).glob("inkling-prompt-*")]
check("prompt files are removed", not leftovers, leftovers)
print("\nALL PASSED" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
