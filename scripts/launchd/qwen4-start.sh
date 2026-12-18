#!/bin/bash
set -eu
cd "$HOME/.night-elves/qwen4"
exec ./runtime/llama-b13407/llama-server \
  --model ./runtime/Qwen4-35B-A3B-Q4_K_M.gguf \
  --mmproj ./runtime/mmproj-Qwen4-35B-A3B-BF16.gguf \
  --alias qwen4-35b-a3b --host 127.0.0.1 --port 18946 --no-ui --jinja \
  --ctx-size 65536 --parallel 1 --lazy-mode on --load-mode mmap \
  --cache-ram 0 --flash-attn on --threads 12 --batch-size 1024 --ubatch-size 512 \
  --reasoning-format deepseek --reasoning-effort low --temp 1 --top-p 0.95 \
  --top-k 20 --min-p 0 --repeat-penalty 1 --sleep-idle-seconds 600 --log-verbosity 2 "$@"
