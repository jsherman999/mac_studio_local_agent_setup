#!/usr/bin/env bash
# Phase 6: end-to-end verification of every layer.
source "$(dirname "$0")/lib.sh"
ok=0; bad=0
chk() { if eval "$2" >/dev/null 2>&1; then echo "  [ok]  $1"; ok=$((ok+1)); else echo "  [!!]  $1"; bad=$((bad+1)); fi; }
log "Layer checks"
WL=$(sysctl -n iogpu.wired_limit_mb 2>/dev/null || echo 0)
echo "  [..]  GPU wired limit: $([ "$WL" -gt 0 ] && echo "${WL} MB" || echo 'macOS default (~2/3 of RAM)')"
check_model() {
  local url="$1" id="$2"
  if curl -fsS --max-time 10 "$url/models" | jq -e --arg m "$id" 'any(.data[]; .id==$m)' >/dev/null; then
    echo "  [ok]  $id at $url"; ok=$((ok+1))
  else
    echo "  [!!]  Expected $id at $url"; bad=$((bad+1))
  fi
}
check_model "$(env_get LOCAL_LLM_BASE_URL)" "$(env_get LOCAL_MODEL_GENERAL)"
if [[ "$(env_get LOCAL_LLM_ENGINE)" == llama.cpp ]]; then
  check_model http://127.0.0.1:18946/v1 qwen4-35b-a3b
  check_model "$(env_get LOCAL_LLM_BASE_URL_FAST)" "$(env_get LOCAL_MODEL_FAST)"
else
  check_model "$(env_get LOCAL_LLM_BASE_URL)" "$(env_get LOCAL_MODEL_CODER)"
fi
if "$REPO_ROOT/scripts/check-search.sh" "http://127.0.0.1:${SEARXNG_PORT}"; then
  echo "  [ok]  SearXNG JSON search"; ok=$((ok+1))
else
  echo "  [!!]  SearXNG JSON search failed. Check make search and search.formats."; bad=$((bad+1))
fi
chk "opencode on PATH"            "command -v opencode"
if [[ "$*" != "--local" ]]; then
  chk "claude on PATH"              "command -v claude || test -x $HOME/.local/bin/claude"
  chk "local-agent registered"      "claude mcp list 2>/dev/null | grep -q local-agent"
fi
jq -e --arg model "$(env_get OPENCODE_MODEL)" '.model == $model' "$HOME/.config/opencode/opencode.json" >/dev/null || die "Unexpected OpenCode model"
log "Offline unit tests"
uv run --script "$REPO_ROOT/tests/test_offline.py" | tail -1
log "Live stdio smoke test (real models)"
uv run --script "$REPO_ROOT/tests/smoke_stdio.py" --ask || bad=$((bad+1))
echo; log "$ok ok, $bad problems"
