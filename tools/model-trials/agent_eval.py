#!/usr/bin/env python3
"""Multi-step tool-use test for local models behind an OpenAI-compatible API. Stdlib only.

Every model gets the same system prompt, the same six tools and the same tasks (agent_tasks.py):
small repositories to fix or extend. A task passes when a check the model never sees succeeds
afterwards, so the score measures finished work, not how the transcript reads.

usage: agent_eval.py NAME BASE_URL MODEL OUT.json     run the tasks
       agent_eval.py --selftest                       prove every check fails before and passes after
Env: AGENT_EXTRA (JSON merged into each request, e.g. '{"reasoning_effort":"low"}'),
     AGENT_TASKS (comma-separated task names), AGENT_MAX_STEPS (20), AGENT_MAX_TOKENS (8000),
     AGENT_RUNS (1; above 1 uses temperature 0.7 and a different seed per run).

The model's code runs on this machine as the current user, inside a temporary directory. The file
tools refuse paths outside it; scripts the model writes are not confined beyond that.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from agent_tasks import TASKS  # noqa: E402

SYSTEM = ("You are a coding agent working in a small Python repository through tools. Paths are relative "
          "to the repository root. Look at what you need, make the change, and run the tests or your script "
          "to check the result. When the work is finished, reply with a one-line summary and no tool call.")
NUDGE = "Think briefly, then make the next single tool call now."
READ_LIMIT = 8000


def fn(name, desc, props, required):
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props, "required": required}}}


S = {"type": "string"}
TOOLS = [
    fn("list_files", "List every file in the repository with its size in bytes.", {}, []),
    fn("read_file", f"Read a text file. At most {READ_LIMIT} characters are returned from `offset` (default 0).",
       {"path": S, "offset": {"type": "integer"}}, ["path"]),
    fn("write_file", "Create or overwrite a file with the given content.", {"path": S, "content": S}, ["path", "content"]),
    fn("replace_in_file", "Replace one exact occurrence of `old` with `new` in a file. Fails unless `old` occurs exactly once.",
       {"path": S, "old": S, "new": S}, ["path", "old", "new"]),
    fn("run_tests", "Run the unit tests in tests/ and return the output.", {}, []),
    fn("run_python", "Run a Python script from the repository (python3 PATH ARGS...) and return its output.",
       {"path": S, "args": {"type": "array", "items": S}}, ["path"]),
]
SPEC = {t["function"]["name"]: t["function"]["parameters"] for t in TOOLS}
PY_TYPES = {"string": str, "integer": int, "array": list}


def write_files(root, files):
    for rel, text in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)


def run(cmd, cwd, timeout=60):
    env = {**os.environ, "PYTHONPATH": cwd, "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env, stdin=subprocess.DEVNULL)
        return r.returncode, (r.stdout + r.stderr)[-4000:]
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout}s"


def run_check(root, t):
    """Restore the task's own tests, then run them and the hidden check."""
    write_files(root, {k: v for k, v in t["files"].items() if k.startswith("tests/")} if t["name"] != "rename" else {})
    write_files(root, {"hidden_check.py": t["check"]})
    code, out = run([sys.executable, "hidden_check.py"], root)
    if code == 0 and os.path.isdir(os.path.join(root, "tests")):
        code, out = run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], root)
    os.unlink(os.path.join(root, "hidden_check.py"))
    return code == 0, out[-600:]


def inside(root, rel):
    p = os.path.realpath(os.path.join(root, rel))
    if p != root and not p.startswith(root + os.sep):
        raise ValueError("path is outside the repository")
    return p


def call_tool(root, name, args):
    """(result text, problem) where problem is '' or why the call itself was malformed."""
    if name not in SPEC:
        return f"Error: no tool named {name}.", "unknown tool"
    if not isinstance(args, dict):
        return "Error: the arguments are not a JSON object.", "bad arguments"
    for k in SPEC[name]["required"]:
        if k not in args:
            return f"Error: missing argument {k}.", "missing argument"
    for k, v in args.items():
        want = SPEC[name]["properties"].get(k, {}).get("type")
        if want is None:
            return f"Error: unknown argument {k}.", "unknown argument"
        if not isinstance(v, PY_TYPES[want]) or isinstance(v, bool):
            return f"Error: argument {k} must be of type {want}.", "wrong argument type"
    try:
        if name == "list_files":
            rows = []
            for d, dirs, fs in os.walk(root):
                dirs[:] = [x for x in dirs if x != "__pycache__"]
                rows += [f"{os.path.relpath(os.path.join(d, f), root)}  {os.path.getsize(os.path.join(d, f))}" for f in fs]
            return "\n".join(sorted(rows)) or "(empty)", ""
        if name == "run_tests":
            code, out = run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], root)
            return f"exit status {code}\n{out}", ""
        p = inside(root, args["path"])
        if name == "read_file":
            text = open(p, encoding="utf-8").read()
            off = max(0, args.get("offset", 0))
            more = len(text) - off - READ_LIMIT
            return text[off:off + READ_LIMIT] + (f"\n[{more} more characters; the file has {len(text)}]" if more > 0 else ""), ""
        if name == "write_file":
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w", encoding="utf-8").write(args["content"])
            return f"wrote {len(args['content'])} characters to {args['path']}", ""
        if name == "replace_in_file":
            text = open(p, encoding="utf-8").read()
            n = text.count(args["old"])
            if n != 1:
                return f"Error: `old` occurs {n} times in {args['path']}; it must occur exactly once.", ""
            open(p, "w", encoding="utf-8").write(text.replace(args["old"], args["new"]))
            return "replaced", ""
        if name == "run_python":
            code, out = run([sys.executable, p, *[str(a) for a in args.get("args", [])]], root, 30)
            return f"exit status {code}\n{out}", ""
    except (OSError, ValueError, UnicodeDecodeError) as e:
        return f"Error: {e}", ""
    return "Error: not handled.", "unknown tool"


def selftest():
    bad = 0
    for t in TASKS:
        root = os.path.realpath(tempfile.mkdtemp(prefix="agent-eval-"))
        write_files(root, t["files"])
        before, _ = run_check(root, t)
        write_files(root, t["solution"])
        after, out = run_check(root, t)
        print(t["name"], "ok" if (not before and after) else f"FAIL before={before} after={after} {out}")
        bad += before or not after
        shutil.rmtree(root)
    sys.exit(1 if bad else 0)


def chat(base, model, messages, extra, max_tokens):
    body = {"model": model, "messages": messages, "tools": TOOLS, "max_tokens": max_tokens, **extra}
    req = urllib.request.Request(base + "/chat/completions", json.dumps(body).encode(),
                                 {"content-type": "application/json", "authorization": "Bearer local"})
    try:
        with urllib.request.urlopen(req, timeout=1800) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"error": e.read().decode("utf-8", "replace")[:400]}
    except Exception as e:  # noqa: BLE001
        return {"error": repr(e)[:400]}


def run_task(t, base, model, extra, max_steps, max_tokens):
    root = os.path.realpath(tempfile.mkdtemp(prefix="agent-eval-"))
    write_files(root, t["files"])
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": t["prompt"]}]
    row = {"task": t["name"], "steps": 0, "calls": 0, "malformed": 0, "tool_errors": 0, "empty_turns": 0,
           "ctoks": 0, "llm_secs": 0.0, "end": "max_steps", "trace": []}
    t_start = time.perf_counter()
    for step in range(max_steps):
        row["steps"] = step + 1
        t0 = time.perf_counter()
        d = chat(base, model, msgs, extra, max_tokens)
        row["llm_secs"] += time.perf_counter() - t0
        if "error" in d or not d.get("choices"):
            row["end"] = "api_error: " + str(d.get("error"))[:300]
            break
        ch = d["choices"][0]
        m = ch["message"]
        row["ctoks"] += (d.get("usage") or {}).get("completion_tokens") or 0
        calls = m.get("tool_calls") or []
        if not calls and ch.get("finish_reason") == "length" and not (m.get("content") or "").strip():
            row["empty_turns"] += 1  # the whole budget went on hidden reasoning
            if row["empty_turns"] > 3:
                row["end"] = "empty_turns"
                break
            if msgs[-1].get("content") != NUDGE:
                msgs.append({"role": "user", "content": NUDGE})
            continue
        if not calls:
            row["end"] = "finished"
            row["final"] = (m.get("content") or "")[:300]
            break
        msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": calls})
        for tc in calls:
            name = tc["function"]["name"]
            try:
                args = json.loads(tc["function"]["arguments"] or "{}")
            except ValueError:
                args = None
            text, problem = call_tool(root, name, args)
            row["calls"] += 1
            row["malformed"] += bool(problem)
            row["tool_errors"] += text.startswith("Error")
            row["trace"].append([step, name, problem or ("error" if text.startswith("Error") else "ok")])
            msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": text})
    row["pass"], row["check_output"] = run_check(root, t)
    if row["pass"]:
        row["check_output"] = ""
    row["secs"] = round(time.perf_counter() - t_start, 1)
    row["llm_secs"] = round(row["llm_secs"], 1)
    shutil.rmtree(root, ignore_errors=True)
    return row


def main():
    if sys.argv[1:] == ["--selftest"]:
        selftest()
    name, base, model, out = sys.argv[1:5]
    extra = json.loads(os.environ.get("AGENT_EXTRA", "{}"))
    wanted = [x for x in os.environ.get("AGENT_TASKS", "").split(",") if x]
    max_steps = int(os.environ.get("AGENT_MAX_STEPS", "20"))
    max_tokens = int(os.environ.get("AGENT_MAX_TOKENS", "8000"))
    runs = int(os.environ.get("AGENT_RUNS", "1"))
    rows = []
    for i in range(runs):
        sampling = {"temperature": 0} if runs == 1 else {"temperature": 0.7, "seed": 100 + i}
        for t in TASKS:
            if wanted and t["name"] not in wanted:
                continue
            row = run_task(t, base, model, {**sampling, **extra}, max_steps, max_tokens)
            row["run"] = i
            rows.append(row)
            print("task", json.dumps({k: v for k, v in row.items() if k != "trace"}), flush=True)
            json.dump({"name": name, "model": model, "extra": extra, "rows": rows}, open(out, "w"), indent=1)
    summary = {"name": name, "passed": "%d/%d" % (sum(r["pass"] for r in rows), len(rows)),
               "calls": sum(r["calls"] for r in rows), "malformed": sum(r["malformed"] for r in rows),
               "tool_errors": sum(r["tool_errors"] for r in rows), "empty_turns": sum(r["empty_turns"] for r in rows),
               "ctoks": sum(r["ctoks"] for r in rows), "secs": round(sum(r["secs"] for r in rows), 1)}
    print("SUMMARY", json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
