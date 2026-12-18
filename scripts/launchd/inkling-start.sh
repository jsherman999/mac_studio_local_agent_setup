#!/bin/bash
# Run by com.local-agent.inkling-server (and usable by hand): start the OpenAI-style wrapper for
# the erisinky Metal engine. INKLING_* settings come from the local-agent env file. Stays in the
# foreground; launchd restarts it if it exits.
set -u
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
ENV="$HOME/.config/local-agent/local-agent.env"
[[ -f "$ENV" ]] || ENV="$REPO/config/local-agent.env.example"
for k in INKLING_BIN INKLING_GGUF INKLING_HOST INKLING_PORT INKLING_MODEL_ID INKLING_CTX INKLING_EFFORT INKLING_TIMEOUT INKLING_TOOL_RETRIES INKLING_TOOL_SYSTEM INKLING_REASONING_CACHE; do
  v=$(sed -n "s/^$k=//p" "$ENV" | tail -1)
  [[ -n "$v" ]] && export "$k=$v"
done
if [[ -z "${INKLING_GGUF:-}" && -f "$HOME/.local/share/local-agent/inkling/Inkling-2-Mini-Q4_K_M.gguf" ]]; then
  export INKLING_GGUF="$HOME/.local/share/local-agent/inkling/Inkling-2-Mini-Q4_K_M.gguf"
fi
exec /usr/bin/python3 "$REPO/inkling_server/server.py"
