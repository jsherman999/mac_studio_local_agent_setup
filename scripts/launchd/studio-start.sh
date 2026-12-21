#!/bin/bash
set -eu
umask 077
export PATH="$HOME/.local/bin:$HOME/.opencode/bin:/opt/homebrew/bin:$PATH"
cd "$(dirname "$0")/../.."
exec uv run --offline --quiet --script studio/server.py --lan
