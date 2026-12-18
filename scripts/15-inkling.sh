#!/usr/bin/env bash
# Inkling is the fast Studio model. Use make inkling to install just this service.
# The engine is GPL-3.0-or-later and is not copied into this repo; it is cloned and built into
# ~/.local/share/local-agent/inkling. If cargo is not on PATH, a Rust toolchain is installed
# inside that folder only (nothing is added to your shell profile).
source "$(dirname "$0")/lib.sh"
need_macos

ERISINKY_REPO="${ERISINKY_REPO:-https://github.com/Eriskii/erisinky}"
ERISINKY_REV="${ERISINKY_REV:-4be5bed685e937e4cb6f0143bb17afa5cb51a763}"   # 2026-11-28, the commit trialled
DEST="$HOME/.local/share/local-agent/inkling"
GGUF="$(env_get INKLING_GGUF)"
if [[ -z "$GGUF" || "$GGUF" == '~/.local/share/local-agent/inkling/Inkling-2-Mini-Q4_K_M.gguf' ]]; then
  uv run --no-project --python 3.12 "$REPO_ROOT/scripts/studio_models.py" inkling
else
  [[ -f "${GGUF/#\~/$HOME}" ]] || die "Missing custom INKLING_GGUF: $GGUF"
fi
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
