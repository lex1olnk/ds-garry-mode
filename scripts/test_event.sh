#!/usr/bin/env bash
# Sends the same snapshot the GMod addon sends.
# Usage: ./test_event.sh <url> <token> <steamid64> [dead|alive]
set -euo pipefail

URL="${1:?url is required}"
TOKEN="${2:?token is required}"
STEAMID="${3:?steamid64 is required}"
STATE="${4:-dead}"

if [ "$STATE" = "alive" ]; then
  DEAD='[]'
else
  DEAD="[{\"steamid\":\"${STEAMID}\",\"name\":\"TestPlayer\"}]"
fi
PLAYERS="[{\"steamid\":\"${STEAMID}\",\"name\":\"TestPlayer\"}]"

printf '{"token":"%s","dead":%s,"players":%s}\n' "$TOKEN" "$DEAD" "$PLAYERS" \
  | curl -sS -X POST "$URL" -H "Content-Type: application/json" --data-binary @-
echo
