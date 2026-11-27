#!/bin/sh
# Rerun quality.py's tool-calling prompts under different system prompts and reasoning efforts.
# Run from a directory holding quality.py and a venv; U and M name the server and model.
cd "${TRIAL_DIR:-$HOME/omlx-trial}"
U=http://127.0.0.1:8000/v1; M=Inkling-2-Mini-MLX-4bit
export QUALITY_SECTIONS=tools
DIRECT="You are a coding agent working in a repository. Rules for tool use: (1) When the user names a file, path, command or search, act on it immediately with the single most specific tool: read_file to read, grep to search, edit_file to change text, web_search for the web, run_command only to run a command the user asked for. (2) Never explore first with ls, cat or git status; assume the paths the user gives exist. (3) Pass every limit, count, timeout or flag the user states as the matching tool argument. (4) When the user asks for several independent things, issue all the tool calls in one turn. (5) If the request does not say what to act on, call no tool and ask one clarifying question."
FEW="$DIRECT

Examples of correct behaviour:
User: Change retries = 3 to retries = 5 in conf/app.ini -> edit_file(path=conf/app.ini, old_string=retries = 3, new_string=retries = 5)
User: Search docs/ for the word deprecated, any case -> grep(pattern=deprecated, path=docs, ignore_case=true)
User: Run make lint, 2 minutes max -> run_command(command=make lint, timeout_seconds=120)
User: Open a.txt and b.txt -> read_file(path=a.txt) and read_file(path=b.txt) in the same turn
User: Remove it. -> no tool call; ask what to remove."
run() { n=$1; shift; echo "=== $n"; env "$@" venv/bin/python quality.py $n $U $M tv_$n.json | venv/bin/python -c "
import sys,json
for l in sys.stdin:
    if l.startswith(\"SUMMARY\"): print(l.strip()); continue
    d=json.loads(l[6:])
    if not d[\"pass\"]: print(\"  MISS\", d[\"task\"], d[\"calls\"], repr(d[\"text\"][:60]))"; }
run base-repeat X=1
run directive QUALITY_TOOL_SYS="$DIRECT"
run fewshot QUALITY_TOOL_SYS="$FEW"
run fewshot-low QUALITY_TOOL_SYS="$FEW" QUALITY_EXTRA="{\"reasoning_effort\":\"low\"}"
run fewshot-high QUALITY_TOOL_SYS="$FEW" QUALITY_EXTRA="{\"reasoning_effort\":\"high\"}"
M=Qwen3.8-27B-4bit
run qwen-fewshot-nothink QUALITY_TOOL_SYS="$FEW" QUALITY_EXTRA="{\"reasoning_effort\":\"none\"}"
