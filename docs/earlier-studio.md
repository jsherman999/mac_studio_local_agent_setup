# Earlier Studio configurations

These October and November 2026 trial notes describe retired configurations. Use the [current install guide](../README.md#install-the-studio) for a new machine.

### Fixes found while installing the Studio (M5 Max, 128 GB, October 2026)

- `lms get openai/gpt-oss-120b --mlx` resolves to an 8-bit MLX conversion (124 GB) that cannot
  share the GPU with the coder. `10-models.sh` now fetches gpt-oss as its native MXFP4 GGUF
  (63 GB). Cancelling `lms get` does not cancel the job in LM Studio's service: quit LM Studio
  and remove the job from `~/.lmstudio/.internal/download-jobs-info.json`, or it keeps
  downloading in the background.
- A large download can hang at "Finalizing download..." with the weights complete; re-running
  the same `lms get` only fetches the small manifest and registers the model.
- OpenCode moved to v2. The `sst/tap` formula and npm `opencode-ai` still ship v1 (1.19.x),
  which rejects `--standalone`. `30-opencode.sh` now installs v2 (`anomalyco/tap/opencode-v2`,
  npm `@opencode/cli`) and writes a native V2 `opencode.json`.
- **V2 silently bypassed the V1 bash deny rules.** V2 still reads V1 config, but converts it to an
  ordered list where the last match wins, so the V1 catch-all `"*": "allow"` (last in the map)
  overrode every deny, and `git remote add` ran. The native V2 config puts the allow first and the
  denies after it; verified that `git push`, `git remote`, `sudo`, and `curl | sh` are refused.
- The LaunchAgents logged to `/tmp`, tried once after a fixed sleep, and on re-run kept the old
  plist loaded. They now run `scripts/launchd/*-start.sh` (retrying, logging to
  `~/Library/Logs/local-agent-mcp/`), are re-run by launchd until they succeed, and are
  reinstalled with bootout + bootstrap. They also need `AbandonProcessGroup`: without it launchd
  kills the Podman VM (or an LM Studio the script launched) as soon as the start script exits.
- After a reboot the models were only JIT-loaded on first request; the LM Studio agent now
  re-pins both at `LOCAL_MODEL_CTX` (the coder at `LOCAL_MODEL_CTX_CODER` when that is set:
  131072 on the Studio since November 2026, because long OpenCode sessions at 64k stopped with
  "compaction.failed").

Measured on the Studio: both models pinned at 64k context use ~75 GB (gpt-oss-120b 59 GiB,
Qwen3-Coder-30B 4-bit 16 GiB) with ~48% of RAM still free; `local_agent_task` finishes the
add-function-plus-tests task in ~10–15 s. One run in five looped until the 900 s timeout, so
keep reviewing its diffs. After a reboot, auto-login → lock → SearXNG → LM Studio with both
models pinned → all 10 tools passing took ~2 minutes.

### Coder model A/B: Ornith-1.5-35B vs Qwen3-Coder-30B (Studio, October 2026)

Same harness for both: 6 codegen tasks × 3 and an sshd-log→JSON extraction × 3, scored by
hidden tests, plus two OpenCode tasks (bug fix, feature + CLI) × 3 through `local_agent_task`,
scored by hidden tests the agent never sees.

| | Qwen3-Coder-30B (4-bit MLX) | Ornith-1.5-35B-A3B (4-bit MLX) |
|---|---|---|
| Codegen | 14/18 | **18/18** |
| Extraction | 3/3 | 3/3 |
| OpenCode tasks | 5/6 | **6/6** |
| Tokens/s | 136 | 137 |
| Seconds per codegen call | **2.2** | 10.5 (always thinks; `reasoning_effort: none` is ignored) |

Ornith became the default coder. It is not in LM Studio's catalog, so `LOCAL_MODEL_CODER_SOURCE`
gives `10-models.sh` its Hugging Face URL (a bare `owner/repo` is treated as a Hub artifact).
Because Ornith always thinks, its hidden reasoning ate the 150-token budget of
`local_research`'s query step and the call came back empty; `LOCAL_REASONING_RESERVE_CODER=2048`
adds headroom to every coder/fast call. Small sample: a consistent edge, not proof of a large one.

### Coder switch: Ornith-1.5-35B to Qwen3.8-27B (Studio, November 2026)

Qwen3.8-27B (`mlx-community/Qwen3.8-27B-4bit`, LM Studio id `qwen3.8-27b`) replaced Ornith as
the coder and OpenCode model because it reads images, and one copy in memory then serves both
this setup and other local vision work on the Studio. It is a dense model, so it is much slower
to decode than the A3B MoE it replaced:

| Decode, ~1,000-token answer | Tokens/s |
|---|---|
| Ornith-1.5-35B-A3B | 139–143 |
| gpt-oss-120b | 96 |
| Qwen3.8-27B | 33 |

That is why the fast role (extraction, research query steps) moved to gpt-oss-120b, which is
already loaded. Qwen3.8 thinks by default and only partly honors `reasoning_effort=none` or
`enable_thinking=false` (reasoning shrinks from ~850 to ~360 characters on a one-line task but
does not stop), so `LOCAL_REASONING_RESERVE_CODER=2048` stays. With both models pinned, memory
use fell from ~83 to ~79 GB.

`tests/live_e2e.py` passed every tool after the switch: `local_codegen` in 10.5 s (about the same
as Ornith) and the OpenCode `local_agent_task` in 48 s, slower than Ornith but with tests written
and run. The A/B harness above has not been rerun on Qwen3.8, so its quality against Ornith is
not measured. To go back, set `LOCAL_MODEL_CODER`, `LOCAL_MODEL_FAST` and `OPENCODE_MODEL` to
`ornith-1.5-35b-a3b-mlx` and restore the model in `~/.config/opencode/opencode.json`.

### Server and model trials: oMLX and Inkling 2 Mini (Studio, November 2026)

[docs/model-trials-2026-11.md](model-trials-2026-11.md) records two trials that changed
nothing in the running setup. oMLX served Qwen3.8-27B within about 5% of LM Studio and was not
adopted. Inkling 2 Mini was about 2.3× faster than Qwen3.8-27B and matched it on reading tasks,
but LM Studio's MLX runtime cannot load it yet and it was not compared with gpt-oss-120b. The
benchmark scripts are in `tools/model-trials/`. `LOCAL_REASONING_EFFORT_FAST`,
`LOCAL_LLM_BASE_URL_FAST` and `LOCAL_LLM_BASE_URL_CODER` were added so a fast model on a second
server can be configured without code changes.

### Inkling 2 Mini on the erisinky Metal engine as the fast model (Studio, November 2026)

[erisinky](https://github.com/Eriskii/erisinky) is a Rust + Metal engine written for Inkling 2
Mini. On the Studio it read prompts at 3,600 to 4,500 tok/s and wrote at 63 to 97 tok/s; a
45K-token prompt with a 256-token answer took 16.5 s, against 93 s on gpt-oss-120b and 143 s for
the same weights in LM Studio. Quality on the small suite matched the earlier runs (coding 10/12,
planted facts 8/8, extraction 4/4). Details are in section 3 of
[docs/model-trials-2026-11.md](model-trials-2026-11.md).

The engine has no API, so `inkling_server/server.py` puts an OpenAI-style endpoint in front of
it. `make inkling` builds the engine at a pinned commit into `~/.local/share/local-agent/inkling`,
downloads the weights through LM Studio if needed, and installs the
`com.local-agent.inkling-server` login agent on `127.0.0.1:8766`. The Studio then runs with:

```
LOCAL_MODEL_FAST=inkling-2-mini-metal
LOCAL_LLM_BASE_URL_FAST=http://127.0.0.1:8766/v1
LOCAL_REASONING_EFFORT_FAST=low
LOCAL_READ_ROLE=fast
```

`LOCAL_READ_ROLE=fast` sends `local_summarize_files` (unless the caller passes `model_role`) and
`local_web_fetch` questions to the fast model. gpt-oss-120b stays the general model and
Qwen3.8-27B the coder. What to know:

- **One request at a time.** The wrapper starts one engine process per request (about 0.4 s
  while the weights are in the file cache) and queues the rest. A single large read is much
  faster than before; a map-reduce over many small files was only about 10% faster (199 s
  against 222 s for this repo), because gpt-oss-120b runs its map calls in parallel.
- **Tool calling** (added 29 November). Prompts are written in the model's own chat format, so
  `tools`, `tool_calls` and tool results work as with any OpenAI-style server. Invalid calls are
  checked and regenerated once, and the reasoning behind earlier calls is kept in the history.
  On eight multi-step repository tasks run four times each, Inkling passed 30 of 32, Qwen3.8-27B
  27 and gpt-oss-120b 17, at 35 s, 139 s and 11 s per task (section 4 of the trial notes).
  Nothing in this setup sends tool calls to Inkling yet; OpenCode still uses Qwen.
- `stream=true` returns the finished answer as one chunk.
- **Fallback.** If the server is down, fast-model calls go to the general model and
  `local_status` shows the server as unreachable.
- **Memory.** Nothing stays loaded between requests, but macOS keeps the 16 GB weights file in
  its cache while memory allows. Two engine processes at once were slower and used twice the
  memory, so the wrapper never runs two.
- **The engine is young** (first published November 2026, one author, GPL-3.0-or-later). It is
  built from source, not copied into this repo. To go back, set `LOCAL_MODEL_FAST` to
  `openai/gpt-oss-120b`, `LOCAL_READ_ROLE` to `general`, and run
  `launchctl bootout gui/$(id -u)/com.local-agent.inkling-server`.
