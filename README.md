# Mac Studio Local Agent Setup

[Install the Studio](#install-the-studio) for local coding, document analysis,
research and overnight [Night Elves](https://github.com/jsherman999/night-elves)
jobs. The 128 GB Apple Silicon profile runs Mistral 5 Nano Preview, Qwen4
and Inkling 2 Mini. A [smaller Mac mini profile](#poc-on-a-smaller-mac-24-gb-make-poc)
remains available.

Claude Code can also delegate work through an MCP server. Local tools read files,
analyze data and prepare compact results for the driver to check.

Use [LocalCode in a browser](#chat-from-a-browser) on your LAN to chat, search the web,
run Jev tasks, browse GitHub, and edit, test and publish code from a laptop or phone.

![LocalCode opening screen with session history and local model picker](docs/studio.png)

```mermaid
flowchart LR
  subgraph Cloud
    OPUS[Claude Opus<br/>subscription]
  end
  subgraph "Mac Studio"
    CC[Claude Code<br/>driver harness]
    POL[CLAUDE.md policy<br/>+ Read hook<br/>+ local-delegate subagent]
    MCP[local-agent MCP server<br/>stdio, Python]
    LMS[llama.cpp Nano :18947<br/>Qwen4 :18946 and Inkling :8766]
    SX[SearXNG :8888<br/>Podman]
    OC[OpenCode<br/>local-only worker]
    UI[LocalCode web app<br/>optional LAN :8780]
    JEV[Jev browser service<br/>optional :8776]
    WT[(git worktrees)]
  end
  OPUS <--> CC
  POL -.guides.-> CC
  CC -- tool calls --> MCP
  MCP --> LMS
  MCP --> SX
  MCP -- local_agent_task --> OC
  UI --> LMS
  UI --> SX
  UI --> JEV
  UI -. prompts and project tasks .-> OC
  UI -. optional host GitHub CLI .-> GH[GitHub]
  OC --> LMS
  OC --> WT
```

## Why this shape

- **Claude Code integration is optional.** When enabled, Claude coordinates work.
  The default OpenCode provider runs on the Studio and needs no hosted model key.
- **MCP is the integration point.** Claude Code's subagents can only run Anthropic models. To
  reach a local model, the driver calls a tool, and the tool's description plus `CLAUDE.md`
  tell it when to do so.
- **Savings come from "large in, small out."** Delegation pays off when the local model reads
  a lot and returns a little: a 2 MB log becomes a 40-line cited brief. Code generation saves
  less, because the driver still has to review what comes back. The `local_usage_report` tool
  measures how much work was actually offloaded.

## What gets built

| Component | Role | Where |
|---|---|---|
| Mistral 5 Nano Preview | General and coding MCP roles, bulk reading, OpenCode, images, PDF extraction and strict JSON | llama.cpp b13467, `127.0.0.1:18947` |
| Qwen4 35B A3B | Night Elves routing, local review, research checks and vision or prose fallback, OpenCode titles | llama.cpp b13407, `127.0.0.1:18946` |
| Inkling 2 Mini | Fast MCP requests and small edits with tests | erisinky Metal, `127.0.0.1:8766` |
| SearXNG | Private metasearch with a JSON API | Podman, `127.0.0.1:8888` |
| LocalCode web app | Chat, browser, coding, GitHub and Mac shell | Port 8780, `make web-lan` or `make web-boot` |
| `local-agent` MCP server | 10 tools for local inference, search, files and coding | `mcp_server/local_agent_mcp.py` |
| OpenCode | Local coding agent for MCP and LocalCode | MCP uses `~/.config/opencode/opencode.json`. LocalCode uses [the bundled configuration](config/opencode.json) |
| Delegation policy | Tells Opus when to delegate and how to verify | `~/.claude/CLAUDE.md` (managed block) |
| `local-delegate` subagent | Runs on Haiku and keeps tool chatter out of the main context | `~/.claude/agents/` |
| Read hook | Blocks whole-file reads over 256 KB and points to local tools | `~/.claude/hooks/` |

### MCP tools

| Tool | Use it for |
|---|---|
| `local_status` | Health check of models, search, OpenCode, and config |
| `local_ask` | One-shot prompts where the full input fits in the prompt |
| `local_summarize_files` | Questions over many files, directories, or globs; map-reduce with `[file:Lx-y]` citations |
| `local_analyze_data` | Profiling CSV/TSV/JSON/JSONL/Parquet files, plus optional Q&A (opt-in pandas eval) |
| `local_web_search` | SearXNG results (title, URL, snippet) |
| `local_web_fetch` | Extracting a page's text, or answering a question about it locally |
| `local_research` | Search, then fetch N pages, then a synthesized answer with `[n]` sources |
| `local_codegen` | Drafting code from a spec plus context files (nothing written to disk) |
| `local_agent_task` | Running OpenCode in a fresh git worktree/branch, returning a summary and diff stat |
| `local_usage_report` | Tokens processed locally, grouped by tool |

## Install the Studio

Use an Apple Silicon Studio with 128 GB unified memory and a logged-in macOS user.
The three models and two vision projectors take about **118 GB** on disk. Allow
additional space for build tools, Podman, caches and workspaces. Install the Xcode
command line tools with `xcode-select --install` first if needed.

```bash
mkdir -p ~/src && cd ~/src
git clone https://github.com/jsherman999/mac_studio_local_agent_setup.git
cd mac_studio_local_agent_setup
make prep
make models search opencode
make test verify-local
```

- `make prep` installs Homebrew tools, configures the GPU wired memory limit, changes
  AC sleep and restart settings and installs a lock-at-login agent. It uses sudo.
  Services start at user login. A restart without a login does not start user agents.
- `make models` creates `~/.config/local-agent/local-agent.env` on first install,
  downloads the pinned Apple Silicon runtimes and weights, checks SHA-256 digests,
  builds Inkling with Rust and installs the three login services. Run it again to
  resume an interrupted weight transfer. The installer checks existing files too.
  It can reuse a verified Inkling Q4_K_M from the previous installation.
- `make search` starts a Podman VM and a local SearXNG instance with JSON output.
  `make opencode` installs OpenCode v2 and configures the three providers. It backs
  up changed settings and retains unrelated providers and existing permission rules.
  Review custom permissions on upgrades. `make test` uses isolated homes and mock services.
  `make verify-local` checks the live endpoints and sends short requests through MCP.

## Chat from a browser

After installing the model services, run this command in the checkout.

```bash
make web-lan    # foreground, loopback and the first private LAN interface
```

Open the printed LAN URL on a device on the same subnet, or
[localhost:8780](http://127.0.0.1:8780) on the Mac. Set `STUDIO_TAILSCALE=1`
to also serve the Mac's [Tailscale address](docs/STUDIO.md#access-and-maintenance). Chat opens directly without
a sign-in or access key. Choose a local model and send a prompt. The sidebar
keeps sessions across devices. Open **Browser**, **Sources** or **Code**
for a side view.

LocalCode lets OpenCode tasks run until they finish or you select **Stop**.
Return to the same session to follow progress after closing the tab. In full
mode, a server started in the background can keep running after a reply.
Send another prompt or choose **Stop background** in the session. For a
project interrupted by the old 20-minute cutoff, use [**Continue task**](docs/STUDIO.md#long-running-tasks)
to pick up in the existing worktree.

For automatic startup, stop the foreground server and run `make web-boot` as
your Mac user. This uses sudo to install a LaunchDaemon that runs LocalCode under
your account at boot. The model and search services still start at login.
For login-only startup use `make web-install`. For loopback only use `make web`
with `STUDIO_TAILSCALE=0`.

### Run commands on the Mac

With [full Mac access](docs/STUDIO.md#mac-shell) enabled, use the ordinary
prompt for questions and tasks. Try “Run `brew --version` and check disk
space.” Expand **Commands and tool activity** to inspect the output and
exit codes. **Code in repo** opens a persistent Git worktree with the same
account privileges. **Web** and **Use Jev** add sources to a request.

After `make opencode`, set `STUDIO_SHELL=full` in
`~/.config/local-agent/local-agent.env`. To enable full access over the LAN,
set `STUDIO_SHELL_LAN` to the exact private subnet printed by the server.
For the same access from a phone over Tailscale, set both
`STUDIO_TAILSCALE=1` and `STUDIO_SHELL_TAILSCALE=1`. Use the Mac's
Tailscale IPv4 address or MagicDNS name on port 8780.
[Restart LocalCode](docs/STUDIO.md#access-and-maintenance) and reload the page.

**Every device admitted through a full-access listener can run commands as
the service user, including any passwordless sudo commands.** Limit access
to trusted devices. For full access only on the Mac, leave `STUDIO_SHELL_LAN`
empty and `STUDIO_SHELL_TAILSCALE=0`. The default `STUDIO_SHELL=0` disables
Mac commands in ordinary chat.

### Edit and test a local repository

After `make opencode`, set `STUDIO_REPOS` in
`~/.config/local-agent/local-agent.env` to trusted Git checkouts under
`LOCAL_AGENT_ALLOWED_ROOTS`, for example `STUDIO_REPOS=~/src/one:~/src/two`.
Restart LocalCode and reload the page.

1. Choose **Code in repo**, a repository and a local model.
2. Describe the change and the checks you want. Select **Run agent**.
3. Expand **Commands and tool activity** for commands, output and exit codes.
   Open **Changes** for the diff, branch and path on the Mac.

Follow-ups use the same Git worktree. In full mode the model can also edit other paths.

### Browse GitHub and publish changes

To enable GitHub, sign in once with `gh auth login --hostname github.com` on the
Mac under the LocalCode service account. If already signed in, check `gh auth status`.
Set `STUDIO_GITHUB_USER` to that GitHub login in the same environment file,
then restart LocalCode. Keep credentials out of this file and the browser.

- Open **GitHub** to search your public and private repositories. Select a
  branch and browse files, or choose **Code in repo** to start work on the Mac.
- After a coding turn, choose **Commit**, check the destination and current diff,
  enter a message and use **Commit** or **Commit & push**. **Push to**
  defaults to `main`. Pick another GitHub branch or **New branch…** to
  publish elsewhere. Local commits stay on the worktree's `studio/…` branch.
  Pushes are fast-forward only and respect GitHub branch protection.

See the [LocalCode guide](docs/STUDIO.md#github) for account setup, publishing
limits and retrying a failed push.

**Every device that can reach LocalCode can read and delete chats and use enabled
tools, including reading private repositories, running commands, upgrading
packages and pushing directly to `main` under your account.** HTTP is unencrypted.
Only use a trusted private network. Leave both `STUDIO_REPOS` and
`STUDIO_GITHUB_USER` empty to hide the repository tools. Full access still permits
direct repository edits and Git commands. Set `STUDIO_SHELL=0` to disable it.
**Web** sends the prompt to search engines through SearXNG. **Run Jev** may
incur hosted charges.

## Connect Night Elves

```bash
cd ~/src
git clone https://github.com/jsherman999/night-elves.git
cd night-elves
./scripts/setup-studio.sh --smoke --launchd
```

The [Night Elves installer](https://github.com/jsherman999/night-elves#install)
creates its sandbox configuration, checks each model ID and runs an isolated coding
task. It sets up the dashboard and scheduled jobs when given `--launchd`.
The local queue works without hosted credentials. Configure independent Codex
review, Claude escalation and LAN access separately on that machine.

The Night Elves Studio profile allows unlimited runs on Nano, Inkling and
Qwen4. Individual tasks still have retry and time limits. For an existing
installation, follow the [local quota upgrade instructions](https://github.com/jsherman999/night-elves#local-agent-time-limits-and-trials)
in Night Elves. Its installer preserves your existing settings.

### Public research in Night Elves

The setup, login and verification scripts check the loopback SearXNG JSON
response. Run `./scripts/check-search.sh http://127.0.0.1:8888` to repeat
that check without restarting Podman. A valid empty list means the service
is ready but the search engines returned no hits.

Night Elves provides local OpenCode agents with a temporary search and
public page reader during coding attempts. New installs enable it. For an
existing installation, run `./scripts/setup-studio.sh --agent-web` from
the **night-elves** checkout. This checks search from inside the sandbox
and verifies that the reader refuses private destinations. Both installations
should use the same SearXNG port. The helper closes before verification and
keeps the sandbox's direct domain list intact. It supplies links and text or
media metadata. Applications need their own permitted sources for playback.

## Optional Claude Code integration

Run `make claude verify` from this repository for the MCP integration. It installs
Claude Code, registers the local tools and configures the delegation policy and Read hook.
Sign in to Claude Code for hosted tasks. `make all` includes prep, the model stack,
search, OpenCode and Claude integration. It does not install the separate queue.
To check local tools without a Claude session, run the following.

```bash
tools/local-tool local_status
tools/local-tool local_ask model_role=coder prompt="What is 3 squared plus 4 squared?"
uv run --script tests/smoke_stdio.py --ask
```

## What runs at login

| LaunchAgent | Files and logs |
|---|---|
| `com.local-agent.mistral-5-nano` | `~/.local/share/local-agent/mistral-5-nano/start.sh` and `~/Library/Logs/local-agent-mcp/mistral-5-nano.log` |
| `com.nightelves.qwen4` | `~/.night-elves/qwen4/run-qwen4.sh` and `~/.night-elves/qwen4/service.log` |
| `com.local-agent.inkling-server` | `scripts/launchd/inkling-start.sh` and `~/Library/Logs/local-agent-mcp/inkling-server.log` |
| `com.local-agent.studio` (optional) | `scripts/launchd/studio-start.sh` and `~/Library/Logs/local-agent-mcp/studio.log` |

Keep the checkout in place for the Inkling and search launchers. The default Nano
server runs one 65,536-token slot at low reasoning effort with the BF16 vision
projector. Qwen4 also uses 65,536 tokens and releases its weights after 600 idle
seconds. Inkling starts a process per request and supports 131,072 tokens.
`INSTALL_LAUNCH_AGENTS=0 make models` prepares the files without starting services.
For manual use run the three launchers above in separate terminals.

[scripts/studio_models.py](scripts/studio_models.py) records the revisions and hashes for
[Nano MXFP4](https://huggingface.co/ggml-org/NemoChonk-Nano-95B-A7B-Preview-GGUF/tree/5b23cecc099385045e5a93341377e3996b42a536),
[Qwen4 Q4_K_M](https://huggingface.co/lmstudio-community/Qwen4-35B-A3B-GGUF/tree/bfb8d610311d828f233e15a756c7e99210ec1bf2)
and [Inkling Q4_K_M](https://huggingface.co/lmstudio-community/Inkling-2-Mini-GGUF/tree/23c938b028945d4b0fa9f71fb603b5cd1a683e71).
Review the model licenses before using or distributing weights.
The installer fetches them from their publishers. The repository contains no weights.

### Upgrade from the previous Studio profile

Pause queue work and save your configuration before switching. If the old
`com.local-agent.lmstudio-server` login preloader is installed, run
`launchctl bootout gui/$(id -u)/com.local-agent.lmstudio-server` if loaded and
move its plist out of `~/Library/LaunchAgents`. Use `lms ps` to inspect resident
models and unload the retired GPT-OSS-120B and Qwen3.8 27B instances before loading
Nano. No model files are automatically deleted.

Back up the old environment file, then merge [the Studio template](config/local-agent.env.example)
into it. Keep your allowed roots and private settings. Use `LOCAL_LLM_ENGINE=llama.cpp`,
the new role IDs, endpoints and context limits. Run `make models opencode` while idle.
The installer stops on a legacy profile to prevent conflicting services. Restart
long-running MCP clients. Merge the Night Elves configuration separately.
See [earlier Studio trials](docs/earlier-studio.md) for historical measurements.

## POC on a smaller Mac (24 GB): `make poc`

Use `make poc` on the Mac mini after installing Homebrew, uv, jq, Node, Podman
and LM Studio. Open LM Studio once and bootstrap its CLI. The mini profile in
`config/local-agent.mini-24gb.env.example` keeps the two smaller models and
a separate LM Studio OpenCode provider. It skips the Studio downloads, prep
and login agents. Use separate user profiles if testing both installations.

| Role | Studio | 24 GB mini |
|---|---|---|
| General | Mistral 5 Nano | `openai/gpt-oss-20b` |
| Fast | Inkling 2 Mini | `openai/gpt-oss-20b` |
| Coder | Mistral 5 Nano | `qwen/qwen3.5-9b` |
| Coder context | 65,536 | 32,768 |
| Server | llama.cpp and erisinky | LM Studio on port 1234 |

Only one model fits in GPU memory at a time on 24 GB. With nothing pinned, LM Studio unloads
the previous JIT model when the other role is requested, so the first call after a switch pays
~5–10 s of load time. Models pinned with `lms load` are never unloaded to make room, which is
why the POC profile sets `LOCAL_MODEL_PRELOAD=none` (10-models.sh then just warms the general
model with one request). `10-models.sh` also sets LM Studio's default context length, because
JIT and post-TTL reloads use that default, not the `--context-length` given to `lms load`.

Ports, model ids, and context length all come from the env template, so changing a port means
editing `LOCAL_LLM_BASE_URL` or `SEARXNG_URL` there and re-running `make poc`. Switching an
existing install to another profile needs `FORCE_ENV=1` (the old env file is backed up).

`tests/live_e2e.py` calls every tool against the real stack and is the main POC check:

```bash
uv run --script tests/live_e2e.py               # ~2-3 min on an M4 Pro mini
uv run --script tests/live_e2e.py --skip-agent  # without the OpenCode task
```

### What the POC showed (M4 Pro, 24 GB, October 2026)

- All 10 tools pass end to end (`local_agent_task` passed 5 of 6 runs; the 9B coder is
  not always reliable). gpt-oss-20b runs at ~35–40 tok/s alone; Qwen3.5-9B MLX at ~45.
- `local_summarize_files` over a real 34-file, 234k-char Python app: 42 local calls, ~97k
  tokens read locally, one ~4 KB cited overview back, in ~7.5 min. Most citations were right;
  one named a module path that does not exist, which is why the policy says to spot-check.
- `local_agent_task` with Qwen3.5-9B finishes a small add-function-plus-tests task in ~50 s.
  gpt-oss-20b as the OpenCode model stopped early on the same task, so it stays general-only.
- Limits that are specific to small machines:
  - **Don't mix roles concurrently.** A request for the other model while one is generating
    makes LM Studio swap mid-request; the in-flight request is dropped. The MCP server retries
    once on its side, but an OpenCode task can lose a turn. On the Studio both stay pinned.
  - **Thinking models spend output budget.** Qwen3.5 ignores `reasoning_effort=low`, and at
    codegen's low temperature it sometimes thought until `max_tokens` (4,000 tokens for a
    one-line spec). The POC profile sets `LOCAL_REASONING_EFFORT_CODER=none`, which turns its
    thinking off for MCP calls (OpenCode still thinks). An answer starved by reasoning now
    returns an explicit "used its whole budget on reasoning" error, not an empty string.
  - The machine was already ~10 GB into swap from other apps; pinning both models pushed it
    to 15 GB and cut gpt-oss throughput to ~10 tok/s, which is why nothing is pinned.

### Lessons from the Mac mini trial

- `local_agent_task` ran OpenCode with the MCP server's stdin and `$PWD`. OpenCode v2 picks
  its project directory from `$PWD`, so the agent edited the directory Claude Code was started
  in instead of the worktree, and could read MCP protocol bytes as prompt. It now gets
  `stdin=/dev/null`, `PWD=<worktree>`, and its own process group, so a timeout really stops
  the agent, plus `--standalone` (`OPENCODE_RUN_ARGS`, OpenCode v2) for a private server per task.
- JIT reloads used LM Studio's 8k default context, not the 64k given to `lms load`.
- Concurrent first requests to an unloaded model can 500 during the JIT load; map-reduce now
  sends the first chunk alone, and `chat()` retries once on 5xx or swap/cancel errors.
- gpt-oss cites as `【1】`; answers are normalized to `[1]` / `[file:Lx-y]`.
- `00-macos-prep.sh` would have *lowered* the GPU wired limit on machines under 64 GB
  (total − 16 GB); it now reserves 8 GB there.

## Using it

[docs/USAGE.md](docs/USAGE.md) covers what runs on the Studio and every way to use the local
models: Claude Code, the command line (`tools/local-tool`, `claude -p`, and `tools/long-job` for
long goal-driven jobs), OpenCode alone, and the raw API. Things to say to Claude Code:

```text
Use local_summarize_files on ~/src/jump-server/**/*.py: where are SSH sessions opened and
which code paths bypass the audit logger? Then verify the top 3 citations yourself.

Profile ~/data/auth_logs/2026-10.parquet and tell me which hosts had failed-sudo spikes.

local_research: current state of RHEL 9 support for passkeys / FIDO2 for SSH, last 6 months.

Have the local agent add pytest coverage for utils/parsing.py in ~/src/adminibot
(run `pytest -q` until green), then review its diff before we merge.
```

How much control the driver gets: Opus decides on every delegation, guided by the policy.
These four controls set the policy, from soft to hard:
1. **Tool descriptions.** These are always in context and say what each tool is good for.
2. **The `CLAUDE.md` policy.** It sets thresholds and spells out what Opus should keep for itself.
3. **The `local-delegate` subagent.** Opus hands it a whole investigation, and only a short
   brief comes back.
4. **Hooks.** These are hard enforcement. The bundled hook denies big whole-file reads, and you
   can add more (for example, a `PreToolUse` hook on `WebFetch` that points to `local_research`).

## Security notes

- **File access is allow-listed** (`LOCAL_AGENT_ALLOWED_ROOTS`). Paths outside it are refused
  with a clear error, and binary files are skipped.
- **The model services bind to localhost.** Use SSH forwarding for remote API access.
  The optional web app accepts requests without authentication on the selected
  LAN subnet. Never forward it to the public internet.
- **`local_agent_task` runs a real agent that can execute commands.** It always works in a new
  worktree and branch, OpenCode's permission config denies pushes and sudo, and you review the
  diff before merging. For untrusted repos, run it inside a container or VM instead.
- **The pandas eval mode is off by default.** Data files can contain prompt injection, so a
  model told to write code might write hostile code. The expression filter is a speed bump, not
  a sandbox. Enable it (`LOCAL_AGENT_ALLOW_PANDAS_EVAL=1`) only for data you trust.
- **Web content is untrusted.** Results from `local_research` and `local_web_fetch` are
  summaries written by a weaker model. The policy tells Opus to verify load-bearing claims.

## Remote driver

To run Claude Code on a laptop while the Studio does the work, use stdio over SSH. This needs
no open ports beyond SSH.

```bash
claude mcp add --scope user local-agent -- \
  ssh -T studio.local 'cd ~/src/mac_studio_local_agent_setup && /opt/homebrew/bin/uv run --script mcp_server/local_agent_mcp.py'
```

File paths in tool calls are then paths **on the Studio**, so keep the repos you want analyzed
there, or sync them (`git`, `mutagen`, or `rsync`).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Cannot reach local LLM server` | Check `curl -fsS http://127.0.0.1:18947/health` and the Nano log |
| `HTTP 404` / `model not found` | The model id in `local-agent.env` must match `curl localhost:18947/v1/models` |
| SearXNG `403` | `json` is missing from `search.formats`; edit `~/.config/local-agent/searxng/settings.yml`, then `podman restart searxng` |
| SearXNG returns empty results | Upstream engines rate-limit; disable the noisy ones in settings, or wait |
| Very slow map-reduce | Lower `LOCAL_CHUNK_CHARS`, use `model_role="fast"`, narrow the globs |
| Out-of-memory or swapping | Unload unused models and keep Nano at one slot. Check `sysctl vm.swapusage` |
| `/mcp` shows failed | Run `uv run --script tests/smoke_stdio.py` to see the server's stderr |
| Service down after a reboot | Check `~/Library/Logs/local-agent-mcp/{mistral-5-nano,searxng-agent}.log` and `launchctl print gui/$(id -u)/com.local-agent.<name>`; restart with `launchctl kickstart -k gui/$(id -u)/com.local-agent.<name>` |
| `local_agent_task` exits at once with an OpenCode usage error | OpenCode 1.x is installed (rejects `--standalone`): rerun `make opencode` to move to v2, or set `OPENCODE_RUN_ARGS=` (empty) |
| OpenCode runs commands the config should deny | A V1-format `permission` block under V2 (last match wins). Use the native V2 `permissions` list from `config/opencode.json`, with denies after the allow |

## Roadmap (optional next steps)

- **Semantic code search:** embed repos with a local embedding model and add a `local_semantic_search` tool.
- **Vision:** use a local VLM for screenshots and scanned PDFs (useful for the genealogy scans too).
- **Streamable-HTTP transport** with a bearer token, so several machines can share one Studio.
- **Per-tool latency and quality logging** in the usage ledger, to tune the delegation thresholds from data.

## Layout

```
mcp_server/local_agent_mcp.py   MCP server (uv inline-deps script; mcp SDK v2)
studio/                         LocalCode web app, agent integrations and browser assets
studio/workspace.py             Mac shell, session worktrees, OpenCode command logs and Git diffs
studio/github.py                account repository browser, commit review and branch pushes
studio/worker.sb                macOS sandbox profile for repository tasks
inkling_server/server.py        OpenAI-style endpoint in front of the erisinky Metal engine
config/                         env templates (Studio + 24 GB POC), OpenCode, SearXNG, launchd plists
claude/                         CLAUDE.md policy, subagent, Read hook + settings snippet
scripts/studio_models.py        verified downloads of the Studio models and llama.cpp releases
scripts/00..50-*.sh             phased, idempotent setup (repeat `make inkling` to rebuild just the fast worker)
scripts/60-studio-boot.sh       install LocalCode as a user-owned process at boot
scripts/launchd/                launchd start scripts for local services
tools/local-tool                call any MCP tool from the shell (no Claude needed)
tools/long-job                  goal-driven long job: looped headless Claude + local tools, state in files
tools/model-trials/             speed, quality and multi-step agent benchmarks for comparing servers and models
docs/USAGE.md                   what runs, and how to use it (Claude Code, CLI, OpenCode, API)
docs/STUDIO.md                  LocalCode setup, tools, network access and session storage
tests/test_studio.py            HTTP, tool, sandbox and worktree tests
docs/model-trials-2026-11.md    oMLX and Inkling 2 Mini trial results
tests/test_offline.py           mocked unit tests (no models needed)
tests/test_inkling_server.py    inkling_server against a fake engine (no models needed)
tests/smoke_stdio.py            live smoke test over stdio (status + one ask)
tests/live_e2e.py               live test of every tool against the real stack
```
