#!/bin/bash
set -eu
cd "$HOME/.local/share/local-agent/mistral-5-nano"
exec ./runtime/llama-b13467/llama-server \
  --model ./runtime/NemoChonk-Nano-95B-A7B-Preview-MXFP4.gguf \
  --mmproj ./runtime/mmproj-NemoChonk-Nano-95B-A7B-Preview-BF16.gguf \
  --alias mistral-5-nano --host 127.0.0.1 --port 18947 --no-ui --jinja \
  --ctx-size 65536 --parallel 1 --load-mode mmap --cache-ram 0 --flash-attn on \
  --threads 12 --batch-size 1024 --ubatch-size 512 --reasoning-format deepseek \
  --reasoning-effort low --temp 1 --top-p 1 --top-k 0 --min-p 0.005 \
  --repeat-penalty 1 --log-verbosity 2 "$@"
