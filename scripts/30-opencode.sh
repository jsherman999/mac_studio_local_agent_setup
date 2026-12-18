#!/usr/bin/env bash
# Phase 4: OpenCode as the *local worker* harness (local models only, no Anthropic login).
source "$(dirname "$0")/lib.sh"
need_macos
# OpenCode v2 (the old sst/tap formula is the v1 line; both install an `opencode` binary).
if ! opencode --version 2>/dev/null | grep -q 'v2\.'; then
  log "Installing OpenCode v2"
  brew list opencode >/dev/null 2>&1 && brew uninstall opencode   # v1 from sst/tap
  brew install anomalyco/tap/opencode-v2 || curl -fsSL https://opencode.ai/v2/install | bash
fi
opencode --version | grep -q 'v2\.' || die "OpenCode v2 is required."
mkdir -p "$HOME/.config/opencode"
DEST="$HOME/.config/opencode/opencode.json"
# Native V2 config. Point the default model, provider URL, and model list at the env template's
# values. Permissions are an ordered list where the LAST match wins, so denies follow the allow.
OC_MODEL=${OPENCODE_MODEL:-$(env_get OPENCODE_MODEL)}
umask 077
previous=/dev/null
if [[ -f "$DEST" ]]; then previous="$DEST"; fi
# Keep unrelated providers, credentials, agent settings and any existing permission rules.
jq --slurpfile old "$previous" --arg m "$OC_MODEL" --arg url "$(env_get LOCAL_LLM_BASE_URL)" \
   --arg engine "$(env_get LOCAL_LLM_ENGINE)" --argjson ctx "$(env_get LOCAL_MODEL_CTX)" \
   --arg g "$(env_get LOCAL_MODEL_GENERAL)" --arg c "$(env_get LOCAL_MODEL_CODER)" '
  if $engine != "llama.cpp" then
    .providers = {lmstudio: {name: "LM Studio", package: "@opencode/ai/providers/openai-compatible",
      settings: {baseURL: $url}, models: {($g): {name: $g, limit: {context: $ctx, output: 8192}},
                                        ($c): {name: $c, limit: {context: $ctx, output: 8192}}}}}
    | .agents.title.model = $m
  else . end
  | .model = $m
  | . as $defaults
  | ($old[0] // {}) as $existing
  | ($existing * $defaults)
  | .permissions = ($existing.permissions // $defaults.permissions)
  | if $engine == "llama.cpp" then
      del(.providers.lmstudio.models["openai/gpt-oss-120b"], .providers.lmstudio.models["qwen3.8-27b"])
    else . end' "$REPO_ROOT/config/opencode.json" > "$DEST.tmp"
if [[ -f "$DEST" ]] && ! cmp -s "$DEST" "$DEST.tmp"; then
  cp "$DEST" "$DEST.bak.$(date +%s)"; warn "Backed up existing $DEST"
fi
mv "$DEST.tmp" "$DEST"
log "OpenCode configured: $(opencode --version 2>/dev/null || echo installed), model $OC_MODEL"
log "Try: cd some-repo && opencode run 'list the top-level modules and what they do'"
