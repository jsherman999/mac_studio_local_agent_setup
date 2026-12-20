#!/bin/bash
# Readiness probe for the private JSON search service. Never follow a redirect.
set -euo pipefail
base="${1%/}"
[[ "$base" =~ ^http://(127\.0\.0\.1|localhost):[0-9]{1,5}$ ]] || {
  echo "Expected a loopback SearXNG URL" >&2
  exit 2
}
curl -q --noproxy '*' --max-time 12 -fsS "$base/search?q=public+weather+forecast&format=json" |
  jq -e '.results | type == "array" and all(.[]; (.url | type) == "string")' >/dev/null
