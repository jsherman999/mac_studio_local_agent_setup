#!/usr/bin/env python3
"""Compare two OpenAI-compatible local servers on the same model. Stdlib only.

usage: bench.py NAME BASE_URL MODEL OUT.json [test ...]
tests: probe cold warm interleave concurrency
"""
import glob
import json
import os
import sys
import sysconfig
import threading
import time
import urllib.request
import uuid

NAME, BASE, MODEL, OUT = sys.argv[1:5]
TESTS = sys.argv[5:] or ["cold", "warm", "interleave", "concurrency"]
CHARS_PER_TOK = 3.6  # rough, for sizing only; real counts come from usage

# Corpus: Python stdlib sources, deterministic order, so both servers see identical text.
_files = sorted(glob.glob(os.path.join(sysconfig.get_paths()["stdlib"], "*.py")))
_corpus = ""
for f in _files:
    try:
        _corpus += "\n# ==== file: %s ====\n" % os.path.basename(f) + open(f, encoding="utf-8").read()
    except Exception:
        pass
    if len(_corpus) > 3_000_000:
        break


def ctx(tokens, offset):
    """A slice of the corpus of about `tokens` tokens starting at a distinct offset."""
    n = int(tokens * CHARS_PER_TOK)
    start = (offset * 400_000) % (len(_corpus) - n)
    return _corpus[start:start + n]


def chat(messages, max_tokens=200):
    body = {
        "model": MODEL, "messages": messages, "max_tokens": max_tokens, "temperature": 0,
        "stream": True, "stream_options": {"include_usage": True},
    }
    req = urllib.request.Request(BASE + "/chat/completions", json.dumps(body).encode(),
                                 {"content-type": "application/json", "authorization": "Bearer local"})
    t0 = time.perf_counter()
    t_first = None
    text, reasoning, usage, chunks = "", "", None, 0
    try:
        with urllib.request.urlopen(req, timeout=1800) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    ev = json.loads(data)
                except ValueError:
                    continue
                if ev.get("usage"):
                    usage = ev["usage"]
                for ch in ev.get("choices") or []:
                    d = ch.get("delta") or {}
                    c = d.get("content") or ""
                    rs = d.get("reasoning_content") or d.get("reasoning") or ""
                    if c or rs:
                        if t_first is None:
                            t_first = time.perf_counter()
                        chunks += 1
                        text += c
                        reasoning += rs
    except Exception as e:  # report, do not hide
        return {"error": repr(e)[:300], "total_s": round(time.perf_counter() - t0, 3)}
    t1 = time.perf_counter()
    u = usage or {}
    ct = u.get("completion_tokens") or chunks
    pt = u.get("prompt_tokens")
    ttft = (t_first - t0) if t_first else None
    gen_s = (t1 - t_first) if t_first else None
    return {
        "prompt_tokens": pt, "completion_tokens": ct, "usage_reported": usage is not None,
        "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
        "ttft_s": round(ttft, 3) if ttft else None, "total_s": round(t1 - t0, 3),
        "gen_tps": round((ct - 1) / gen_s, 1) if gen_s and ct and ct > 1 and gen_s > 0 else None,
        "prompt_tps": round(pt / ttft, 0) if pt and ttft else None,
        "reasoning_chars": len(reasoning), "text": text,
    }


def strip(r):
    r = dict(r)
    r["text_head"] = (r.pop("text", "") or "")[:80]
    return r


results = {"name": NAME, "base": BASE, "model": MODEL, "tests": {}}


def save():
    json.dump(results, open(OUT, "w"), indent=1)


def log(*a):
    print(*a, flush=True)


QUESTION = "List the five most important functions or classes defined in the code above, with one sentence each."

if "probe" in TESTS:
    r = chat([{"role": "user", "content": "Name three prime numbers, then explain primes in 3 sentences."}], 80)
    log("probe", json.dumps(r))
    results["tests"]["probe"] = r
    save()

if "cold" in TESTS:
    # Unique nonce first so no server can reuse a cached prefix.
    out = []
    for size in (2000, 8000, 32000):
        for rep in range(2):
            nonce = uuid.uuid4().hex
            msgs = [{"role": "system", "content": "Session %s. You are a code analyst.\n\n%s" % (nonce, ctx(size, rep + size))},
                    {"role": "user", "content": QUESTION}]
            r = strip(chat(msgs, 200))
            r.update(size=size, rep=rep)
            out.append(r)
            log("cold", json.dumps(r))
    results["tests"]["cold"] = out
    save()

if "warm" in TESTS:
    # One agent-style session: long fixed prefix, the conversation grows by a turn each time.
    out = []
    nonce = uuid.uuid4().hex
    msgs = [{"role": "system", "content": "Session %s. You are a code analyst.\n\n%s" % (nonce, ctx(32000, 7))},
            {"role": "user", "content": QUESTION}]
    followups = ["Which of those would you refactor first, and why?", "Name one likely bug class in that code.",
                 "Suggest two unit tests for it.", "Summarize this conversation in two sentences."]
    for turn in range(5):
        r = chat(msgs, 150)
        txt = r.get("text") or "(no answer)"
        r = strip(r)
        r.update(turn=turn)
        out.append(r)
        log("warm", json.dumps(r))
        if turn < 4:
            msgs = msgs + [{"role": "assistant", "content": txt}, {"role": "user", "content": followups[turn]}]
    results["tests"]["warm"] = out
    save()

if "interleave" in TESTS:
    # Three sessions with different 16k prefixes taking turns, as parallel subagents do.
    out = []
    sess = []
    for s in range(3):
        nonce = uuid.uuid4().hex
        sess.append([{"role": "system", "content": "Session %s. You are a code analyst.\n\n%s" % (nonce, ctx(16000, 20 + s))},
                     {"role": "user", "content": QUESTION}])
    for turn in range(3):
        for s in range(3):
            r = chat(sess[s], 120)
            txt = r.get("text") or "(no answer)"
            r = strip(r)
            r.update(session=s, turn=turn)
            out.append(r)
            log("interleave", json.dumps(r))
            sess[s] = sess[s] + [{"role": "assistant", "content": txt},
                                 {"role": "user", "content": "Go deeper on item %d." % (turn + 1)}]
    results["tests"]["interleave"] = out
    save()

if "concurrency" in TESTS:
    out = []
    for n in (1, 2, 4, 8):
        res = [None] * n

        def work(i):
            nonce = uuid.uuid4().hex
            msgs = [{"role": "system", "content": "Session %s. You are a code analyst.\n\n%s" % (nonce, ctx(1000, 40 + i))},
                    {"role": "user", "content": "Explain in detail, at length, what the code above does."}]
            res[i] = strip(chat(msgs, 300))

        t0 = time.perf_counter()
        ths = [threading.Thread(target=work, args=(i,)) for i in range(n)]
        [t.start() for t in ths]
        [t.join() for t in ths]
        wall = time.perf_counter() - t0
        toks = sum((r.get("completion_tokens") or 0) for r in res)
        errs = [r["error"] for r in res if r.get("error")]
        row = {"n": n, "wall_s": round(wall, 2), "completion_tokens": toks,
               "agg_tps": round(toks / wall, 1), "errors": errs,
               "max_ttft_s": max((r.get("ttft_s") or 0) for r in res),
               "per_req_gen_tps": [r.get("gen_tps") for r in res]}
        out.append(row)
        log("concurrency", json.dumps(row))
    results["tests"]["concurrency"] = out
    save()

if "many" in TESTS:
    # Eight sessions with different 8k prefixes taking turns: does the cache hold them all?
    out = []
    sess = []
    for s in range(8):
        nonce = uuid.uuid4().hex
        sess.append([{"role": "system", "content": "Session %s. You are a code analyst.\n\n%s" % (nonce, ctx(8000, 60 + s))},
                     {"role": "user", "content": QUESTION}])
    for turn in range(2):
        for s in range(8):
            r = chat(sess[s], 60)
            txt = r.get("text") or "(no answer)"
            r = strip(r)
            r.update(session=s, turn=turn)
            out.append(r)
            log("many", json.dumps(r))
            sess[s] = sess[s] + [{"role": "assistant", "content": txt}, {"role": "user", "content": "Go deeper on item 1."}]
    results["tests"]["many"] = out
    save()

if "shared" in TESTS:
    # New sessions that share one 16k prefix (same system prompt and tools) but ask different things.
    out = []
    nonce = uuid.uuid4().hex
    system = {"role": "system", "content": "Session %s. You are a code analyst.\n\n%s" % (nonce, ctx(16000, 90))}
    for i, q in enumerate([QUESTION, "Which module above has the most complex control flow?",
                           "List every exception class defined above.", "What does the first file above do?"]):
        r = strip(chat([system, {"role": "user", "content": q}], 60))
        r.update(req=i)
        out.append(r)
        log("shared", json.dumps(r))
    results["tests"]["shared"] = out
    save()

if "longconc" in TESTS:
    # What local_summarize_files does: several cold ~10k-token chunks at once.
    out = []
    for n in (1, 2, 4):
        res = [None] * n

        def work2(i, n=n):
            nonce = uuid.uuid4().hex
            msgs = [{"role": "system", "content": "Session %s. You are a code analyst.\n\n%s" % (nonce, ctx(10000, 100 + 10 * n + i))},
                    {"role": "user", "content": "Summarize the code above in detail."}]
            res[i] = strip(chat(msgs, 300))

        t0 = time.perf_counter()
        ths = [threading.Thread(target=work2, args=(i,)) for i in range(n)]
        [t.start() for t in ths]
        [t.join() for t in ths]
        wall = time.perf_counter() - t0
        ptoks = sum((r.get("prompt_tokens") or 0) for r in res)
        toks = sum((r.get("completion_tokens") or 0) for r in res)
        row = {"n": n, "wall_s": round(wall, 2), "prompt_tokens": ptoks, "completion_tokens": toks,
               "chunks_per_min": round(n / wall * 60, 2), "errors": [r["error"] for r in res if r.get("error")],
               "ttft_s": [r.get("ttft_s") for r in res]}
        out.append(row)
        log("longconc", json.dumps(row))
    results["tests"]["longconc"] = out
    save()

if "persist" in TESTS:
    # Fixed session id: run once, restart the server, run again to see if the cache survived.
    msgs = [{"role": "system", "content": "Session persist-%s. You are a code analyst.\n\n%s" % (os.environ.get("PERSIST_ID", "0"), ctx(32000, 130))},
            {"role": "user", "content": QUESTION}]
    r = strip(chat(msgs, 60))
    log("persist", json.dumps(r))
    results["tests"].setdefault("persist", []).append(r)
    save()
