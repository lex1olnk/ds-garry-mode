#!/usr/bin/env bash
# Usage: ./test_event.sh <url> <token> <discord_id> [dead|alive]
set -euo pipefail

URL="${1:?url is required}"
TOKEN="${2:?token is required}"
ID="${3:?discord id is required}"
STATE="${4:-dead}"

if [ "$STATE" = "alive" ]; then ALIVE=true; else ALIVE=false; fi

printf '{"token":"%s","discord_id":"%s","alive":%s}\n' "$TOKEN" "$ID" "$ALIVE" \
  | curl -sS -X POST "$URL" -H "Content-Type: application/json" --data-binary @-
echo
