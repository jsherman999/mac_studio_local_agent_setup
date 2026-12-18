#!/usr/bin/env bash
# Install the 128 GB Studio stack. Keep the small-Mac LM Studio path independent.
source "$(dirname "$0")/lib.sh"
need_macos
umask 077
have uv && have jq || die "Run make prep to install uv and jq."
[[ "$(env_get LOCAL_LLM_ENGINE)" == llama.cpp ]] || die "Select the Studio profile."
if [[ -f "$HOME/Library/LaunchAgents/com.local-agent.lmstudio-server.plist" ]]; then
  die "Retire the previous LM Studio preloader first. See the README upgrade steps."
fi
mkdir -p "$CONF_DIR"
if [[ ! -f "$CONF_DIR/local-agent.env" ]]; then
  cp "$ENV_TEMPLATE" "$CONF_DIR/local-agent.env"
elif ! grep -qx 'LOCAL_LLM_ENGINE=llama.cpp' "$CONF_DIR/local-agent.env"; then
  die "Existing local-agent.env uses another profile. Back it up and merge the Studio settings first."
fi

uv run --no-project --python 3.12 "$REPO_ROOT/scripts/studio_models.py" servers
nano="$HOME/.local/share/local-agent/mistral-5-nano/start.sh"
qwen="$HOME/.night-elves/qwen4/run-qwen4.sh"
install -m 700 "$REPO_ROOT/scripts/launchd/nano-start.sh" "$nano"
install -m 700 "$REPO_ROOT/scripts/launchd/qwen4-start.sh" "$qwen"

start_model() {
  local label="$1" port="$2" model="$3" base="http://127.0.0.1:$2"
  install_agent "$label"
  log "Waiting for $model on $port"
  for _ in $(seq 1 90); do
    if curl -fs --max-time 3 "$base/health" >/dev/null &&
       curl -fs --max-time 3 "$base/v1/models" | jq -e --arg m "$model" 'any(.data[]; .id==$m)' >/dev/null; then
      return 0
    fi
    sleep 2
  done
  die "$label did not serve $model. Check the logs listed in the README."
}

if [[ "$INSTALL_LAUNCH_AGENTS" == 1 ]]; then
  start_model com.local-agent.mistral-5-nano 18947 mistral-5-nano
  start_model com.nightelves.qwen4 18946 qwen4-35b-a3b
else
  log "Login agents skipped. Run $nano and $qwen in separate terminals."
fi
"$REPO_ROOT/scripts/15-inkling.sh"
