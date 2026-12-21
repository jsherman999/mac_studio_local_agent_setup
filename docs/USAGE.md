# Using the Mac Studio local-agent stack

What runs on the Studio after `make all` and how to use the local models through the
[LocalCode browser app](STUDIO.md), Claude Code, the command line, OpenCode and the raw API.

## From a phone or browser

Run `make web-lan` in the checkout. Open the printed LAN address and choose
the model under the prompt. No key is required. All devices on the selected
subnet share the same chats and enabled tools. **Web** searches
with SearXNG for one turn. **Use Jev** opens a form for a separate browser job.
Review the disclosure before running it. Chat alone uses local inference.

For automatic startup on reboot, stop the foreground server and run
`make web-boot`. Use `make web-install` for startup at login or `make web`
with `STUDIO_TAILSCALE=0` for loopback only. LocalCode is separate from
`make all` and Night Elves.

For remote use, set `STUDIO_TAILSCALE=1` in the Mac's
`~/.config/local-agent/local-agent.env`. For [full access over Tailscale](STUDIO.md#full-access-over-tailscale),
also set `STUDIO_SHELL=full` and `STUDIO_SHELL_TAILSCALE=1`. Restart LocalCode,
then open `http://<Mac MagicDNS name>:8780` on your phone. Check the account
in the gear menu. Existing chats use the new settings on their next prompt.

With [full Mac access](STUDIO.md#mac-shell), use the normal prompt for
commands, files and network tasks. Try “Run `brew --version`.” Every prompt
can use the service account's existing privileges, including sudo. This
applies to every device admitted on a full-access LAN or Tailscale connection.
Expand **Commands and tool activity** to check results.
Models labeled **tools via** use another local
model for tool execution and write the final answer themselves.

To edit and test code, [enable trusted repositories](STUDIO.md#code-in-repo).
Choose **Code in repo**, select a project and model, enter your task and
choose **Run agent**. Check **Commands and tool activity** for the test run
and **Changes** for the files and their location. Follow-ups keep editing
the same worktree. Start a new session for another project.

[Long-running tasks](STUDIO.md#long-running-tasks) continue on the Mac while
your phone sleeps. Reopen the session to see progress or select **Stop**.
In full mode, a background service can keep running after the reply. Use
**Stop background** under the latest answer to end it.
If a previous version stopped a project at 20 minutes, **Continue task** starts
a follow-up in that worktree.

With [GitHub enabled](STUDIO.md#github), open **GitHub**, search by repository,
choose a branch, then browse files or select **Code in repo**. Use **Commit**
after a coding turn to review the current worktree, enter a message and choose
**Commit** or **Commit & push**. **Push to** defaults to `main`. Select another
branch or **New branch…** for a different destination. The Mac uses its saved
GitHub CLI login. Everyone who can reach LocalCode shares that access, including
private repository reads and direct pushes to `main`.

## What is running

**At boot (LaunchDaemon, root)**

- `com.local-agent.gpu-wired-limit` sets `iogpu.wired_limit_mb` to RAM minus 16 GB (114688 on a
  128 GB Studio), so the GPU can hold both models.
- Remote Login (Apple's launchd-managed `sshd`) listens on port 22, if you turned it on in
  System Settings > General > Sharing.

**At boot (optional LaunchDaemon, your user)**

- `make web-boot` installs `com.local-agent.studio` on loopback and one private
  LAN address on port 8780, plus the Tailscale address when enabled. It
  replaces the login service. The page can load
  before the model servers and SearXNG are ready. See [LocalCode](STUDIO.md)
  for service checks and restart commands.

**After login (LaunchAgents, your user)**

The model servers stay under launchd supervision. The search launcher exits
after Podman starts SearXNG. Its successful exit is expected.

| Agent | Brings up | Listens on |
|---|---|---|
| `com.local-agent.mistral-5-nano` | Mistral 5 Nano, general, coding and vision | `127.0.0.1:18947` |
| `com.nightelves.qwen4` | Qwen4 routing, review and fallback | `127.0.0.1:18946` |
| `com.local-agent.inkling-server` | Inkling 2 Mini, fast requests and small edits | `127.0.0.1:8766` |
| `com.local-agent.searxng` | Podman VM and the SearXNG container | `127.0.0.1:8888`, localhost only |
| `com.local-agent.studio` (only with `make web-install`) | LocalCode browser app | Port 8780 on loopback, one private LAN address and optionally Tailscale |
| `com.local-agent.lock-at-login` | Locks the session 15 s after auto-login | — |

Qwen4 logs to `~/.night-elves/qwen4/service.log`. Other logs are in
`~/Library/Logs/local-agent-mcp/`.

**On demand**

- The **`local-agent` MCP server** (`mcp_server/local_agent_mcp.py`). Claude Code, or
  `tools/local-tool`, starts it over stdio with `uv`, and it exits with the session. It reads
  `~/.config/local-agent/local-agent.env`.
- **OpenCode** runs on demand. MCP's `local_agent_task` creates a fresh worktree
  per task. In full mode LocalCode starts a private OpenCode server as the
  service user and reuses it while background commands run in that session.
  The repository worktree and the account's home directory use separate servers.

**Checking and restarting**

```bash
curl -fsS localhost:18947/health                          # Nano health
curl -s localhost:18947/v1/models | jq -r '.data[].id'    # model ids the API serves
podman ps                                                # searxng container
launchctl print gui/$(id -u)/com.local-agent.searxng | grep -E 'state|last exit'
launchctl kickstart -k gui/$(id -u)/com.local-agent.mistral-5-nano   # restart a service
make verify                                              # check every layer
```

## The tools

| Tool | Parameters (`[optional]`) | Use it for |
|---|---|---|
| `local_status` | | Health check of models, search, OpenCode, and config |
| `local_ask` | `prompt, [system], [model_role], [model], [max_tokens], [temperature]` | One-shot prompts where the input fits in the prompt |
| `local_summarize_files` | `paths, question, [exclude], [model_role], [max_answer_tokens]` | Questions over many files, directories, or globs; cites `[file:Lx-y]` |
| `local_analyze_data` | `path, [question], [model_role]` | Profiling CSV/TSV/JSON/JSONL/Parquet files, plus optional Q&A |
| `local_web_search` | `query, [max_results], [categories], [time_range]` | SearXNG results (title, URL, snippet) |
| `local_web_fetch` | `url, [question], [max_chars]` | Extracting a page's text, or answering a question about it |
| `local_research` | `question, [queries], [max_sources], [time_range]` | Search, fetch N pages, answer with `[n]` sources |
| `local_codegen` | `spec, [context_paths], [language], [max_tokens]` | Drafting code from a spec plus context files (writes nothing) |
| `local_agent_task` | `task, repo_path, [use_worktree], [timeout_s], [model]` | Running OpenCode in a new git worktree and branch |
| `local_usage_report` | `[days]` | Tokens processed locally, grouped by tool |

- `model_role` selects `general` or `coder` for Mistral 5 Nano and `fast` for Inkling 2 Mini. Bulk reading defaults to Nano. If the fast server is unreachable, the MCP server retries on Nano.
- `time_range` is `day`, `week`, `month`, or `year`.
- File tools only read under `LOCAL_AGENT_ALLOWED_ROOTS` (here `~/src:~/data:~/Documents:~/ccode`).

## 1. With Claude Code (the main way)

Run `claude` as usual, logged in with your subscription. `/mcp` should list `local-agent` as
connected with 10 tools. Three things steer Opus toward the tools:

- The **tool descriptions**, which are always in context.
- The **delegation policy** in `~/.claude/CLAUDE.md`. It says what to delegate and requires
  spot-checking citations and reviewing diffs.
- The **`local-delegate` subagent**, which runs an entire investigation locally and returns
  only a short brief.

A hook also blocks whole-file `Read` calls over 256 KB and points Opus to the local tools.

Opus delegates on its own, and you can also ask for it:

```text
Use local_summarize_files on ~/src/myapp/**/*.py: where is auth handled? Verify the top 3 citations.
Profile ~/data/auth_logs/2026-10.parquet and tell me which hosts had failed-sudo spikes.
local_research: current state of FIDO2 for SSH on RHEL 9, last 6 months.
Have the local agent add pytest coverage for utils/parsing.py in ~/src/myapp, then review its diff.
Use the local-delegate subagent to survey ~/ccode/bigproject and give me a one-page brief.
```

Run `local_usage_report` at the end of a session to see how much work stayed local.

## 2. From the command line

### a) `tools/local-tool`: call any tool directly, no Claude involved

`tools/local-tool` is a small MCP client. It starts the server the same way Claude Code does,
so it uses the same config and the same usage ledger. Arguments are `key=value`. Values that
parse as JSON (lists, numbers, `true`/`false`) are passed as JSON, and everything else is passed
as a string. To pass the whole argument object at once, use `--json '{...}'`. If the first word
is not a tool name (`local_*`) or `list`, all the words are sent as the prompt to `local_ask`.

```bash
# in ~/.zshrc. noglob keeps zsh from treating ? and * in a free-text prompt as file patterns
alias lt="noglob $HOME/src/mac_studio_local_agent_setup/tools/local-tool"

lt list                                   # every tool and its parameters
lt local_status
```

**Ask a model**

```bash
lt what date is it?                       # free text = local_ask prompt="what date is it?"
lt explain launchd KeepAlive vs RunAtLoad in 3 bullets
lt local_ask prompt="Explain launchd KeepAlive vs RunAtLoad in 3 bullets"
lt local_ask prompt="Write a regex for ISO-8601 dates" model_role=coder max_tokens=400
lt local_ask system="You are terse." prompt="$(cat notes.txt) -- summarize in 5 bullets"
```

**Read many files**

```bash
lt local_summarize_files paths='["~/src/myapp/**/*.py"]' \
   question="Where are database connections opened, and are they always closed?"

lt local_summarize_files paths='["~/src/myapp"]' exclude='["*/tests/*","*.min.js"]' \
   question="List every HTTP endpoint with its handler"

lt local_summarize_files paths='["/var/log/system.log"]' model_role=fast \
   question="Which processes crashed today and how often?"
```

**Data files**

```bash
lt local_analyze_data path=~/data/sales.csv
lt local_analyze_data path=~/data/auth.parquet question="Which hosts have the most failed logins?"
```

**Web**

```bash
lt local_web_search query="mlx-lm server continuous batching" max_results=5
lt local_web_search query="macOS 27 release notes" categories=news time_range=week
lt local_web_fetch url=https://lmstudio.ai/docs/cli question="How do I set a model's TTL?"
lt local_research question="What changed in OpenCode 2.2?" max_sources=4 time_range=month
lt local_research question="Compare SearXNG and Whoogle for self-hosting" \
   queries='["searxng vs whoogle","self-hosted metasearch 2026"]'
```

**Code**

```bash
lt local_codegen spec="A bash function that retries a command N times with backoff" language=bash
lt local_codegen spec="Add a --dry-run flag to this script" \
   context_paths='["~/src/myapp/deploy.py"]' language=python

lt local_agent_task repo_path=~/src/myapp timeout_s=600 \
   task="Add type hints to utils/parsing.py and run: python -m pytest -q"
# -> prints exit, worktree path, branch local-agent/<id>, git status, diff stat. Then:
git -C ~/src/myapp/.local-agent-worktrees/<id> diff     # review
git -C ~/src/myapp merge local-agent/<id>               # keep it, or:
git -C ~/src/myapp worktree remove --force .local-agent-worktrees/<id> && git -C ~/src/myapp branch -D local-agent/<id>
```

**Usage**

```bash
lt local_usage_report days=1
lt local_usage_report --json '{"days": 30}'    # --json right after the tool name replaces key=value
```

Output is plain text, so it pipes:

```bash
lt local_summarize_files paths='["~/src/myapp"]' question="TODOs and FIXMEs, grouped by file" > todo.md
```

### b) Headless Claude Code (`claude -p`): Opus decides, local models do the work

Opus runs the tools and writes the answer. You grant only the tools it may use:

```bash
claude -p "Use local_summarize_files on ~/src/myapp/**/*.py and tell me where auth is handled. \
Spot-check two citations with Read." \
  --allowedTools "mcp__local-agent__local_summarize_files" "Read"

claude -p "local_research: best practices for launchd agents that start VMs. 5 bullets with sources." \
  --allowedTools "mcp__local-agent__local_research"

# Every local tool:
claude -p "..." --allowedTools "mcp__local-agent__*"
```

This route is useful in cron jobs and scripts, where you want Opus to judge and verify the
local output. Use `tools/local-tool` when you just want the local result.

### c) Long-running jobs: `tools/long-job`

Give it a goal and it works until the goal is met. Each run is a fresh headless Claude session,
and the job's state lives in files, so context never bloats and the job survives crashes,
reboots, and usage limits.

```bash
tmux new -s job   # so it keeps running after you disconnect (detach: Ctrl-b d; reattach: tmux attach -t job)
NOTIFY_EMAIL=you@example.com tools/long-job fda-recalls "Collect all FDA medical-device recalls
from 2025-2026, classify by failure type and manufacturer, and find trends. Done = REPORT.md
with tables and sources."

tools/long-job status                 # all jobs: running/stopped/done, plan progress, runs
tools/long-job status fda-recalls     # goal, plan checklist, recent progress
tools/long-job fda-recalls            # resume a stopped job (picks up from PLAN.md)
tools/job-usage fda-recalls           # tokens + API-equivalent cost: Claude vs local models
tools/job-usage --dir ~/ccode --days 1   # same, for interactive sessions run in a directory
```

Each job has a directory, `~/data/jobs/<name>/` (set `JOBS_DIR` to change it):

| File | Written by | Purpose |
|---|---|---|
| `GOAL.md` | you (first run) | The goal and what "done" means. You can edit it mid-job to steer. |
| `PLAN.md` | Opus | Checklist of `- [ ]` items, checked off as they are done |
| `PROGRESS.md` | Opus | Dated log: what was done, what failed, what's next |
| `raw/`, `notes/` | Opus and scripts | Downloaded data; local-model summaries and analyses |
| `REPORT.md`, `DONE` | Opus | The final answer; `DONE` ends the loop |
| `runs.log` | `long-job` | Output of each run |

Within each run, Opus does the next unchecked plan items. It writes small curl or Python
scripts for bulk downloads, delegates reading and analysis to the `local_*` tools, spot-checks
claims the report relies on, and updates the plan and log before it stops. Settings, all
optional:

| Variable | Default | Meaning |
|---|---|---|
| `MAX_RUNS` | 40 | Runs before stopping without `DONE` |
| `MAX_TURNS` | 60 | Turns per run |
| `RETRY_SLEEP` | 1200 | Seconds to wait after a failed run (for example, a usage limit) |
| `MAX_FAILS` | 5 | Consecutive failed runs before giving up |
| `NOTIFY_EMAIL` | (none) | Email `REPORT.md` here through the Gmail connector when done |
| `EXTRA_ALLOW` | (none) | Extra semicolon-separated `--allowedTools` entries, e.g. `Bash(npm run data:*);Bash(npm test:*)` for a project validator |
| `ADD_DIRS` | (none) | Colon-separated directories outside the job dir the job may edit, such as a repo (`--add-dir`) |

Notes:
- **Permissions:** the allowlist permits file edits, the local tools, `curl`, `python3`, `uv`,
  `jq`, `ls`, `wc`, `head`, `mkdir`, and read-only `lms ls`/`lms ps`. There is no `rm`, `sudo`, or `git`. Edit `ALLOW` in the
  script if a job needs more.
- **Search rate limits:** SearXNG's upstream engines rate-limit heavy use. Goals that point at
  APIs or bulk downloads do better than goals that need hundreds of searches.
- **Usage:** jobs still use your Claude subscription. The local tools are what keep Opus's share
  small, and failed runs (such as hitting the usage limit) wait and retry.
- **Surviving reboots:** to restart a job after a reboot, start `long-job <name>` from a
  one-shot LaunchAgent.

## 3. With OpenCode alone

OpenCode defaults to `studio-nano/mistral-5-nano` in `~/.config/opencode/opencode.json`.
Night Elves uses a separate file at `~/.night-elves/opencode.json`.

```bash
cd ~/src/some-repo
opencode                                     # TUI; /models switches model
opencode run "explain the top-level modules"     # one-shot, then exits
opencode run -m qwen4/qwen4-35b-a3b "review the error handling in server.py"
```

- Use Nano for edits and Qwen4 for a quick review.
- **Permissions** come from the ordered `permissions` list (native V2 format; the last matching
  rule wins, so the denies come after the broad allow). Edits and most shell commands are
  allowed. `git push`, `git remote`, `git reset --hard`, `sudo`, `rm -rf /`, and piping into a bare
  `sh`/`bash`/`zsh` are denied. Keep new denies below the allow, or they will not take effect.
- **Version:** OpenCode v2 (`opencode --version`). `opencode run --standalone` uses a private
  server; without it, runs share OpenCode's background service.
- **Commit first.** OpenCode edits the working copy directly. Commit before you start, or work
  in a throwaway worktree (`git worktree add ../try -b try`). `local_agent_task` does this for
  you.
- It works over SSH from a phone or laptop, either with `opencode run` or the TUI.

## 4. The raw OpenAI-compatible API

```bash
curl -s localhost:18947/v1/chat/completions -H 'Content-Type: application/json' -d '{
  "model": "mistral-5-nano",
  "messages": [{"role": "user", "content": "hi"}]
}' | jq -r '.choices[0].message.content'
```

Any OpenAI-compatible client works with base URL `http://127.0.0.1:18947/v1` and any API key.
The server is bound to localhost on purpose. To use it from another machine, tunnel over SSH
using the Nano port shown below.

```bash
ssh -N -L 18947:127.0.0.1:18947 jay@<studio-ip>      # then use http://127.0.0.1:18947/v1 locally
```
