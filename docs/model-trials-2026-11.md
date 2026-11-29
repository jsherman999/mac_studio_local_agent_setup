# Trials, November 2026: oMLX as a server, Inkling 2 Mini as a model

Two questions were tested on the Studio (M5 Max, 128 GB, macOS 27.2.1, LM Studio 0.4.27 with MLX
runtime 1.14.0) on 26–27 November 2026:

1. Would [oMLX](https://omlx.ai/) serve the current models better than LM Studio?
2. Is Inkling 2 Mini (Thinking Machines, 26B MoE, released 20 November 2026) a better coder or
   fast model than what is configured now?

**Outcome:** nothing in the running setup changed. oMLX is not worth switching to. Inkling 2 Mini
is about 2.3× faster than Qwen3.8-27B and matched it on reading tasks, but LM Studio cannot load
it yet and it was not compared with gpt-oss-120b, the current fast model. The MCP server gained
per-role server and reasoning-effort settings so that a fast model like Inkling can be slotted in
later without code changes.

**Update, 28 November:** section 3 records a third trial, Inkling 2 Mini on the erisinky Metal
engine, after which the Studio's fast role and bulk reading were moved to it.

**Update, 29 November:** section 4 adds tool calling to the Inkling server and compares the three
models on multi-step tool work. Inkling finished more of those tasks than gpt-oss-120b; nothing
was re-routed on that evidence yet.

## How to rerun

The scripts are in `tools/model-trials/` (stdlib Python, any OpenAI-compatible server):

| Script | What it measures |
|---|---|
| `bench.py NAME BASE_URL MODEL OUT.json [tests]` | Speed: cold prompts, follow-up turns, interleaved sessions, parallel streams, parallel long chunks, cache survival across a restart |
| `quality.py NAME BASE_URL MODEL OUT.json` | 12 coding tasks run against hidden tests, 12 single-turn tool-calling prompts, 8 facts planted in a ~28k-token context, 4 JSON extractions. `QUALITY_EXTRA='{"reasoning_effort":"low"}'` adds request fields; `QUALITY_SECTIONS=tools` limits sections; `QUALITY_TOOL_SYS` replaces the tool-calling system prompt |
| `toolvar.sh` | The tool-calling prompts under four system prompts and three reasoning efforts |
| `agent_eval.py NAME BASE_URL MODEL OUT.json` | Eight small repository tasks worked through six tools over several turns, each scored by a check the model never sees (section 4). `AGENT_EXTRA` adds request fields, `AGENT_RUNS=3` repeats with sampling, `AGENT_TASKS` picks tasks |

`quality.py --selftest` and `agent_eval.py --selftest` check the hidden tests against reference
solutions. Raw results from
these runs are on the Studio in `~/omlx-trial/` (not in the repo), along with the oMLX 0.8.4 venv.
To start oMLX there again:

```sh
cd ~/omlx-trial && venv/bin/omlx serve --model-dir ~/omlx-trial/models --base-path ~/omlx-trial/base \
  --port 8000 --paged-ssd-cache-dir ~/omlx-trial/cache --paged-ssd-cache-max-size 20GB \
  --hot-cache-max-size 8GB --no-hf-cache
```

`~/omlx-trial/models` holds symlinks to the model folders LM Studio downloaded, so nothing is
stored twice. To remove the trial: `rm -rf ~/omlx-trial ~/.omlx`.

## 1. oMLX against LM Studio

oMLX 0.8.4 is a real MLX server (pins `mlx`, `mlx-lm`, `mlx-vlm`; no llama.cpp), Apache 2.0, one
maintainer, classified Alpha. It was installed from the release wheel into an isolated venv; the
wheel ships the native kernels, so full Xcode was not needed. Both servers ran the same
`mlx-community/Qwen3.8-27B-4bit` weights, one after the other, thinking at the model default.

| Test | LM Studio | oMLX |
|---|---|---|
| Cold prompt, 30k tokens (time to first token) | 31–33 s (~925 tok/s) | 30–32 s (~943 tok/s) |
| Cold prompt, 2k tokens | 1.8–2.2 s | 2.2–3.5 s |
| Generation, single stream | 30–33 tok/s | 28.5–32 tok/s |
| Follow-up turn on a 30k-token session | 0.7–1.2 s | 0.5–1.0 s |
| 8 interleaved sessions (8k each), second turn | 0.36–0.55 s, all cached | 0.26–0.37 s for 7 of 8 |
| New sessions sharing a 16k prefix | 0.69 s | 0.44–0.54 s |
| Total throughput, 4 parallel streams | 71 tok/s | 69 tok/s |
| Total throughput, 8 parallel streams | 72 tok/s | 92 tok/s |
| 4 cold 10k-token chunks at once (wall time) | 58 s | 67 s |
| Same prompt after a server restart | not tested | 34.8 s → 5.0 s |

What this showed:

- **LM Studio already caches prefixes well**, across at least eight interleaved sessions. oMLX's
  headline claim (90 s down to 5 s) is not an advantage over LM Studio here.
- **oMLX wins only past four parallel streams**, because LM Studio loads the model with
  `--parallel 4`. `LOCAL_CONCURRENCY` is 2. LM Studio at a higher parallel setting was not tested.
- **Long cold chunks, the `local_summarize_files` pattern, were 9–14% faster on LM Studio.** oMLX
  processes long prompts one at a time. Freeing 63 GB by unloading gpt-oss-120b did not change
  oMLX's numbers, so memory pressure was not the cause.
- **oMLX's SSD cache survives a restart.** That is its one feature LM Studio lacks.
- **Running both servers side by side is tight on 128 GB.** While LM Studio was busy, oMLX's
  memory guard unloaded its own model and answered the next request with
  `507 ... does not fit under the dynamic memory ceiling`. Free memory fell to 18%.
- **The SSD cache fills quickly**: 40 GB in about 20 minutes of benchmarking.
- oMLX writes `~/.omlx/bin/omlx-cluster-python` even when `--base-path` points elsewhere.

Not tested: gpt-oss-120b (the copy on the Studio is GGUF, which oMLX's MLX engine does not load).

## 2. Inkling 2 Mini against Qwen3.8-27B

Weights: `lmstudio-community/Inkling-2-Mini-MLX-4bit` (17.3 GB), downloaded with `lms get` and
still in `~/.lmstudio/models/`.

**LM Studio cannot load it.** MLX runtime 1.14.0 fails with
`Model type inkling2_loop not supported`. So both models were compared on oMLX, which loads it.
Qwen's LM Studio and oMLX numbers are within about 5% (section 1), so the speeds should carry
over once LM Studio supports the model.

### Speed (both on oMLX, MLX 4-bit)

| Test | Qwen3.8-27B | Inkling 2 Mini |
|---|---|---|
| Generation, single stream | 28–32 tok/s | 73–90 tok/s |
| Prompt processing, cold | ~945 tok/s | ~2,540 tok/s |
| Same ~30k-token document, time to first token | 30–32 s | 14–15 s |
| Follow-up turn on that session | 0.5–1.1 s | 0.4–0.8 s |
| One cold ~10k-token chunk plus a 300-token answer | 18.6 s | 7.9 s |
| Total throughput, 4 parallel streams | 68 tok/s | 115 tok/s |
| Total throughput, 8 parallel streams | 93 tok/s | 115 tok/s |

Inkling's tokenizer produces about 20% more tokens for the same text, so compare the wall-clock
rows: roughly 2.2–2.4× faster than Qwen on long inputs.

**Not compared with gpt-oss-120b**, which is the fast model today and decodes at ~96 tok/s (see
the README). Inkling's 73–90 tok/s decode is no better than that; whether its prompt processing
is faster than gpt-oss-120b's was not measured. Measure that before making Inkling the fast model.

### Quality (temperature 0, 6,000-token output cap as in `local_codegen`)

| Section | Qwen, thinking on | Qwen, thinking off | Inkling, default effort | Inkling, effort `low` |
|---|---|---|---|---|
| Coding (12) | 4/12 on LM Studio, 3/12 on oMLX | 9/12 | 7/12 | 9/12 |
| Tool calling (12, generic system prompt) | 10/12, 9/12 | 10/12 | 4/12 | 6/12 |
| Facts planted in ~28k tokens (8) | 8/8 | 8/8 | 8/8 | 8/8 |
| JSON extraction (4) | 4/4 | 4/4 | 4/4 | 4/4 |
| Suite time | 34–35 min | 3.7 min | 8.8 min | 3.8 min |

- **Thinking exhausts the output budget.** Every Qwen thinking-on coding failure but one, and
  all five Inkling default-effort failures, were empty answers with `finish_reason: length`.
  At temperature 0 Qwen with thinking on is not usable for codegen; with thinking off it is.
- **Thinking controls differ by server and model.** On LM Studio, Qwen3.8 ignored
  `reasoning_effort` (`none` and `low`) and `enable_thinking: false` in these probes; on oMLX
  `reasoning_effort: none` turns its thinking off. Inkling cannot be turned off: its chat
  template maps `none`/`minimal`/`low`/`medium`/`high` to an effort number, and even at `none`
  it reasons for about 130 tokens.
- **The suite is small**, written for this trial, and single-run. Treat differences of one or two
  tasks as noise.

### Inkling's tool calling, and what fixes it

With a generic "you are a coding agent" prompt, Inkling ignored direct requests and explored
first (`ls -la`, `cat`) in 7 of its 8 misses, including on a deliberately ambiguous request where
it should have asked a question. The system prompt is the lever, not reasoning effort:

| System prompt | Inkling | Qwen (thinking off) |
|---|---|---|
| Generic | 4/12 | 10/12 |
| Explicit rules | 8/12 | — |
| Rules plus five worked examples | 10/12 (same at `low` and `high` effort) | 12/12 |

The rules that worked (full text and examples are in `toolvar.sh`): act at once with the single
most specific tool; never explore first with `ls`, `cat` or `git status`; pass every stated
limit, count or timeout as a tool argument; issue independent calls in one turn; call no tool and
ask one question when the request does not say what to act on.

Inkling's two remaining misses were edits where it searched the file before changing it. A
harness that requires a read before an edit expects that, so they would not be failures there. Not tested: Inkling driving OpenCode through a multi-step `local_agent_task`.

## Using Inkling 2 Mini as the fast model later

The `fast` role already exists (`LOCAL_MODEL_FAST`; `model_role="fast"` on `local_ask` and
`local_summarize_files`; `local_research` uses it for its query step). What it would take:

1. **A server that loads it.** Either wait for LM Studio's MLX runtime to support
   `inkling2_loop` (check with `lms runtime update`, then `lms load inkling-2-mini-mlx`), or run
   oMLX next to LM Studio and set `LOCAL_LLM_BASE_URL_FAST=http://127.0.0.1:8000/v1`.
2. **Low reasoning effort for that role**: `LOCAL_REASONING_EFFORT_FAST=low`. At default effort
   one simple extraction used 1,320 tokens, over the 1,200-token cap of a map call; at `low` the
   most any used was 513.
3. **Keep the reasoning reserve.** With a 150-token cap (the `local_research` query step)
   Inkling returned nothing or a truncated answer at every effort level.
   `LOCAL_REASONING_RESERVE_CODER=2048` already adds headroom to fast-model calls.
4. **Watch memory.** gpt-oss-120b (63 GB), Qwen3.8 (16 GB) and Inkling (17 GB) pinned together
   are about 96 GB before session caches. Load Inkling on demand with a TTL, not pinned.
5. **Measure it against gpt-oss-120b first** (see the speed caveat above).

Recommendation at the time of writing: wait for LM Studio support, then trial it as the fast
model at low effort, loaded on demand. Do not move the coder or OpenCode role to it on this
evidence; Qwen3.8 follows tool instructions more exactly.

## Code change made alongside

`mcp_server/local_agent_mcp.py` now reads three more settings (all empty by default, so behaviour
is unchanged until they are set):

| Setting | Effect |
|---|---|
| `LOCAL_REASONING_EFFORT_FAST` | Reasoning effort for the fast model |
| `LOCAL_LLM_BASE_URL_FAST` | Server for the fast model |
| `LOCAL_LLM_BASE_URL_CODER` | Server for the coder model |

Settings are applied by model id, because `chat()` only knows the model. A fast role that shares
its model id with the general model keeps the general settings, and the coder's settings win
when fast and coder share a model. On the Studio today fast and general are both gpt-oss-120b,
so the `_FAST` settings do nothing until `LOCAL_MODEL_FAST` names a different model.
`local_status` now checks each role against its own server. OpenCode and `10-models.sh` still
use `LOCAL_LLM_BASE_URL` only, and all servers share `LOCAL_LLM_API_KEY`.

## 3. Inkling 2 Mini on the erisinky Metal engine (28 November 2026)

[erisinky](https://github.com/Eriskii/erisinky) (commit `4be5bed`, GPL-3.0-or-later) is a
from-scratch Rust + Metal engine for Inkling 2 Mini that reads the Q4_K_M GGUF directly. It was
built on the Studio and compared with LM Studio loading the same GGUF (llama.cpp runtime 2.80.1)
and with gpt-oss-120b, the fast model at the time. The CUDA port
[inky-lambda](https://github.com/antstanley/inky-lambda) does not run on a Mac.

### Speed (same four prompts, up to 256 tokens generated)

Read is prompt ingestion in tok/s, write is generation in tok/s.

| Prompt | Metal engine | LM Studio, same GGUF | gpt-oss-120b |
|---|---|---|---|
| 2.4K tokens | 4,456 read / 97 write | 585 / 41 | 376 / 53 |
| 7.6K | 4,490 / 91 | 545 / 40 | 662 / 43 |
| 16.6K | 4,259 / 82 | 461 / 39 | 615 / 36 |
| 45K | 3,647 / 63 | 334 / 36 | 434 / 24 |
| 45K, total time | 16.5 s | 143 s | 93 s |

The LM Studio and gpt-oss read speeds are prompt tokens over time to first token. The engine's
batch mode gave 233 tok/s across 8 streams and 864 tok/s across 32 streams sharing one
7.6K-token prefix. Load time is about 5 s cold and 0.3 s with the file cached.

### Quality (the suite from section 2, through a one-process-per-request wrapper)

| | Coding | Planted facts | JSON extraction |
|---|---|---|---|
| Metal engine, effort low | 10/12 | 8/8 | 4/4 |
| Metal engine, effort none | 10/12 | 8/8 | 4/4 |
| Inkling on oMLX, effort low (section 2) | 9/12 | 8/8 | 4/4 |

Tool calling was not tested in this trial (section 4 adds and tests it). Effort `none` still thinks
for about 100 tokens, and used more tokens overall than `low`.

### Cartridges (`inkling-ikv`, commit `ab18bc6`)

A cartridge is a file's attention cache computed once and stored on disk. For
`local_agent_mcp.py` (16.6K tokens), time to first token was 0.3 s from a cartridge against 3.9 s
for a raw read. Four of five factual questions were answered correctly from every cartridge
variant and from the raw read; the fifth ran out of its 300-token limit in every variant. The
cost is disk: the 47 KB file became 180 MB (116 MB at 3-bit), and packing takes as long as one
raw read. At this machine's read speed that is not worth it yet, so cartridges are not used.

Not tested: the sparse 256K to 1M context mode and the `inkling-ikv` coding agent.

### What was adopted

`inkling_server/server.py` wraps the engine in an OpenAI-style endpoint, and the Studio's fast
role and bulk reading now go to it (README, "Inkling 2 Mini on the erisinky Metal engine as the
fast model"). Measured through the MCP tools on the Studio after the switch:

| Call | Inkling (fast) | gpt-oss-120b (general) |
|---|---|---|
| `local_summarize_files`, one 57K-char file, single pass | 24 s | 36 s |
| `local_summarize_files`, this repo (41 files, 261K chars, 43 map calls) | 199 s | 222 s |
| `local_ask`, one-line extraction | 2 s | not measured |

The map-reduce case gains little because the wrapper runs one request at a time while LM Studio
runs gpt-oss map calls in parallel. Two engine processes at once did not help: each took longer
to load and free memory fell to 20%. The remaining gains need either fewer, larger map
calls or a server built on the engine's batch mode.

The wrapper has no incremental streaming (tool calling was added on 29 November, section 4). If
it is down, fast-model calls fall back to the general model.

## 4. Tool calling for Inkling, and a capability comparison (29 November)

Two questions: can the Inkling server call tools well enough to drive an agent, and is Inkling
better than gpt-oss-120b at anything besides speed?

### Tool calling in the Inkling server

The engine has a `--raw` mode that takes a prompt with the model's control tokens already in it.
`inkling_server/server.py` now always uses it and writes the conversation the way the chat
template stored in the GGUF does, so the model sees the format it was trained on:

- `tools` are declared in a `tool_declare` system message; the model's tool invocations come back
  as OpenAI `tool_calls`, several per turn when it issues them.
- Earlier assistant tool calls and `tool` results in the history are written as real turns
  (before this, a conversation was flattened into one transcript).
- Each call is checked against the declared tools: known name, JSON object arguments, required
  arguments present, basic types. A turn that fails is shown its errors as tool results and
  regenerated once (`INKLING_TOOL_RETRIES`). In the runs below 20 of 313 requests needed that,
  nearly all for one mistake (`run_python` called without its `path`), and no invalid call
  reached the test harness.
- The server remembers the reasoning behind each tool-calling turn and puts it back into the
  history, because clients do not send it back. Without it Inkling repeated one call until the step
  limit on some tasks; with it the pass rate rose from 26/32 to 30/32.
- Text that looks like a control token (`<|end_message|>` in a document or tool result) is
  defused with a zero-width space, so file contents cannot open or close messages.
- `tool_choice` `required` or a named function is passed on as an instruction. Output is not
  grammar-constrained, so it is not a guarantee.

OpenCode ran a bug-fix task through this server in one trial (4 steps, 3 tool calls, both
bugs fixed, tests passing). That is a smoke test, not an evaluation.

### What the comparison measured

`agent_eval.py` gives every model the same system prompt, the same six tools (list, read, write,
replace, run tests, run a script) and the same eight tasks: fix a bug and a sibling bug, rename a
function across files, add a command-line flag, find a cause in another module, implement a
parser from a written spec, analyse a log too long to read, meet six requirements at once, fix two
unrelated bugs. A task passes when a check the model never sees succeeds afterwards. Each model
ran every task four times: once at temperature 0 and three times at 0.7. Limits: 20 steps and
8,000 output tokens per turn. All three were served as configured on the Studio (gpt-oss-120b and
Qwen3.8-27B on LM Studio at their default effort, Inkling on the Metal engine).

| | Tasks passed (of 32) | Time per task | Said it was done but had failed |
|---|---|---|---|
| Inkling 2 Mini, effort low | 30 | 35 s | 2 |
| Qwen3.8-27B (thinking on) | 27 | 139 s | 3 |
| gpt-oss-120b, default effort | 17 | 11 s | 15 |
| Inkling 2 Mini, effort high (8 runs) | 7 of 8 | 99 s | 0 |
| gpt-oss-120b, effort high (8 runs) | 5 of 8 | 265 s | 1 |

- **gpt-oss-120b stops early.** It failed the rename, the spec parser and the log report in all
  four runs at default effort: it left a caller on the old name, skipped rules of the spec, and
  wrote an empty report, each time reporting success after about six tool calls. High effort fixed
  the parser and the report but took 24 times as long and failed two tasks it had passed before.
- **Inkling and Qwen are close.** Three tasks of 32 is within the noise of a suite this size.
  Qwen failed the same edge case of one task (`slugify`) in all four runs; Inkling failed it
  twice. Inkling took a quarter of the time.
- **Malformed tool calls were not what separated them**: none for gpt-oss-120b in 195 calls, one
  for Qwen in 373, none for Inkling in 369 after the server's own retry.
- **Higher effort did not help Inkling here.** At `high` it spent four times the tokens, ran out
  of output budget in five turns and passed one task fewer.

The single-turn suite from section 2, for comparison (one run each, temperature 0):

| | Coding (12) | One-shot tool choice (12) | Planted facts (8) | JSON extraction (4) |
|---|---|---|---|---|
| gpt-oss-120b | 10 | 11 | 8 | 4 |
| Inkling 2 Mini, effort low, Metal engine | 10 | 5 (8 with `INKLING_TOOL_SYSTEM`) | 8 | 4 |
| Qwen3.8-27B, thinking on (section 2) | 4 | 10 | 8 | 4 |

Inkling's one-shot misses are the habit recorded in section 2: it lists or greps before acting.
That costs points when a single call is scored and costs nothing in a multi-step task, where
looking first is correct. `INKLING_TOOL_SYSTEM` (text sent only with tool requests; the wording is
in `config/local-agent.env.example`) is the lever for one-shot use and is off by default.

### What this does and does not show

- The eight tasks are small, written for this trial, and Python only. Read differences of two or
  three tasks as noise. The gpt-oss-120b gap is larger than that and comes from the same three
  tasks every time.
- One hidden case is stricter than its task text: `two_bugs` checks a fractional timeout, which
  an `int()` conversion fails. It cost gpt-oss-120b one run and Inkling none.
- Nothing here measures what the general role mostly does in this setup: answering from sources
  in `local_research`, describing data in `local_analyze_data`, long-form explanation. On the
  single-turn sections gpt-oss-120b and Inkling were level.
- Inkling ran as 4-bit weights at low effort; published scores are usually for full-precision
  weights at high effort, so they are not a prediction for this machine.

### Outcome

No routing changed. In this setup models only call tools inside `local_agent_task` (OpenCode),
which uses Qwen3.8-27B, so the finding that matters is Inkling against Qwen there: a similar pass
rate at a quarter of the time. Before switching `OPENCODE_MODEL`, run `tests/live_e2e.py` and a
handful of real `local_agent_task` jobs with Inkling as the OpenCode model (add a provider with
base URL `http://127.0.0.1:8766/v1` to `~/.config/opencode/opencode.json`). Raw results are on
the Studio in `~/inkling-trial/ev/`.
