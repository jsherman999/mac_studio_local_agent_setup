#!/usr/bin/env bash
# Optional phase: Inkling 2 Mini on the erisinky Metal engine, as the fast model.
# Builds the engine from source at a pinned commit, downloads the GGUF weights through LM Studio
# if they are missing, and runs inkling_server/server.py (an OpenAI-style endpoint in front of the
# engine) as a login agent. Not part of `make all`: run `make inkling`.
#
# The engine is GPL-3.0-or-later and is not copied into this repo; it is cloned and built into
# ~/.local/share/local-agent/inkling. If cargo is not on PATH, a Rust toolchain is installed
# inside that folder only (nothing is added to your shell profile).
source "$(dirname "$0")/lib.sh"
need_macos

ERISINKY_REPO="${ERISINKY_REPO:-https://github.com/Eriskii/erisinky}"
ERISINKY_REV="${ERISINKY_REV:-4be5bed685e937e4cb6f0143bb17afa5cb51a763}"   # 2026-11-28, the commit trialled
DEST="$HOME/.local/share/local-agent/inkling"
GGUF="$(env_get INKLING_GGUF)"; GGUF="${GGUF/#\~/$HOME}"
GGUF="${GGUF:-$HOME/.lmstudio/models/lmstudio-community/Inkling-2-Mini-GGUF/Inkling-2-Mini-Q4_K_M.gguf}"
PORT="$(env_get INKLING_PORT)"; PORT="${PORT:-8766}"
mkdir -p "$DEST/bin"

if ! have cargo; then
  export RUSTUP_HOME="$DEST/rust/rustup" CARGO_HOME="$DEST/rust/cargo"
  if [[ ! -x "$CARGO_HOME/bin/cargo" ]]; then
    log "Installing a Rust toolchain into $DEST/rust"
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --no-modify-path --profile minimal
  fi
  export PATH="$CARGO_HOME/bin:$PATH"
fi

if [[ ! -d "$DEST/src/.git" ]]; then
  log "Cloning $ERISINKY_REPO"
  git clone -q "$ERISINKY_REPO" "$DEST/src"
fi
if [[ "$(git -C "$DEST/src" rev-parse HEAD)" != "$ERISINKY_REV" ]]; then
  git -C "$DEST/src" fetch -q origin
  git -C "$DEST/src" checkout -q --detach "$ERISINKY_REV"
fi
log "Building the engine at ${ERISINKY_REV:0:12}"
(cd "$DEST/src" && cargo build --release --locked)
install -m 755 "$DEST/src/target/release/inkling" "$DEST/bin/inkling"

if [[ ! -f "$GGUF" ]]; then
  LMS="$HOME/.lmstudio/bin/lms"
  [[ -x "$LMS" ]] || die "Weights not found at $GGUF and LM Studio's lms is missing (run 10-models.sh, or set INKLING_GGUF)."
  log "Downloading Inkling 2 Mini Q4_K_M (about 18 GB)"
  "$LMS" get "https://huggingface.co/lmstudio-community/Inkling-2-Mini-GGUF@q4_k_m" --gguf -y
  [[ -f "$GGUF" ]] || die "Download finished but $GGUF is missing."
fi

if [[ "$INSTALL_LAUNCH_AGENTS" == 1 ]]; then
  install_agent com.local-agent.inkling-server
  log "Waiting for the server on 127.0.0.1:${PORT}"
  for _ in $(seq 1 20); do
    curl -sf "http://127.0.0.1:${PORT}/health" >/dev/null && break
    sleep 1
  done
  curl -sf "http://127.0.0.1:${PORT}/health" >/dev/null || die "Server did not start. See ~/Library/Logs/local-agent-mcp/inkling-server.log"
  log "Asking the model for one word"
  curl -sf "http://127.0.0.1:${PORT}/v1/chat/completions" -H 'Content-Type: application/json' \
    -d '{"messages":[{"role":"user","content":"Reply with the single word: ready"}],"max_tokens":300,"temperature":0}' \
    | grep -qi 'ready' || die "The engine did not answer. See ~/Library/Logs/local-agent-mcp/inkling-server.log"
  log "Inkling server OK"
else
  log "Launch agent skipped. Start by hand: scripts/launchd/inkling-start.sh"
fi

cat <<MSG

To use it, set these in $CONF_DIR/local-agent.env and restart Claude Code:
  LOCAL_MODEL_FAST=$(v="$(env_get INKLING_MODEL_ID)"; echo "${v:-inkling-2-mini-metal}")
  LOCAL_LLM_BASE_URL_FAST=http://127.0.0.1:${PORT}/v1
  LOCAL_REASONING_EFFORT_FAST=low
  LOCAL_READ_ROLE=fast
MSG
