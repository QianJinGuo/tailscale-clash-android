#!/usr/bin/env bash
# clash_api.sh — call the Clash Meta diagnostic API (external controller) on the phone via adb, print the raw response.
#
# Usage:
#     CLASH_SERIAL=<adb serial> CLASH_SECRET=<external-controller secret> ./clash_api.sh '/rules'
# Optional environment variables:
#     CLASH_ADDR=127.0.0.1:9090                 API address (default)
#     CLASH_TIMEOUT=10                          timeout in seconds (default 10)
#     CLASH_METHOD=PUT CLASH_BODY='{"name":"x"}'  for PUT / POST
# Examples:
#     CLASH_METHOD=PUT CLASH_BODY='{"name":"node name"}' ./clash_api.sh '/proxies/<group>'
#     ./clash_api.sh '/dns/query?name=probe-check.ts.net&type=A'
#
# The secret is read from the environment and never printed by this script (it does briefly appear
# in the process listings of both machines; acceptable for local use).
set -euo pipefail

ep="${1:?usage: CLASH_SERIAL=<adb serial> CLASH_SECRET=<secret> clash_api.sh <endpoint, e.g. /rules>}"
ep="${ep#/}"  # keep a single leading slash: an extra one makes the API return 404
serial="${CLASH_SERIAL:?set CLASH_SERIAL}"
secret="${CLASH_SECRET:?set CLASH_SECRET}"
addr="${CLASH_ADDR:-127.0.0.1:9090}"
timeout="${CLASH_TIMEOUT:-10}"
method="${CLASH_METHOD:-GET}"

# quote the endpoint for the phone-side shell, otherwise & in the URL becomes "run in background"
if [ -n "${CLASH_BODY:-}" ]; then
    remote="curl -s -m $timeout -X $method -H 'Authorization: Bearer $secret' -H 'Content-Type: application/json' -d '$CLASH_BODY' '$addr/$ep'"
else
    remote="curl -s -m $timeout -X $method -H 'Authorization: Bearer $secret' '$addr/$ep'"
fi
adb -s "$serial" shell "$remote"
